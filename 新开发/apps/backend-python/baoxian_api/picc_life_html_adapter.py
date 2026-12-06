"""中国人民保险集团（PICC）官网资料目录适配器。

集团站 picc.com 本身不发布产品材料，产品材料由子公司披露：人身险产品在人保寿险
「公开信息披露 - 产品信息」栏目，按在售 / 停售两个目录发布。两个目录都是静态分页
HTML（index.html、index_2.html ……），每页 6 个产品，产品行的资料单元格里用
onclick="product('编码','路径')" 挂出条款、说明书、费率表、现金价值全表。

适配器只做「这家公司哪些 URL 是哪个产品的哪类资料」这一件事：
逐个目录翻页、按产品名规范化全等匹配、把四个资料编码映射成系统资料类型。
不下载文件、不算哈希、不判重、不写库。
"""

import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .company_adapter import normalize_text

LIFE_ORIGIN = 'https://www.picclife.com'
ON_SALE_PATH = '/picclifewebsite/webfile/productInformations/'
STOPPED_PATH = '/picclifewebsite/webfile/stopProducts/'

# 资料标签优先，编码兜底：官网改编码时仍按文字识别，改文字时仍按编码识别。
KINDS_BY_LABEL = {
    '产品条款': 'clause',
    '产品说明书': 'prospectus',
    '产品说明': 'prospectus',
    '费率表': 'rate_table',
    '现金价值全表': 'cash_value_table',
    '现金价值表': 'cash_value_table',
}
KINDS_BY_CODE = {'1': 'clause', '2': 'prospectus', '3': 'prospectus',
                 '4': 'rate_table', '5': 'cash_value_table'}

DIRECTORY_TITLES = {
    ON_SALE_PATH: '在售',
    STOPPED_PATH: '停售',
}

# 目录 -> (标题, 该目录覆盖的产品销售状态)
SITE_DIRECTORIES = (
    (ON_SALE_PATH, '在售', {'on_sale'}),
    (STOPPED_PATH, '停售', {'stopped', 'off_sale', 'disabled'}),
)

# 官网域名 -> 目录主体。集团站 picc.com 无独立产品目录，落到人身险披露页。
HOST_SITES = (('picclife.com', 'life'), ('picc.com', 'life'))

MAX_PAGES = 300


def site_for(company):
    """按域名定位目录主体；documentEntryUrl 指向已知目录时以它为准。"""
    entry = (company.get('documentEntryUrl') or '').strip()
    site_url = (company.get('officialSiteUrl') or '').strip()
    host = (urlsplit(site_url or entry).hostname or '').lower()
    for domain, key in HOST_SITES:
        if host == domain or host.endswith('.' + domain):
            return key, LIFE_ORIGIN
    if entry:
        parsed = urlsplit(entry)
        if parsed.scheme and parsed.netloc:
            return 'life', f'{parsed.scheme}://{parsed.netloc}'
    raise ValueError('公司未配置人保官网地址')


def _page_url(origin, path, number):
    return urljoin(origin, path) + ('index.html' if number == 1 else f'index_{number}.html')


def total_pages(page_html, default=1):
    found = re.search(r'共\s*(\d+)\s*页', page_html)
    if not found:
        return default
    return max(1, min(int(found.group(1)), MAX_PAGES))


def _cell_text(cell):
    return re.sub(r'\s+', ' ', cell.get_text(' ', strip=True)).strip()


def parse_page(page_html):
    """解析一页目录，返回 [{name, docs:[{code,label,path}], extra}]。"""
    soup = BeautifulSoup(page_html, 'html.parser')
    rows = soup.select('tbody#dataTable tr') or soup.select('table tbody tr')
    products = []
    for row in rows:
        cells = row.find_all('td')
        if not cells:
            continue
        links = row.find_all('a', onclick=True)
        name = None
        for cell in cells:
            if cell.find('a', onclick=True):
                continue
            text = _cell_text(cell)
            if not text or text.isdigit():
                continue
            name = text
            break
        if not name:
            continue
        docs = []
        for link in links:
            found = re.search(r"product\(\s*'(\d+)'\s*,\s*'([^']+)'\s*\)", link.get('onclick') or '')
            if not found:
                continue
            label = _cell_text(link)
            docs.append({'code': found.group(1), 'label': label, 'path': found.group(2).strip()})
        products.append({
            'name': name,
            'docs': docs,
            'extra': _row_extra(cells),
        })
    return products


