"""鼎和财产保险股份有限公司官网资料目录适配器。

「公开信息披露 - 互联网保险信息 - 互联网保险产品信息披露」

    https://www.edhic.com/shop/xxpl/cpxxpl

页面本身是空壳表格，503 行数据一次性落在同源静态 JSON 里：

    GET /shop/jsonfile/ProductDisclosureJson/ProductDisclosureJson.json
      -> [ {productName, list: [{recordName, recordNumber, productKindLink, num}]} , ... ]

124 个产品分组、503 行。`productKindLink` 是三种形态混在一起：

- `.../cxtk/tk/<中文名>.pdf`、`/shop/terms/car/<中文名>.pdf`（63 行，直链 PDF）
- `/SunTRM/servlet/GetImage?<不透明串>`、`image.edhic.com/SunICMS/sl?p<32位>`
  （428 行 / 158 个唯一地址）——抽样 12 个：5 个 `%PDF-`、7 个 docx

所以动态地址只能逐份看字节，适配器不做预检（158 次额外请求不划算），照实下发，
由下载器的 `%PDF-` 判定兜底：docx 那部分会在下载阶段被跳过，不是目录漏项。

坑：地址里的中文未转义、`GetImage` 的凭据串里带 `+` `/` `=`，不能重新编码，只能原样拼。
适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import json

from .group_shared import BROWSER_HEADERS, build_index, match_indexed

BASE = 'https://www.edhic.com'
ENTRY = BASE + '/shop/xxpl/cpxxpl'
FEED = BASE + '/shop/jsonfile/ProductDisclosureJson/ProductDisclosureJson.json'

HEADERS = dict(BROWSER_HEADERS, **{'referer': ENTRY, 'accept': 'application/json,*/*'})


def doc_kind(title):
    if '费率' in title:
        return 'rate_table'
    if '说明书' in title or '产品说明' in title:
        return 'prospectus'
    if '现金价值' in title:
        return 'cash_value_table'
    return 'clause'


def parse_feed(text):
    """返回 [(productName, {title, kind, url})]，按资料地址原地去重。"""
    data = json.loads(text)
    items, seen = [], set()
    for group in data if isinstance(data, list) else []:
        product = (group.get('productName') or '').strip()
        for row in group.get('list') or []:
            title = (row.get('recordName') or '').strip()
            url = (row.get('productKindLink') or '').strip()
            if not title or not url.lower().startswith('http'):
                continue
            if url in seen:
                continue
            seen.add(url)
            items.append({'productName': product, 'title': title,
                          'kind': doc_kind(title), 'url': url,
                          'recordNumber': (row.get('recordNumber') or '').strip()})
    return items


class DinghePropertyAdapter:
    key = 'dinghe_property'

    def __init__(self, gateway):
        self.gateway = gateway

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        try:
            page = await self.gateway.fetch_page(FEED, {'headers': HEADERS, 'render': 'never'})
            items = parse_feed(page['html'])
        except Exception as error:
            return {
                'candidates': [], 'searchedPages': [], 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': [{'url': FEED, 'productIds': all_ids,
                                  'message': f'鼎和产品披露 JSON 读取失败：{error}'}],
            }

        if not items:
            return {
                'candidates': [], 'searchedPages': [page['url']], 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': [{'url': FEED, 'productIds': all_ids,
                                  'message': '鼎和产品披露 JSON 里没有解析出资料地址'}],
            }

        index = build_index(products)
        candidates, found, seen_candidate = [], set(), set()
        for item in items:
            matched = match_indexed(item['title'], index) if products else []
            if products and not matched:
                continue
            ids = [product['id'] for product in matched]
            dedupe = (item['url'], item['kind'], tuple(ids))
            if dedupe in seen_candidate:
                continue
            seen_candidate.add(dedupe)
            found.update(ids)
            source = item['productName'] or '互联网保险产品信息披露'
            candidates.append({
                'productIds': ids,
                'type': item['kind'],
                'title': item['title'],
                'downloadUrl': item['url'],
                'sourcePageUrl': ENTRY,
                'sourceText': f"{item['title']}（鼎和财险，{source}"
                              f"{'，' + item['recordNumber'] if item['recordNumber'] else ''}）",
                'snapshotKind': 'html_excerpt',
                'snapshotHtml': '<pre>' + json.dumps(
                    {'title': item['title'], 'product': item['productName'],
                     'recordNumber': item['recordNumber']}, ensure_ascii=False) + '</pre>',
            })

        return {
            'candidates': candidates,
            'searchedPages': [page['url']],
            'searchedSalesStatuses': ['在售', '停售'],
            'searchedProductIds': all_ids,
            'notFoundProductIds': [product['id'] for product in products
                                   if product['id'] not in found],
            'unsearchedProductIds': [],
            'pageFailures': [],
        }
