"""交银人寿保险有限公司官网资料目录适配器。

「公开信息披露 - 基本信息 - 产品基本信息」下是自研 CMS 的静态分页列表：

    在售              https://www.bocommlife.com/110425/index.html
    2024 年及之后停售  https://www.bocommlife.com/110431/index.html
    2024 年之前停售    https://www.bocommlife.com/110426/index.html（栏目在，但没有任何条目）

分页命名是 `index.html` + `index1.html` … `index{N-1}.html`（**页码从 1 起、没有 index0**），
总页数写在分页条里：`总共<i>76</i>条</b><b>共<span>1</span>页`。翻到 `index{N}.html` 是 404。

列表条目是「`<a href="/110425/detail113971.html"><li><span>产品名</span></li></a>`」，
资料要再进详情页。详情页是一张两列的表：第一列写材料类型（产品条款 / 产品说明 / 产品费率表 /
产品现金价值表），第二列才是 `点击查看` 指向 `/static/attach/*.pdf`——所以类型判定不能看锚文本
（全是「点击查看」），必须按所在行的第一个单元格判断。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import re
from urllib.parse import urljoin

from .company_adapter import detect_type
from .group_shared import BROWSER_HEADERS, build_index, match_indexed

BASE = 'https://www.bocommlife.com'
COLUMNS = (
    ('在售', '/110425/'),
    ('停售', '/110431/'),
)

ITEM = re.compile(r'<a[^>]+href="(/\d+/detail\d+\.html)"[^>]*>\s*<li>\s*<span>(.*?)</span>', re.S | re.I)
PAGE_TOTAL = re.compile(r'共<span>\s*(\d+)\s*</span>\s*页')
ROW = re.compile(r'<tr\b[^>]*>(.*?)</tr>', re.S | re.I)
CELL = re.compile(r'<t[dh]\b[^>]*>(.*?)</t[dh]>', re.S | re.I)
PDF_ANCHOR = re.compile(r'<a\b[^>]*href="([^"]+\.pdf)"', re.I)


def page_url(path, number):
    """第 1 页是 index.html，第 N 页是 index{N-1}.html。"""
    return f'{BASE}{path}{"index.html" if number == 1 else f"index{number - 1}.html"}'


def page_count(html):
    found = PAGE_TOTAL.search(html)
    return max(1, int(found.group(1))) if found else 1


def plain(value):
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', value)).strip()


def parse_list(html):
    rows, seen = [], set()
    for href, body in ITEM.findall(html):
        name = plain(body)
        if not name or href in seen:
            continue
        seen.add(href)
        rows.append((name, href))
    return rows


def parse_detail(html):
    """返回 [{kind, url, label}]：类型取行首单元格，地址取该行里的 PDF。"""
    documents, seen = [], set()
    for body in ROW.findall(html):
        cells = CELL.findall(body)
        if len(cells) < 2:
            continue
        label = plain(cells[0])
        kind = detect_type(label)
        if not kind:
            continue
        anchor = PDF_ANCHOR.search(body)
        if not anchor or anchor.group(1) in seen:
            continue
        seen.add(anchor.group(1))
        documents.append({'kind': kind, 'url': anchor.group(1), 'label': label})
    return documents


class BocommLifeAdapter:
    key = 'bocommlife'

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
                                 'message': f'交银人寿{status}目录第 1 页读取失败：{error}',
                                 'productIds': all_ids})
                continue
            searched.append(page['url'])
            items = parse_list(page['html'])
            if not items:
                failures.append({'url': first,
                                 'message': f'交银人寿{status}目录第 1 页未解析出产品条目',
                                 'productIds': all_ids})
            for name, href in items:
                entries.append({'name': name, 'status': status, 'url': urljoin(first, href)})

            for number in range(2, page_count(page['html']) + 1):
                url = page_url(path, number)
                try:
                    page = await self._page(url)
                except Exception as error:
                    failures.append({'url': url,
                                     'message': f'交银人寿{status}目录第 {number} 页读取失败：{error}',
                                     'productIds': all_ids})
                    break
                searched.append(page['url'])
                for name, href in parse_list(page['html']):
                    entries.append({'name': name, 'status': status, 'url': urljoin(url, href)})

        if not entries:
            return {
                'candidates': [], 'searchedPages': searched, 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': failures or [{'url': BASE, 'message': '交银人寿产品目录未解析出任何产品',
                                              'productIds': all_ids}],
            }

        index = build_index(products)
        candidates, found, seen = [], set(), set()
        for entry in entries:
            matched = match_indexed(entry['name'], index) if products else []
            if products and not matched:
                continue
            ids = [product['id'] for product in matched]
            try:
                page = await self._page(entry['url'])
            except Exception as error:
                failures.append({'url': entry['url'],
                                 'message': f"{entry['name']} 详情页读取失败：{error}",
                                 'productIds': ids})
                continue
            documents = parse_detail(page['html'])
            if not documents:
                failures.append({'url': entry['url'],
                                 'message': f"{entry['name']} 详情页未解析出任何 PDF",
                                 'productIds': ids})
                continue
            found.update(ids)
            for document in documents:
                url = urljoin(entry['url'], document['url'])
                dedupe = (url, document['kind'], tuple(ids))
                if dedupe in seen:
                    continue
                seen.add(dedupe)
                candidates.append({
                    'productIds': ids,
                    'type': document['kind'],
                    'title': f"{entry['name']} {document['label']}".strip(),
                    'downloadUrl': url,
                    'sourcePageUrl': entry['url'],
                    'sourceText': f"{entry['name']}（交银人寿，{entry['status']}）",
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