def _row_extra(cells):
    """停售页第 4 列是停售时间，在售页是历史版本标记，用于快照佐证。"""
    for cell in cells:
        text = _cell_text(cell)
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}', text):
            return f'停售时间 {text}'
    return ''


def document_kind(doc):
    kind = KINDS_BY_LABEL.get(doc['label'])
    if kind:
        return kind
    return KINDS_BY_CODE.get(doc['code'])


class PiccAdapter:
    key = 'picc'

    def __init__(self, gateway):
        self.gateway = gateway

    async def discover_documents(self, company, products):
        _, origin = site_for(company)
        candidates, searched, failures = [], [], []
        searched_statuses, searched_ids, found = [], set(), set()
        seen = set()
        for path, title, accepted in SITE_DIRECTORIES:
            status_products = [product for product in products if product.get('salesStatus') in accepted]
            if not status_products:
                continue
            status_ids = [product['id'] for product in status_products]
            number = 1
            while number <= MAX_PAGES:
                url = _page_url(origin, path, number)
                try:
                    page = await self.gateway.fetch_page(url)
                    rows = parse_page(page['html'])
                    pages = total_pages(page['html'])
                except Exception as error:
                    failures.append({'url': url, 'message': f'人保{title}目录第 {number} 页读取失败：{error}',
                                     'productIds': status_ids})
                    break
                searched.append(page['url'])
                if title not in searched_statuses:
                    searched_statuses.append(title)
                searched_ids.update(status_ids)
                if not rows and number < pages:
                    failures.append({'url': url, 'message': f'人保{title}目录第 {number} 页为空，但目录显示共 {pages} 页',
                                     'productIds': status_ids})
                    break
                for row in rows:
                    matched = [product for product in status_products
                               if normalize_text(product['name']) == normalize_text(row['name'])]
                    if not matched:
                        continue
                    ids = [product['id'] for product in matched]
                    found.update(ids)
                    extra = f'（{row["extra"]}）' if row['extra'] else ''
                    for doc in row['docs']:
                        kind = document_kind(doc)
                        target = urljoin(page['url'], doc['path'])
                        if urlsplit(target).scheme not in ('http', 'https'):
                            continue
                        if kind is None:
                            failures.append({'url': page['url'],
                                             'message': f'人保{title}目录资料类型无法确定：{row["name"]} {doc["label"] or doc["code"]}',
                                             'productIds': ids})
                            continue
                        dedupe = (target, kind, tuple(ids))
                        if dedupe in seen:
                            continue
                        seen.add(dedupe)
                        candidates.append({
                            'productIds': ids,
                            'type': kind,
                            'title': f'{row["name"]} {doc["label"] or kind}',
                            'downloadUrl': target,
                            'sourcePageUrl': page['url'],
                            'sourceText': f'{row["name"]}{extra}（人保{title}）：{doc["label"] or doc["code"]}',
                            'snapshotHtml': page['html'],
                        })
                if number >= pages or not rows:
                    break
                if all(product_id in found for product_id in status_ids):
                    break
                number += 1
            if number > MAX_PAGES:
                failures.append({'url': _page_url(origin, path, MAX_PAGES),
                                 'message': f'人保{title}目录超过适配器上限 {MAX_PAGES} 页，'
                                            '本次只扫到上限页',
                                 'productIds': status_ids})
        unsearched = [product['id'] for product in products
                      if product.get('salesStatus') not in {status for _, _, statuses in SITE_DIRECTORIES for status in statuses}]
        return {
            'candidates': candidates,
            'searchedPages': searched,
            'searchedSalesStatuses': searched_statuses,
            'searchedProductIds': [product['id'] for product in products
                                   if product['id'] in searched_ids and product['id'] not in unsearched],
            'notFoundProductIds': [product['id'] for product in products
                                   if product['id'] in searched_ids
                                   and product['id'] not in found
                                   and all(product['id'] not in failure.get('productIds', []) for failure in failures)],
            'unsearchedProductIds': unsearched,
            'pageFailures': failures,
        }
