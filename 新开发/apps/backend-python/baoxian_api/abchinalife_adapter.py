"""农银人寿保险股份有限公司官网资料目录适配器。

「信息披露 - 基本信息 - 保险产品信息披露」下分在售、停售两个目录，都是 TRS CMS 的
静态分页列表，而且**资料直接挂在列表表格里**，不用再进详情页：

    在售 https://www.abchinalife.com/xxpl/jbxx/bxcpxxpl/zsbxcpml/index.shtml
    停售 https://www.abchinalife.com/xxpl/jbxx/bxcpxxpl/tsbxcpml/index.shtml

表格每行一个产品，第一列是产品全名，第二列是一个折叠下拉（`ul.select-view`），
里面挂 2~4 个 PDF：产品条款-YYYYMMDD / 费率表 / 现金价值表 / 产品说明书-YYYYMMDD。
锚文本本身就是资料类型，所以类型判定只看锚文本；日期后缀只是版本标记，去掉后再入库。

分页命名有个坑：第 1 页是 `index.shtml`，第 2 页起是 `index_2.shtml`
（**没有** `index_1.shtml`），总页数只能从页脚「尾页」链接里读，
在售 6 页、停售 18 页。

站点 TLS 配置停留在没有 RFC 5746 的年代，纯 httpx 直连会报
`UNSAFE_LEGACY_RENEGOTIATION_DISABLED`，由 tls_compat 那层兜住。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import re
from urllib.parse import urljoin

from .company_adapter import detect_type
from .group_shared import BROWSER_HEADERS, build_index, match_indexed

BASE = 'https://www.abchinalife.com'
COLUMNS = (
    ('在售', '/xxpl/jbxx/bxcpxxpl/zsbxcpml/'),
    ('停售', '/xxpl/jbxx/bxcpxxpl/tsbxcpml/'),
)

ROW = re.compile(r'<tr\b[^>]*>(.*?)</tr>', re.S | re.I)
FIRST_CELL = re.compile(r'<td\b[^>]*>(.*?)</td>', re.S | re.I)
PDF_ANCHOR = re.compile(r'<a\b[^>]*href="([^"]+\.pdf)"[^>]*>(.*?)</a>', re.I | re.S)
LAST_PAGE = re.compile(r'>\s*尾页\s*</a>')
PAGE_NUMBER = re.compile(r'index_(\d+)\.shtml')
DATE_SUFFIX = re.compile(r'[-_－]\s*\d{8}$')


def page_url(path, number):
    """第 1 页是 index.shtml，往后是 index_2.shtml、index_3.shtml……"""
    return f'{BASE}{path}{"index.shtml" if number == 1 else f"index_{number}.shtml"}'


def last_page_number(html):
    numbers = [int(value) for value in PAGE_NUMBER.findall(html)]
    return max(numbers) if numbers else 1


def clean_label(label):
    text = re.sub(r'<[^>]+>', '', label)
    text = re.sub(r'\s+', ' ', text).strip()
    return DATE_SUFFIX.sub('', text).strip()


def parse_rows(html):
    """返回 [(产品名, [{kind, url, label}])]，无 PDF 的行直接跳过。"""
    rows = []
    for body in ROW.findall(html):
        cell = FIRST_CELL.search(body)
        if not cell:
            continue
        name = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', cell.group(1))).strip()
        if not name or '产品名称' in name:
            continue
        documents, seen = [], set()
        for href, label in PDF_ANCHOR.findall(body):
            text = clean_label(label)
            kind = detect_type(text)
            if not kind or href in seen:
                continue
            seen.add(href)
            documents.append({'kind': kind, 'url': href, 'label': text})
        if documents:
            rows.append((name, documents))
    return rows


class AbcLifeAdapter:
    key = 'abchinalife'

    def __init__(self, gateway):
        self.gateway = gateway

    async def _page(self, url):
        return await self.gateway.fetch_page(url, {'headers': BROWSER_HEADERS, 'render': 'never'})

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        entries, searched, failures = [], [], []
        failed_columns = []

        for status, path in COLUMNS:
            first = page_url(path, 1)
            try:
                page = await self._page(first)
            except Exception as error:
                failed_columns.append(status)
                failures.append({'url': first,
                                 'message': f'农银人寿{status}目录第 1 页读取失败：{error}',
                                 'productIds': all_ids})
                continue
            searched.append(page['url'])
            rows = parse_rows(page['html'])
            if not rows:
                failures.append({'url': first,
                                 'message': f'农银人寿{status}目录第 1 页未解析出含 PDF 的产品行',
                                 'productIds': all_ids})
            for name, documents in rows:
                entries.append({'name': name, 'status': status, 'page': page['url'],
                                'documents': documents})

            for number in range(2, last_page_number(page['html']) + 1):
                url = page_url(path, number)
                try:
                    page = await self._page(url)
                except Exception as error:
                    failures.append({'url': url,
                                     'message': f'农银人寿{status}目录第 {number} 页读取失败：{error}',
                                     'productIds': all_ids})
                    break
                searched.append(page['url'])
                for name, documents in parse_rows(page['html']):
                    entries.append({'name': name, 'status': status, 'page': page['url'],
                                    'documents': documents})

        if not entries:
            return {
                'candidates': [], 'searchedPages': searched, 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': failures or [{'url': BASE, 'message': '农银人寿产品目录未解析出任何产品',
                                              'productIds': all_ids}],
            }

        index = build_index(products)
        candidates, found, seen = [], set(), set()
        for entry in entries:
            matched = match_indexed(entry['name'], index) if products else []
            if products and not matched:
                continue
            ids = [product['id'] for product in matched]
            found.update(ids)
            for document in entry['documents']:
                url = urljoin(entry['page'], document['url'])
                dedupe = (url, document['kind'], tuple(ids))
                if dedupe in seen:
                    continue
                seen.add(dedupe)
                candidates.append({
                    'productIds': ids,
                    'type': document['kind'],
                    'title': f"{entry['name']} {document['label']}".strip(),
                    'downloadUrl': url,
                    'sourcePageUrl': entry['page'],
                    'sourceText': f"{entry['name']}（农银人寿，{entry['status']}）",
                    'snapshotKind': 'html_excerpt',
                    'snapshotHtml': f'<p data-name="{entry["name"]}" data-status="{entry["status"]}">'
                                    f'{document["label"]}</p>',
                })

        failed_ids = {product_id for failure in failures
                      for product_id in failure.get('productIds') or []}
        not_found = [product['id'] for product in products
                     if product['id'] not in found and product['id'] not in failed_ids]
        unsearched = all_ids if failed_columns else []
        return {
            'candidates': candidates,
            'searchedPages': searched,
            'searchedSalesStatuses': [status for status, _ in COLUMNS if status not in failed_columns],
            'searchedProductIds': [] if unsearched else all_ids,
            'notFoundProductIds': not_found,
            'unsearchedProductIds': unsearched,
            'pageFailures': failures,
        }
