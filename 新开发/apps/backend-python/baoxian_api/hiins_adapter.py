"""现代财产保险（中国）有限公司官网资料目录适配器。

官网是 Nuxt 3，`/productInfo`（公开信息披露）在浏览器里看不出内容，数据全在同源网关：

    GET /api-gateway/api/new-web-cms/getMenuList/publicInfo
      -> 频道树：baseInfo / productBaseInfo / planRisk / yearInfo / special …

    GET /api-gateway/api/new-web-cms/public-info/productBaseInfo?pageNum=1&pageSize=100
      -> {"status":200,"data":{"body":{"total":1017,"pages":11,"resultList":[
             {"title": "现代财产保险（中国）有限公司…（2025版）条款",
              "url": "https://prod-project-1304653008.cos.ap-beijing-fsi.myqcloud.com/oweb/*/img/…条款_0409.pdf"}]}}}

实测 1017 条条款、11 页（`pageSize` 最大 100）。坑：

1. 频道键是 `productBaseInfo`，不是路由上的 `productInfo`——
   `/public-info/productInfo` 会返回 `{"status":500,"msg":"栏目不存在: productInfo"}`。
2. 文件放在腾讯云 COS，路径里带一个字面量 `*` 段（`/oweb/*/img/…`）和未编码的中文，
   httpx 会自己转义，下载器拿到的仍是 `%PDF-`。
3. 标题后缀只有「条款」，没有费率表 / 说明书位；频道树里也没有停售列表，
   所以按在售全量记。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import json

from .group_shared import BROWSER_HEADERS, build_index, match_indexed

BASE = 'https://www.hi-ins.com.cn'
ENTRY = BASE + '/productInfo'
API = BASE + '/api-gateway/api/new-web-cms/public-info/productBaseInfo'
PAGE_SIZE = 100
MAX_PAGES = 30

HEADERS = dict(BROWSER_HEADERS, **{'referer': ENTRY})


def request_url(page_number):
    return f'{API}?pageNum={page_number}&pageSize={PAGE_SIZE}'


def parse_page(text):
    """返回 (总页数, 总条数, 行列表)。"""
    try:
        payload = json.loads(text)
    except (TypeError, ValueError) as error:
        raise ValueError(f'现代财险产品接口不是合法 JSON：{error}') from error
    if payload.get('status') != 200:
        raise ValueError(f"现代财险产品接口返回失败：{payload.get('msg')}")
    body = (payload.get('data') or {}).get('body') or {}
    try:
        pages = int(body.get('pages') or 1)
    except (TypeError, ValueError):
        pages = 1
    try:
        total = int(body.get('total') or 0)
    except (TypeError, ValueError):
        total = 0
    rows = [row for row in body.get('resultList') or [] if isinstance(row, dict)]
    return pages, total, rows


def doc_kind(title):
    if '费率表' in title:
        return 'rate_table'
    if '说明书' in title:
        return 'prospectus'
    return 'clause'


class HiInsChinaAdapter:
    key = 'hiins'

    def __init__(self, gateway):
        self.gateway = gateway

    async def _page(self, page_number):
        response = await self.gateway.fetch_page(request_url(page_number),
                                                 {'headers': HEADERS, 'render': 'never'})
        return parse_page(response['html'])

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        failures = []
        try:
            pages, total, first = await self._page(1)
        except Exception as error:
            return {
                'candidates': [], 'searchedPages': [ENTRY], 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': [{'url': API, 'productIds': all_ids,
                                  'message': f'现代财险产品目录读取失败：{error}'}],
            }

        rows = list(first)
        broken = False
        pages = min(pages, MAX_PAGES)
        if total > MAX_PAGES * PAGE_SIZE:
            failures.append({'url': API, 'productIds': all_ids,
                             'message': f'现代财险目录声明 {total} 条，已按 {MAX_PAGES} 页截断'})
            broken = True
        for page_number in range(2, pages + 1):
            try:
                _, _, more = await self._page(page_number)
            except Exception as error:
                failures.append({'url': API, 'productIds': all_ids,
                                 'message': f'现代财险产品目录第 {page_number} 页读取失败：{error}'})
                broken = True
                break
            rows.extend(more)

        index = build_index(products)
        candidates, found, seen = [], set(), set()
        for row in rows:
            title = (row.get('title') or '').strip()
            url = (row.get('url') or '').strip()
            if not title or not url.lower().split('?')[0].endswith('.pdf'):
                continue
            matched = match_indexed(title, index) if products else []
            if products and not matched:
                continue
            ids = [product['id'] for product in matched]
            kind = doc_kind(title)
            dedupe = (url, kind, tuple(ids))
            if dedupe in seen:
                continue
            seen.add(dedupe)
            found.update(ids)
            candidates.append({
                'productIds': ids,
                'type': kind,
                'title': title,
                'downloadUrl': url,
                'sourcePageUrl': ENTRY,
                'sourceText': f'{title}（现代财险）',
                'snapshotKind': 'api_response',
                'snapshotHtml': '<pre>' + json.dumps({'title': title, 'file': url},
                                                    ensure_ascii=False) + '</pre>',
            })

        if not rows:
            failures.append({'url': API, 'productIds': all_ids,
                             'message': '现代财险产品目录解析出 0 条记录'})
        # 目录是单一列表，任一页读失败都会漏产品：整批记 unsearched。
        unsearched = all_ids if broken else []
        return {
            'candidates': candidates,
            'searchedPages': [ENTRY],
            'searchedSalesStatuses': ['在售', '停售'],
            'searchedProductIds': [] if unsearched else all_ids,
            'notFoundProductIds': [] if unsearched else
                                  [product['id'] for product in products if product['id'] not in found],
            'unsearchedProductIds': unsearched,
            'pageFailures': failures,
        }
