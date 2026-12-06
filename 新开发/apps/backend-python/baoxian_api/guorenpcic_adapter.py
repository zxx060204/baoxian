"""国任财产保险股份有限公司官网资料目录适配器。

「公开信息披露 - 产品信息披露」页面 `/col95/index.html` 是个 Vue 单页壳，
模板里只有 `{{item.productName}}` 一类的占位，数据走两个 POST 接口：

    POST /ajax/search_cpType                        -> {proStatus: [在售/停售], category: [...]}
    POST /ajax/search_cpFit?siteId=1&pageNumber=0&pageSize=500
         body {"keywords": ""}
         -> {"success": true, "info": {"totalCount": 4969, "items": [...]}}

`pageNumber` 从 0 起，`pageSize` 实测可到 500（4969 条 → 10 页）。单条记录里：

    productName   产品全名（带「国任财产保险股份有限公司」前缀）
    status        在售 / 停售
    clause        `/col97/11512` 这样的详情页路径——**实测 404，不能用**
    rateTable     同上，也是详情页路径，不是 PDF
    formatinfo    一段 JSON 字符串，PDF 都在这里：
                     FILE_PDF      条款
                     FILE_PDF_ONE  费率表
                     FILE_PDF_TEO  停售信息（「停止销售原因/后续服务措施」），不是产品资料

所以只用 `formatinfo` 里的两个直链，`clause`/`rateTable` 两个字段是留给前端的
站内跳转路径，且目标页已经不存在。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import json

from .group_shared import BROWSER_HEADERS, build_index, match_indexed

BASE = 'https://www.guorenpcic.com'
ENTRY = BASE + '/col95/index.html'
API = BASE + '/ajax/search_cpFit'
PAGE_SIZE = 500
MAX_PAGES = 20

HEADERS = dict(BROWSER_HEADERS, **{'referer': ENTRY, 'content-type': 'application/json'})

# formatinfo 里的字段 → 资料类型；FILE_PDF_TEO 是停售信息，不收。
FILE_KINDS = (('FILE_PDF', 'clause', '条款'), ('FILE_PDF_ONE', 'rate_table', '费率表'))


def list_url(page_number):
    return f'{API}?siteId=1&pageNumber={page_number}&pageSize={PAGE_SIZE}'


def parse_page(text):
    """解析一页响应，返回 (总条数, 记录列表)。"""
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as error:
        raise ValueError(f'国任财险产品接口不是合法 JSON：{error}') from error
    if not isinstance(data, dict) or not data.get('success'):
        raise ValueError(f"国任财险产品接口返回失败：{data.get('message') if isinstance(data, dict) else data}")
    payload = data.get('info') or {}
    try:
        total = int(payload.get('totalCount') or 0)
    except (TypeError, ValueError):
        total = 0
    return total, [row for row in payload.get('items') or [] if isinstance(row, dict)]


def format_info(row):
    """formatinfo 是嵌套的 JSON 字符串，解析失败就当作没有附件。"""
    raw = row.get('formatinfo')
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return {}
    try:
        value = json.loads(raw)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def row_documents(row):
    """返回 [{kind, label, url}]，只认 formatinfo 里挂了 PDF 的两种。"""
    info = format_info(row)
    documents = []
    for field, kind, label in FILE_KINDS:
        path = (info.get(field) or '').strip()
        if not path.lower().split('?')[0].endswith('.pdf'):
            continue
        documents.append({'kind': kind, 'label': label,
                          'url': path if path.startswith('http') else BASE + path})
    return documents


class GuorenPropertyAdapter:
    key = 'guorenpcic'

    def __init__(self, gateway):
        self.gateway = gateway

    async def _page(self, page_number):
        response = await self.gateway.fetch_page(list_url(page_number), {
            'method': 'POST',
            'body': json.dumps({'keywords': ''}).encode('utf-8'),
            'headers': HEADERS,
            'render': 'never',
        })
        return parse_page(response['html'])

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        failures, rows = [], []
        broken = False

        try:
            total, first = await self._page(0)
        except Exception as error:
            return {
                'candidates': [], 'searchedPages': [ENTRY], 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': [{'url': API, 'productIds': all_ids,
                                  'message': f'国任财险产品目录第 1 页读取失败：{error}'}],
            }

        rows.extend(first)
        pages = min((total + PAGE_SIZE - 1) // PAGE_SIZE or 1, MAX_PAGES)
        if total > MAX_PAGES * PAGE_SIZE:
            failures.append({'url': API, 'productIds': all_ids,
                             'message': f'国任财险目录声明 {total} 条，已按 {MAX_PAGES} 页截断'})
            broken = True
        for page_number in range(1, pages):
            try:
                _, more = await self._page(page_number)
            except Exception as error:
                failures.append({'url': API, 'productIds': all_ids,
                                 'message': f'国任财险产品目录第 {page_number + 1} 页读取失败：{error}'})
                broken = True
                break
            rows.extend(more)

        index = build_index(products)
        candidates, found, seen = [], set(), set()
        for row in rows:
            name = (row.get('productName') or '').strip()
            documents = row_documents(row)
            if not name or not documents:
                continue
            matched = match_indexed(name, index) if products else []
            if products and not matched:
                continue
            ids = [product['id'] for product in matched]
            status = (row.get('status') or '').strip() or '在售'
            found.update(ids)
            for document in documents:
                dedupe = (document['url'], document['kind'], tuple(ids))
                if dedupe in seen:
                    continue
                seen.add(dedupe)
                candidates.append({
                    'productIds': ids,
                    'type': document['kind'],
                    'title': f'{name}{document["label"]}',
                    'downloadUrl': document['url'],
                    'sourcePageUrl': ENTRY,
                    'sourceText': f'{name}（国任财险，{status}）',
                    'snapshotKind': 'api_response',
                    'snapshotHtml': '<pre>' + json.dumps(
                        {'productName': name, 'status': status, 'file': document['url']},
                        ensure_ascii=False) + '</pre>',
                })

        unsearched = all_ids if broken else []
        not_found = [product['id'] for product in products
                     if product['id'] not in found and product['id'] not in unsearched]
        return {
            'candidates': candidates,
            'searchedPages': [ENTRY],
            'searchedSalesStatuses': ['在售', '停售'],
            'searchedProductIds': [] if unsearched else all_ids,
            'notFoundProductIds': not_found,
            'unsearchedProductIds': unsearched,
            'pageFailures': failures,
        }
