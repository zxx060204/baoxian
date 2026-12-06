"""泰康在线财产保险股份有限公司官网资料目录适配器。

「公开信息披露 - 基本信息 - 产品基本信息」是一个 Vite + Vue 的单页应用：

    https://www.tk.cn/zxpublicinfo2023/#/jbxx/cpjbxx

页面本身只有 23KB 挂载壳，7 个页签的数据都走同一个接口（POST JSON）：

    https://www.tk.cn/tk-cms-api/publicInfo/getPublicInfo
    body: {"columnCode": "tk03_zscp", "pageNum": 1, "pageSize": 500}
    ->   {"code": "0000", "data": {"total": 1557, "list": [...]}}

columnCode 取值（页签 → 编码）：

    tk03_zscpml     在售产品目录     只有 1 份「产品明细表（在售）」汇总 PDF，不用
    tk03_zscp       在售产品         1557 条，一条一个条款 PDF
    tk03_tscpml     停售产品目录     同上，只有 1 份汇总表
    tk03_tscp       停售产品         2662 条，一条一个条款 PDF
    tk03_rsywshjkbx 人身意外健康险   36 条，是赔付率披露，不是条款
    tk03_tscpgs     停售产品公示     67 条，停售公告，不是条款
    tk03_cpsms      产品说明书       1547 个产品，每条带 attachments：
                                     「产品说明书」+「产品条款」两组，各自 1~N 份

所以只用后三个里的 `tk03_zscp` / `tk03_tscp` / `tk03_cpsms`：条款取前两个，
说明书取第三个。`pageSize` 实测可到 500（0.9s / 310KB），全量 14 次请求。

接口 GET 会 405，必须 POST + `content-type: application/json`；body 用表单编码会得到
`{"code":"9999","error":"CMS请求异常"}`。

PDF 地址在 `qingCloudUrl`（条款）/ `attachmentSharePath`（说明书），都是
`https://m.tk.cn/promotion/tk-cms-api/cosFile/downloadCosFile/<urlencoded 文件名>?cosKey=...`，
302 到 CDN 后返回真 PDF。两个来源对同一条款给出的 cosKey 不同（`/idsfiles/cms-zx/`
与 `/productFactory/clause/`），但文件名一致，所以候选按「文件名 + 资料类型」去重。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import json
import re

from .company_adapter import detect_type
from .group_shared import BROWSER_HEADERS, build_index, match_indexed

BASE = 'https://www.tk.cn'
API = BASE + '/tk-cms-api/publicInfo/getPublicInfo'
ENTRY = BASE + '/zxpublicinfo2023/#/jbxx/cpjbxx'

HEADERS = dict(BROWSER_HEADERS,
               **{'content-type': 'application/json', 'origin': BASE, 'referer': ENTRY})

PAGE_SIZE = 500
MAX_PAGES = 30

# (columnCode, 栏目名, 销售状态)；只有这两个栏目能断言产品在不在。
CLAUSE_COLUMNS = (
    ('tk03_zscp', '在售产品', '在售'),
    ('tk03_tscp', '停售产品', '停售'),
)
DESCRIPTION_COLUMN = ('tk03_cpsms', '产品说明书')


def parse_page(text):
    """解析一页响应，返回 (总条数, 原始记录列表)。"""
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as error:
        raise ValueError(f'泰康在线公开信息接口不是合法 JSON：{error}') from error
    if not isinstance(data, dict):
        raise ValueError('泰康在线公开信息接口返回的不是对象')
    if str(data.get('code')) != '0000':
        raise ValueError(f"泰康在线公开信息接口返回 {data.get('code')}：{data.get('error')}")
    payload = data.get('data') or {}
    try:
        total = int(payload.get('total') or 0)
    except (TypeError, ValueError):
        total = 0
    return total, [row for row in payload.get('list') or [] if isinstance(row, dict)]


def strip_pdf(name):
    return re.sub(r'\.pdf$', '', (name or '').strip(), flags=re.I).strip()


TITLE_SUFFIX = re.compile(r'(费率表|现金价值表|说明书)$')


def clause_kind(name):
    """在售/停售栏目是条款目录，只有名字以副表类型结尾时才改判。

    「泰康在线财产保险股份有限公司招股说明书责任保险」这种产品名里含「说明书」，
    按中间出现的字眼判会误判成产品说明书，所以只认结尾。
    """
    text = (name or '').strip()
    if TITLE_SUFFIX.search(text):
        return detect_type(text) or 'clause'
    return 'clause'


def clause_rows(rows):
    """在售/停售栏目：一条记录就是一个条款 PDF。"""
    out = []
    for row in rows:
        name = (row.get('attachmentName') or '').strip()
        url = (row.get('qingCloudUrl') or '').strip()
        if not name or not url:
            continue
        out.append({'name': strip_pdf(name), 'url': url,
                    'kind': clause_kind(strip_pdf(name))})
    return out


GROUP_KINDS = {'产品说明书': 'prospectus', '产品条款': 'clause'}


def description_rows(rows):
    """说明书栏目：每个产品带若干附件分组，分组名直接给资料类型。"""
    out = []
    for row in rows:
        marketing = (row.get('productName') or '').strip()
        for group in row.get('attachments') or []:
            if not isinstance(group, dict):
                continue
            group_type = group.get('attachmentType') or ''
            kind = GROUP_KINDS.get(group_type)
            if not kind:
                continue
            for item in group.get('list') or []:
                if not isinstance(item, dict):
                    continue
                name = strip_pdf(item.get('attachmentName'))
                url = (item.get('attachmentSharePath') or '').strip()
                if not name or not url:
                    continue
                out.append({'name': name, 'alt': marketing, 'url': url, 'kind': kind})
    return out


class TkCnAdapter:
    key = 'tkcn'

    def __init__(self, gateway):
        self.gateway = gateway

    async def _page(self, column_code, page_number):
        body = json.dumps({'columnCode': column_code, 'pageNum': page_number,
                           'pageSize': PAGE_SIZE}, ensure_ascii=False)
        response = await self.gateway.fetch_page(API, {
            'method': 'POST',
            'body': body.encode('utf-8'),
            'headers': HEADERS,
            'render': 'never',
        })
        return parse_page(response['html'])

    async def _column(self, column_code, label, failures, all_ids):
        """读完一个栏目；中途失败就把已读到的记录连同失败原因一起返回。"""
        try:
            total, rows = await self._page(column_code, 1)
        except Exception as error:
            failures.append({'url': API, 'productIds': all_ids,
                             'message': f'泰康在线{label}第 1 页读取失败：{error}'})
            return None
        pages = min((total + PAGE_SIZE - 1) // PAGE_SIZE or 1, MAX_PAGES)
        if total > MAX_PAGES * PAGE_SIZE:
            failures.append({'url': API, 'productIds': all_ids,
                             'message': f'泰康在线{label}声明 {total} 条，已按 {MAX_PAGES} 页截断'})
        for page_number in range(2, pages + 1):
            try:
                _, more = await self._page(column_code, page_number)
            except Exception as error:
                failures.append({'url': API, 'productIds': all_ids,
                                 'message': f'泰康在线{label}第 {page_number} 页读取失败：{error}'})
                return None
            rows.extend(more)
        return rows

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        index = build_index(products)
        candidates, found, seen = [], set(), set()
        searched, failures, statuses = [ENTRY], [], []
        # (name, kind) 去重：同一条款在「在售产品」和「产品说明书」里各挂一次，文件名相同。
        titles = set()

        def add(item, status, source):
            if products:
                matched = match_indexed(item['name'], index)
                if not matched and item.get('alt'):
                    matched = match_indexed(item['alt'], index)
                if not matched:
                    return
                ids = [product['id'] for product in matched]
            else:
                ids = []
            signature = (item['name'], item['kind'])
            if signature in titles:
                found.update(ids)
                return
            titles.add(signature)
            dedupe = (item['url'], tuple(ids))
            if dedupe in seen:
                return
            seen.add(dedupe)
            found.update(ids)
            candidates.append({
                'productIds': ids,
                'type': item['kind'],
                'title': item['name'],
                'downloadUrl': item['url'],
                'sourcePageUrl': ENTRY,
                'sourceText': f"{item['name']}（泰康在线，{source}，{status}）",
                'snapshotKind': 'api_response',
                'snapshotHtml': '<pre>' + json.dumps(
                    {'attachmentName': item['name'], 'url': item['url']},
                    ensure_ascii=False) + '</pre>',
            })

        clause_ok = True
        for column_code, label, status in CLAUSE_COLUMNS:
            rows = await self._column(column_code, label, failures, all_ids)
            if rows is None:
                clause_ok = False
                continue
            statuses.append(status)
            for item in clause_rows(rows):
                add(item, status, label)

        rows = await self._column(DESCRIPTION_COLUMN[0], DESCRIPTION_COLUMN[1], failures, all_ids)
        if rows is not None:
            for item in description_rows(rows):
                add(item, '在售', DESCRIPTION_COLUMN[1])

        if not clause_ok:
            return {
                'candidates': candidates,
                'searchedPages': searched,
                'searchedSalesStatuses': statuses,
                'searchedProductIds': [],
                'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': failures,
            }

        not_found = [product['id'] for product in products if product['id'] not in found]
        return {
            'candidates': candidates,
            'searchedPages': searched,
            'searchedSalesStatuses': statuses,
            'searchedProductIds': all_ids,
            'notFoundProductIds': not_found,
            'unsearchedProductIds': [],
            'pageFailures': failures,
        }
