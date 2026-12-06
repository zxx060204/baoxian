"""珠峰财产保险股份有限公司官网资料目录适配器。

「公开信息披露 - 产品基本信息」是一张 302KB 的静态长页，把全部险种的条款一次列全：

    https://www.zhufengic.com/xxpl/xxpl/cpjbxx/index.html

页面按险类分段（`<h2 class="h2_1">工程保险</h2>`），段内是表格：

    保险类型 | 险种名称（链接到 PDF） | 主附险类型 | 产品分类 | 销售状况

同一个 PDF 在「险种名称」和「主附险类型」两列各挂一次链接（后者锚文本只是「附加险」），
所以只认第二列那个链接——按行取第一个 `<a href="*.pdf">` 就正好是险种名称列，
顺序稳定。整页 1113 个 `.pdf` 锚点里只有 591 个不同地址（一稿两列的必然结果），
按行取第一个后是 584 行，与页面上真正列出的险种数一致；表外另有多份 PDF
（如「2025 社会责任报告」），不是产品资料，随行解析自然跳过。

文件名与锚文本一致，都以「条款」结尾，类型判定看锚文本即可；表格最后一列给在售/停售，
没写就按在售处理。整页一次请求、无分页。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import re
from urllib.parse import urljoin

from .company_adapter import detect_type
from .group_shared import BROWSER_HEADERS, build_index, match_indexed

PAGE = 'https://www.zhufengic.com/xxpl/xxpl/cpjbxx/index.html'
ROW = re.compile(r'<tr\b[^>]*>(.*?)</tr>', re.S | re.I)
CELL = re.compile(r'<td\b[^>]*>(.*?)</td>', re.S | re.I)
PDF_ANCHOR = re.compile(r'<a\b[^>]*href="([^"]+\.pdf)"[^>]*>(.*?)</a>', re.I | re.S)


def plain(value):
    return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', value)).strip()


def parse_rows(html):
    """返回 [{name, status, url}]，按 PDF 地址去重。"""
    rows, seen = [], set()
    for body in ROW.findall(html):
        anchor = PDF_ANCHOR.search(body)
        if not anchor:
            continue
        href, label = anchor.group(1), plain(anchor.group(2))
        if not label or href in seen:
            continue
        seen.add(href)
        cells = [plain(cell) for cell in CELL.findall(body)]
        status = '停售' if any('停售' in cell for cell in cells) else '在售'
        rows.append({'name': label, 'status': status, 'url': href})
    return rows


class ZhufengPropertyAdapter:
    key = 'zhufengic'

    def __init__(self, gateway):
        self.gateway = gateway

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        try:
            page = await self.gateway.fetch_page(PAGE, {'headers': BROWSER_HEADERS, 'render': 'never'})
        except Exception as error:
            return {
                'candidates': [], 'searchedPages': [], 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': [{'url': PAGE, 'message': f'珠峰财险产品基本信息读取失败：{error}',
                                  'productIds': all_ids}],
            }

        rows = parse_rows(page['html'])
        if not rows:
            return {
                'candidates': [], 'searchedPages': [page['url']], 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': [{'url': page['url'], 'message': '珠峰财险产品基本信息未解析出任何 PDF',
                                  'productIds': all_ids}],
            }

        index = build_index(products)
        candidates, found, seen = [], set(), set()
        for row in rows:
            matched = match_indexed(row['name'], index) if products else []
            if products and not matched:
                continue
            ids = [product['id'] for product in matched]
            kind = detect_type(row['name']) or 'clause'
            url = urljoin(page['url'], row['url'])
            dedupe = (url, kind, tuple(ids))
            if dedupe in seen:
                continue
            seen.add(dedupe)
            found.update(ids)
            candidates.append({
                'productIds': ids,
                'type': kind,
                'title': row['name'],
                'downloadUrl': url,
                'sourcePageUrl': page['url'],
                'sourceText': f"{row['name']}（珠峰财险，{row['status']}）",
                'snapshotKind': 'html_excerpt',
                'snapshotHtml': f'<p data-name="{row["name"]}" data-status="{row["status"]}">{row["name"]}</p>',
            })

        not_found = [product['id'] for product in products if product['id'] not in found]
        return {
            'candidates': candidates,
            'searchedPages': [page['url']],
            'searchedSalesStatuses': ['在售', '停售'],
            'searchedProductIds': all_ids,
            'notFoundProductIds': not_found,
            'unsearchedProductIds': [],
            'pageFailures': [],
        }
