"""华泰保险集团官网资料目录适配器。

集团站 ehuatai.com 的「公开信息披露 - 产品基本信息」只是一个入口，真正挂条款 PDF 的
是华泰财险的「公司产品基本信息」目录（pc.ehuatai.com/product-basic-info.html）。
该目录是静态分页 HTML：首页 /product-basic-info.html，第 N 页
/product-basic-info/p/N.html，每页 8 行；每行一个产品，产品名称本身就是条款 PDF
的链接（/Uploads/File/YYYY/MM/DD/xxx.pdf），另带险种和产品分类分级（P1/P2/P3）。

华泰人寿的产品目录在同构的人寿子站（life.ehuatai.com），结构一致，一并覆盖。

适配器只回答「目录里的哪一行是系统里的哪个产品、指向哪份 PDF」：翻页到末页、
按产品名匹配、按名称判定资料类型。不下载文件、不算哈希、不判重、不写库。
"""

import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .company_adapter import detect_type, normalize_text

BROWSER_HEADERS = {
    'user-agent': ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                   '(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36'),
    'accept-language': 'zh-CN,zh;q=0.9',
}

# 只收财险目录：人寿子站的产品基本信息（life.ehuatai.com/salesa.html）挂的是
# 一个产品一个 .zip 资料包，不是单份 PDF，入库侧没有解包能力，硬接会整批失败。
SITES = (
    ('https://pc.ehuatai.com', '/product-basic-info', '华泰财险'),
)

MAX_PAGES = 900


def first_page_url(origin, path):
    return urljoin(origin, path) + '.html'


def page_url(origin, path, number):
    return urljoin(origin, path) + ('.html' if number == 1 else f'/p/{number}.html')


def total_pages(page_html, default=1):
    """分页器里最大的 p/N.html 就是末页；没有分页器时视为单页。"""
    numbers = [int(value) for value in re.findall(r'/p/(\d+)\.html', page_html)]
    if not numbers:
        return default
    return max(1, min(max(numbers), MAX_PAGES))


def is_pdf_target(url):
    """只接 PDF。

    全量实测 884 页里有 13 行指向 .doc/.docx、14 行是 href="javascript:;"（站方压根
    没挂文件）。这些交给入库侧只会整条报 format 失败，放在发现层挡掉更干净。
    """
    parts = urlsplit(url)
    if parts.scheme and parts.scheme not in ('http', 'https'):
        return False
    return parts.path.lower().endswith('.pdf')


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


def parse_page(page_html):
    """解析一页目录，返回 [{name, href, category, grade}]。

    表格首行是表头，之后每行 <td><a href=...>产品名</a></td><td>险种</td><td>分级</td>。
    """
    soup = BeautifulSoup(page_html, 'html.parser')
    rows = []
    for table in soup.find_all('table'):
        for row in table.find_all('tr'):
            cells = row.find_all('td')
            if len(cells) < 2:
                continue
            link = cells[0].find('a', href=True)
            if link is None:
                continue
            name = _text(link)
            href = (link.get('href') or '').strip()
            if not name or not href:
                continue
            rows.append({
                'name': name,
                'href': href,
                'category': _text(cells[1]) if len(cells) > 1 else '',
                'grade': _text(cells[2]) if len(cells) > 2 else '',
            })
    return rows


def build_index(products):
    """把产品名归一化一次。884 页 × 8 行 × 产品数的规模下，逐行归一化是纯浪费。"""
    return [(product, normalize_text(product['name'])) for product in products]


def match_indexed(name, index):
    """官网产品名与系统产品名对齐：全等 → 系统名是官网名子串（取最长）→ 反向唯一。"""
    key = normalize_text(name)
    if not key:
        return []
    exact = [product for product, norm in index if norm == key]
    if exact:
        return exact
    contained = [(product, norm) for product, norm in index if norm and norm in key]
    if contained:
        longest = max(len(norm) for _, norm in contained)
        return [product for product, norm in contained if len(norm) == longest]
    reversed_match = [product for product, norm in index if key in norm]
    return reversed_match if len(reversed_match) == 1 else []


