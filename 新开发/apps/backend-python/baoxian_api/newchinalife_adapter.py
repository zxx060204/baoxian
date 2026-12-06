"""新华人寿保险股份有限公司官网资料目录适配器。

「公开信息披露 - 基本信息 - 产品基本信息」是一张带分页的产品表：

    第 1 页 https://www.newchinalife.com/node/372
    第 N 页 https://www.newchinalife.com/node/372_<N>   （2 ~ 86）

注意分页不是查询参数：带 `?p0=30` 只会返回一个空壳（那是其他栏目的分页写法），
必须用 `/node/372_<页码>` 这种路径式分页。页脚写着「共 86 页，852 条」，每页 10 行。

每行 6 列：序号 / 产品名称 / 险种分类 / 状态 / 产品披露材料 / 产品分类分级。
披露材料列的四类资料有两种指向：

    费率表、现金价值表 → static-cdn 上的直链 PDF
    条款、产品说明书    → /node/670?riskCode=...&status=1&productName=... 之类的中转页

中转页里才是真正的 PDF 锚点，一个产品可能挂两版（现行版 + 历史版），锚文本就是产品
全名。所以条款 / 说明书要做第二次请求，并把「近三年通知及材料」这类导航 PDF 排掉
（它的锚文本不含产品名）。

产品名带「新华人寿保险股份有限公司」前缀，匹配前剥掉。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .company_adapter import detect_type
from .group_shared import BROWSER_HEADERS, build_index, clamp_pages, match_indexed

BASE = 'https://www.newchinalife.com'
FIRST_PAGE = BASE + '/node/372'
PAGE_URL = BASE + '/node/372_{page}'
COMPANY_PREFIXES = ('新华人寿保险股份有限公司', '新华保险')
MAX_PAGES = 200

ROW = re.compile(r'<tr[^>]*>(.*?)</tr>', re.S)
CELL = re.compile(r'<td[^>]*>(.*?)</td>', re.S)
PAGES = re.compile(r'共\s*(\d+)\s*页')
TAG = re.compile(r'<[^>]+>')
LABELS = {'clause': '条款', 'prospectus': '产品说明书',
          'rate_table': '费率表', 'cash_value_table': '现金价值表'}


def text_of(value):
    return re.sub(r'\s+', ' ', TAG.sub('', value or '')).strip()


def product_name(value):
    name = re.sub(r'\s+', ' ', value or '').strip()
    for prefix in COMPANY_PREFIXES:
        if name.startswith(prefix):
            return name[len(prefix):].strip()
    return name


def total_pages(html):
    found = PAGES.search(html or '')
    return int(found.group(1)) if found else 1


def parse_page(html):
    """返回 [{name, status, kind, url, label}]；条款 / 说明书的 url 是中转页。"""
    soup = BeautifulSoup(html or '', 'html.parser')
    rows = []
    for body in ROW.findall(html or ''):
        cells = CELL.findall(body)
        if len(cells) < 5:
            continue
        name = product_name(text_of(cells[1]))
        if not name:
            continue
        status = '停售' if '停售' in text_of(cells[3]) else '在售'
        for anchor in BeautifulSoup(cells[4], 'html.parser').select('a[href]'):
            label = anchor.get_text(' ', strip=True)
            kind = detect_type(label)
            if not kind:
                continue
            href = (anchor.get('href') or '').strip()
            if not href:
                continue
            rows.append({'name': name, 'status': status, 'kind': kind,
                         'label': LABELS.get(kind, label), 'url': urljoin(BASE, href)})
    return rows


def parse_detail(html, name):
    """中转页里锚文本等于产品全名的 PDF 才是这个产品的文件。"""
    soup = BeautifulSoup(html or '', 'html.parser')
    urls = []
    for anchor in soup.select('a[href]'):
        href = (anchor.get('href') or '').strip()
        if not href.lower().endswith('.pdf'):
            continue
        text = anchor.get_text(' ', strip=True)
        if name and name not in text:
            continue
        url = urljoin(BASE, href)
        if url not in urls:
            urls.append(url)
    return urls


class NewChinaLifeAdapter:
    key = 'newchinalife'

    def __init__(self, gateway):
        self.gateway = gateway

    async def _get(self, url):
        return await self.gateway.fetch_page(url, {'headers': BROWSER_HEADERS,
                                                   'render': 'never'})

    async def _catalog(self, searched, failures, all_ids):
        rows = []
        try:
            page = await self._get(FIRST_PAGE)
        except Exception as error:
            failures.append({'url': FIRST_PAGE,
                             'message': f'新华保险产品目录第 1 页读取失败：{error}',
                             'productIds': all_ids})
            return rows, False
        searched.append(page['url'])
        rows.extend(parse_page(page['html']))
        total, truncated = clamp_pages(total_pages(page['html']), MAX_PAGES)
        if truncated:
            failures.append({'url': FIRST_PAGE,
                             'message': f'新华保险产品目录超过适配器上限 {MAX_PAGES} 页，'
                                        '本次只扫到上限页',
                             'productIds': all_ids})
            return rows, False
        for number in range(2, total + 1):
            url = PAGE_URL.format(page=number)
            try:
                page = await self._get(url)
            except Exception as error:
                failures.append({'url': url,
                                 'message': f'新华保险产品目录第 {number} 页读取失败：{error}',
                                 'productIds': all_ids})
                break
            searched.append(page['url'])
            rows.extend(parse_page(page['html']))
        return rows, True

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        searched, failures = [], []
        rows, ok = await self._catalog(searched, failures, all_ids)

        if not rows:
            return {
                'candidates': [], 'searchedPages': searched, 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': failures or [{'url': FIRST_PAGE,
                                              'message': '新华保险产品目录未解析出任何产品',
                                              'productIds': all_ids}],
            }

        index = build_index(products)
        candidates, found, seen = [], set(), set()
        detail_cache = {}
        for row in rows:
            matched = match_indexed(row['name'], index)
            if not matched:
                continue
            ids = [product['id'] for product in matched]
            targets = [row['url']]
            if not row['url'].lower().endswith('.pdf'):
                if row['url'] in detail_cache:
                    targets = detail_cache[row['url']]
                else:
                    try:
                        page = await self._get(row['url'])
                        targets = parse_detail(page['html'], row['name'])
                    except Exception as error:
                        failures.append({'url': row['url'],
                                         'message': f"{row['name']} {row['label']}页读取失败：{error}",
                                         'productIds': ids})
                        continue
                    detail_cache[row['url']] = targets
                if not targets:
                    failures.append({'url': row['url'],
                                     'message': f"{row['name']} {row['label']}页未找到 PDF",
                                     'productIds': ids})
                    continue
            found.update(ids)
            for url in targets:
                dedupe = (url, row['kind'], tuple(ids))
                if dedupe in seen:
                    continue
                seen.add(dedupe)
                candidates.append({
                    'productIds': ids,
                    'type': row['kind'],
                    'title': f"{row['name']} {row['label']}".strip(),
                    'downloadUrl': url,
                    'sourcePageUrl': row['url'],
                    'sourceText': f"{row['name']}（新华保险，{row['status']}）",
                    'snapshotKind': 'html_excerpt',
                    'snapshotHtml': f'<p data-name="{row["name"]}" data-status="{row["status"]}">'
                                    f'{row["label"]}</p>',
                })

        failed_ids = {product_id for failure in failures
                      for product_id in failure.get('productIds') or []}
        not_found = [product['id'] for product in products
                     if product['id'] not in found and product['id'] not in failed_ids]
        unsearched = all_ids if not ok else []
        return {
            'candidates': candidates,
            'searchedPages': searched,
            'searchedSalesStatuses': ['在售', '停售'],
            'searchedProductIds': [] if unsearched else all_ids,
            'notFoundProductIds': not_found,
            'unsearchedProductIds': unsearched,
            'pageFailures': failures,
        }
