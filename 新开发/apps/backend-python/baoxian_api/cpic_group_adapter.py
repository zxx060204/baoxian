"""中国太平洋保险（集团）官网资料目录适配器。

集团站 cpic.com.cn 的入口页被 WAF 拦（403），但「公开信息披露」下的产品目录本身是
静态分页 HTML，可以直接读：

* 集团互联网保险产品信息
  /jkx/gkxxpl/hlwbxxx/hlwbxcpxx/index.shtml（index_2.shtml … index_N.shtml）
  表头：序号｜产品名称｜条款下载｜费率表下载｜报备文件编号｜备案编号
* 太保人寿产品目录
  life.cpic.com.cn/xrsbx/gkxxpl/jbxx/gsgk/jydbxcpmljtk/tbcp/ywx/index.shtml
  表头：产品名称｜费率表｜现金价值全表｜产品说明｜披露日期

两张表的列数不同，但都能用「表头文字决定列含义」统一解析：含条款→clause、
含费率→rate_table、含现金价值→cash_value_table、含说明→prospectus，
序号 / 编号 / 日期这类列直接跳过。

适配器只定位 URL 与资料类型，不下载、不算哈希、不判重、不写库。
"""

import re
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import BeautifulSoup

from .company_adapter import detect_type, matching_products, normalize_text

BROWSER_HEADERS = {
    'user-agent': ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                   '(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36'),
    'accept-language': 'zh-CN,zh;q=0.9',
}

# (首页地址, 主体名, 翻页模板)。模板里的 {n} 换成页码。
DIRECTORIES = (
    ('https://www.cpic.com.cn/jkx/gkxxpl/hlwbxxx/hlwbxcpxx/index.shtml',
     '太保集团互联网保险', 'https://www.cpic.com.cn/jkx/gkxxpl/hlwbxxx/hlwbxcpxx/index_{n}.shtml'),
    ('https://life.cpic.com.cn/xrsbx/gkxxpl/jbxx/gsgk/jydbxcpmljtk/tbcp/ywx/index.shtml',
     '太保人寿', 'https://life.cpic.com.cn/xrsbx/gkxxpl/jbxx/gsgk/jydbxcpmljtk/tbcp/ywx/index_{n}.shtml'),
)

MAX_PAGES = 60

# 表头文字 → 资料类型。顺序有意义：先判「现金价值」「费率」，再判「说明」「条款」。
HEADER_KINDS = (
    ('现金价值', 'cash_value_table'),
    ('费率', 'rate_table'),
    ('保费', 'rate_table'),
    ('说明书', 'prospectus'),
    ('产品说明', 'prospectus'),
    ('条款', 'clause'),
)
NAME_HEADERS = ('产品名称', '产品名', '保险产品名称')


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


def header_kind(text):
    for keyword, kind in HEADER_KINDS:
        if keyword in text:
            return kind
    return None


def total_pages(page_html, default=1):
    numbers = [int(value) for value in re.findall(r'index_(\d+)\.shtml', page_html)]
    if not numbers:
        return default
    return max(1, min(max(numbers), MAX_PAGES))


def parse_page(page_html):
    """返回 [{name, docs:[{kind, href, label}]}]，按表头定位产品名列与资料列。

    两张目录的表头一处在 <td>（集团互联网保险）、一处在 <thead><th>（太保人寿），
    所以单元格统一用 td/th 取。人寿目录的链接是 PDF 预览页
    /mpdfjs/pdf.html?file=/upload/resources/...pdf，要取出 file 参数才是真地址。
    """
    soup = BeautifulSoup(page_html, 'html.parser')
    rows = []
    for table in soup.find_all('table'):
        header_cells = None
        for row in table.find_all('tr'):
            cells = row.find_all(['td', 'th'])
            if len(cells) < 3:
                header_cells = None
                continue
            texts = [_text(cell) for cell in cells]
            if header_cells is None:
                if any(any(keyword in text for keyword in NAME_HEADERS) for text in texts):
                    header_cells = ['name' if any(keyword in text for keyword in NAME_HEADERS)
                                    else header_kind(text) for text in texts]
                continue
            name_index = next((index for index, kind in enumerate(header_cells) if kind == 'name'), None)
            if name_index is None or name_index >= len(cells):
                continue
            name = _text(cells[name_index])
            if not name or name.isdigit():
                continue
            docs = []
            # 太保人寿把「产品名称及条款」合成一列，条款 PDF 就挂在这个名称链接上。
            name_link = cells[name_index].find('a', href=True)
            if name_link is not None:
                name_href = pdf_target(name_link.get('href') or '')
                if re.search(r'\.pdf(?:[?#]|$)', name_href, re.I) and not name_href.startswith('javascript'):
                    docs.append({'kind': 'clause', 'href': name_href, 'label': name})
            for index, kind in enumerate(header_cells):
                if kind in (None, 'name') or index >= len(cells):
                    continue
                link = cells[index].find('a', href=True)
                if link is None:
                    continue
                href = pdf_target(link.get('href') or '')
                if not href or href.startswith('javascript'):
                    continue
                docs.append({'kind': kind, 'href': href, 'label': _text(link) or kind})
            if docs:
                rows.append({'name': name, 'docs': docs})
    return rows