def match_products(name, products):
    return match_indexed(name, build_index(products))


class EhuataiGroupAdapter:
    key = 'ehuatai_group'

    def __init__(self, gateway):
        self.gateway = gateway

    async def discover_documents(self, company, products):
        candidates, searched, failures = [], [], []
        searched_ids, found = set(), set()
        seen, skipped = set(), []
        index = build_index(products)
        for origin, path, label in SITES:
            if not products:
                break
            number = 1
            pages = None
            while number <= MAX_PAGES:
                url = page_url(origin, path, number)
                try:
                    page = await self.gateway.fetch_page(url, {'headers': BROWSER_HEADERS})
                    rows = parse_page(page['html'])
                    if pages is None:
                        pages = total_pages(page['html'])
                        if pages > MAX_PAGES:
                            failures.append({'url': url,
                                             'message': f'华泰{label}产品目录已增至 {pages} 页，'
                                                        f'超过适配器上限 {MAX_PAGES} 页，本次只扫到第 '
                                                        f'{MAX_PAGES} 页'})
                except Exception as error:
                    failures.append({'url': url,
                                     'message': f'华泰{label}产品目录第 {number} 页读取失败：{error}',
                                     'productIds': [product['id'] for product in products]})
                    break
                searched.append(page['url'])
                if not rows:
                    # 目录整页解析不出产品，通常是改版或返回了跳转页：必须报出来，
                    # 否则会被当成「官网没有这些产品」静默放过。
                    failures.append({'url': url,
                                     'message': f'华泰{label}产品目录第 {number} 页未解析出任何产品'
                                                + (f'（分页显示共 {pages} 页）' if pages else '')})
                    break
                for row in rows:
                    target = urljoin(page['url'], row['href'])
                    if not is_pdf_target(target):
                        # 目录里有条目只挂了 Word 版或干脆没挂文件，按「无 PDF 资料」处理：
                        # 不产候选，也不把这个产品算成已找到。
                        skipped.append(target)
                        continue
                    matched = match_indexed(row['name'], index)
                    if not matched:
                        continue
                    ids = [product['id'] for product in matched]
                    ids = [product_id for product_id in ids if product_id not in searched_ids] or ids
                    searched_ids.update(ids)
                    found.update(ids)
                    kind = detect_type(row['name']) or 'clause'
                    dedupe = (target, kind, tuple(ids))
                    if dedupe in seen:
                        continue
                    seen.add(dedupe)
                    extra = '、'.join(part for part in (row['category'], row['grade']) if part)
                    candidates.append({
                        'productIds': ids,
                        'type': kind,
                        'title': row['name'],
                        'downloadUrl': target,
                        'sourcePageUrl': page['url'],
                        'sourceText': f'{row["name"]}（华泰{label}{"：" + extra if extra else ""}）',
                        'snapshotHtml': page['html'],
                    })
                if not rows or number >= (pages or 1):
                    break
                if products and all(product['id'] in found for product in products):
                    break
                number += 1
        not_found = [product['id'] for product in products if product['id'] not in found]
        notes = []
        if not_found and candidates:
            notes.append({
                'url': first_page_url(*SITES[0][:2]),
                'message': '华泰产品目录未确认覆盖以下产品：'
                           + '、'.join(product['name'] for product in products
                                       if product['id'] in not_found)
                           + (f'（目录中另有 {len(skipped)} 条只挂 Word 版或未挂文件，已跳过）'
                              if skipped else ''),
            })
        elif skipped:
            notes.append({'url': first_page_url(*SITES[0][:2]),
                          'message': f'华泰产品目录中有 {len(skipped)} 条只挂 Word 版或未挂文件，已跳过'})
        return {
            'candidates': candidates,
            'searchedPages': searched,
            'searchedSalesStatuses': [],
            'searchedProductIds': [product['id'] for product in products
                                   if product['id'] in searched_ids],
            'notFoundProductIds': not_found,
            'unsearchedProductIds': [],
            'pageFailures': failures + notes,
        }