def pdf_target(href):
    """PDF 预览页 -> 真实 PDF 地址；普通链接原样返回。"""
    href = href.strip()
    match = re.search(r'[?&]file=([^&]+)', href)
    if match:
        return unquote(match.group(1))
    return href


def match_products(name, products):
    key = normalize_text(name)
    if not key:
        return []
    exact = [product for product in products if normalize_text(product['name']) == key]
    if exact:
        return exact
    contained = matching_products(name, products)
    if contained:
        longest = max(len(normalize_text(product['name'])) for product in contained)
        return [product for product in contained
                if len(normalize_text(product['name'])) == longest]
    reversed_match = [product for product in products if key in normalize_text(product['name'])]
    return reversed_match if len(reversed_match) == 1 else []


class CpicGroupAdapter:
    key = 'cpic_group'

    def __init__(self, gateway):
        self.gateway = gateway

    async def discover_documents(self, company, products):
        candidates, searched, failures = [], [], []
        found, seen = set(), set()
        for first_url, label, template in DIRECTORIES:
            if not products:
                break
            number, pages = 1, None
            while number <= MAX_PAGES:
                url = first_url if number == 1 else template.format(n=number)
                try:
                    page = await self.gateway.fetch_page(url, {'headers': BROWSER_HEADERS})
                    rows = parse_page(page['html'])
                    if pages is None:
                        # 分页器只显示 10 个页码（1…10 → 7…14 滚动），首页上看到的
                        # 最大页码并不是总页数，只能当提示，不能当上限。
                        pages = total_pages(page['html'])
                except Exception as error:
                    # 越过最后一页时站点直接 404，这是正常收尾，不是失败。
                    if getattr(error, 'status', None) == 404 and pages and number > pages:
                        break
                    failures.append({'url': url,
                                     'message': f'{label}产品目录第 {number} 页读取失败：{error}',
                                     'productIds': [product['id'] for product in products]})
                    break
                searched.append(page['url'])
                if not rows:
                    # 声明里有这一页却是空的，才是异常；超出声明页数的空页就是结尾。
                    if pages and number <= pages:
                        failures.append({'url': url,
                                         'message': f'{label}产品目录第 {number} 页未解析出任何产品'
                                                    f'（分页显示共 {pages} 页）'})
                    break
                for row in rows:
                    matched = match_products(row['name'], products)
                    if not matched:
                        continue
                    ids = [product['id'] for product in matched]
                    found.update(ids)
                    for doc in row['docs']:
                        target = urljoin(page['url'], doc['href'])
                        if urlsplit(target).scheme not in ('http', 'https'):
                            continue
                        kind = doc['kind'] or detect_type(row['name'])
                        if kind is None:
                            failures.append({'url': page['url'],
                                             'message': f'{label}资料类型无法确定：{row["name"]} {doc["href"]}',
                                             'productIds': ids})
                            continue
                        dedupe = (target, kind, tuple(ids))
                        if dedupe in seen:
                            continue
                        seen.add(dedupe)
                        candidates.append({
                            'productIds': ids,
                            'type': kind,
                            'title': f'{row["name"]} {doc["label"]}',
                            'downloadUrl': target,
                            'sourcePageUrl': page['url'],
                            'sourceText': f'{row["name"]}（{label}）',
                            'snapshotHtml': page['html'],
                        })
                if products and all(product['id'] in found for product in products):
                    break
                number += 1
            if number > MAX_PAGES:
                failures.append({'url': first_url,
                                 'message': f'{label}产品目录超过适配器上限 {MAX_PAGES} 页，'
                                            '本次只扫到上限页',
                                 'productIds': [product['id'] for product in products]})
        # 有页面没读到（含被上限截断）时，未命中的产品只能算 unsearched，不能算「官网没有」。
        unsearched = [product['id'] for product in products] if failures else []
        not_found = [product['id'] for product in products
                     if product['id'] not in found and product['id'] not in unsearched]
        return {
            'candidates': candidates,
            'searchedPages': searched,
            'searchedSalesStatuses': [],
            'searchedProductIds': [] if unsearched else
                                  [product['id'] for product in products if product['id'] in found],
            'notFoundProductIds': not_found,
            'unsearchedProductIds': unsearched,
            'pageFailures': failures,
        }
