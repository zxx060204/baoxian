"""平安人寿保险股份有限公司官网资料目录适配器。

「公开信息披露 - 基本信息 - 产品基本信息」的页面

    https://life.pingan.com/gongkaixinxipilu/baoxianchanpinmulujitiaokuan.jsp

正文是空表格，数据由前端 POST 一个接口拿：

    POST /ilife-home/product/getProductList     Content-Type: application/json
         {"isOrNotSale":"Y","planSalesStatus":"Y","sourceCode":"ilife-core",
          "planCode":"","planDesc":"","isOnlyNew":"Y"}
         -> {"CODE":"00","DATA":[{planCode, versionNo, clauseName, planSalesStatus, ...}]}

`isOrNotSale` / `planSalesStatus` 取 "Y" 是在售（348 条）、"N" 是停售（1008 条），一次返回
全量，不分页。文件地址不在列表里，要按记录里的「有没有」字段自己拼：

    GET /ilife-home/product/getPlanClausePdf?planCode=&versionNo=&attachmentType=

    clauseContent        = "1"  -> attachmentType=1   产品条款
    premAttachment       = "1"  -> attachmentType=2   产品费率表
    productInstruction   = "1"  -> attachmentType=7   产品说明书
    existResvAttachment  = "1"  -> attachmentType=12  产品现金价值全表

字段缺省或不为 "1" 时，对应地址会返回 71 字节的 JSON 错误页（HTTP 仍是 200），所以必须
按字段决定是否生成候选，不能对每个产品盲拼四类地址。

**attachmentType=12 不收**：现金价值全表实际是 xlsx（响应体以 PK 开头），下载器只认
%PDF- 魔数，收进来只会制造一批「不是 PDF」的失败记录。

条款 / 费率表 / 说明书三类都实测是 `%PDF-`。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import json

from .group_shared import BROWSER_HEADERS, build_index, match_indexed

PAGE = 'https://life.pingan.com/gongkaixinxipilu/baoxianchanpinmulujitiaokuan.jsp'
LIST_API = 'https://life.pingan.com/ilife-home/product/getProductList'
FILE_API = 'https://life.pingan.com/ilife-home/product/getPlanClausePdf'
# 字段名 -> (attachmentType, 资料类型, 标题后缀)
ATTACHMENTS = (
    ('clauseContent', 1, 'clause', '产品条款'),
    ('premAttachment', 2, 'rate_table', '产品费率表'),
    ('productInstruction', 7, 'prospectus', '产品说明书'),
)
STATUSES = (('Y', '在售'), ('N', '停售'))


def parse_list(text):
    """解析列表接口，返回记录列表；CODE 不是 00 时抛错。"""
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as error:
        raise ValueError(f'平安人寿产品列表不是合法 JSON：{error}') from error
    if not isinstance(data, dict):
        raise ValueError('平安人寿产品列表返回的不是对象')
    if str(data.get('CODE')) != '00':
        raise ValueError(f"平安人寿产品列表返回 {data.get('CODE')}：{data.get('MSG')}")
    rows = data.get('DATA')
    if not isinstance(rows, list):
        raise ValueError('平安人寿产品列表缺少 DATA 数组')
    return [row for row in rows if isinstance(row, dict)]


def attachments_of(row):
    """按「有没有」字段决定生成哪几类文件地址。"""
    plan_code = (row.get('planCode') or '').strip()
    version = (row.get('versionNo') or '').strip()
    if not plan_code or not version:
        return []
    documents = []
    for field, attachment_type, kind, label in ATTACHMENTS:
        if str(row.get(field)) != '1':
            continue
        documents.append({
            'kind': kind,
            'label': label,
            'url': f'{FILE_API}?planCode={plan_code}&versionNo={version}'
                   f'&attachmentType={attachment_type}',
        })
    return documents


class PinganLifeAdapter:
    key = 'pinganlife'

    def __init__(self, gateway):
        self.gateway = gateway

    async def _fetch(self, sale_flag):
        payload = {'isOrNotSale': sale_flag, 'planSalesStatus': sale_flag,
                   'sourceCode': 'ilife-core', 'planCode': '', 'planDesc': '',
                   'isOnlyNew': 'Y'}
        page = await self.gateway.fetch_page(LIST_API, {
            'method': 'POST',
            'body': json.dumps(payload).encode('utf-8'),
            'headers': {**BROWSER_HEADERS, 'content-type': 'application/json',
                        'referer': PAGE, 'x-requested-with': 'XMLHttpRequest'},
            'render': 'never',
        })
        return parse_list(page['html'])

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        index = build_index(products)
        candidates, seen, found = [], set(), set()
        failures, statuses = [], []
        broken = False

        for sale_flag, status in STATUSES:
            try:
                rows = await self._fetch(sale_flag)
            except Exception as error:
                failures.append({'url': LIST_API, 'productIds': all_ids,
                                 'message': f'平安人寿{status}产品列表读取失败：{error}'})
                broken = True
                continue
            statuses.append(status)
            for row in rows:
                name = (row.get('clauseName') or '').strip()
                if not name:
                    continue
                documents = attachments_of(row)
                if not documents:
                    continue
                matched = match_indexed(name, index)
                if not matched:
                    continue
                ids = [product['id'] for product in matched]
                found.update(ids)
                for document in documents:
                    dedupe = (document['url'], document['kind'], tuple(ids))
                    if dedupe in seen:
                        continue
                    seen.add(dedupe)
                    candidates.append({
                        'productIds': ids,
                        'type': document['kind'],
                        'title': f"{name} {document['label']}",
                        'downloadUrl': document['url'],
                        'sourcePageUrl': PAGE,
                        'sourceText': f"{name}（平安人寿，{status}，{row.get('planCode')}）",
                        'snapshotKind': 'api_response',
                        'snapshotHtml': '<pre>' + json.dumps(
                            {key: row.get(key) for key in
                             ('planCode', 'versionNo', 'clauseName', 'planSalesStatus',
                              'productLevel', 'startDate')}, ensure_ascii=False) + '</pre>',
                    })

        if broken:
            unsearched, not_found = all_ids, []
        else:
            unsearched = []
            not_found = [product['id'] for product in products if product['id'] not in found]
        return {
            'candidates': candidates,
            'searchedPages': [PAGE],
            'searchedSalesStatuses': statuses,
            'searchedProductIds': [] if broken else all_ids,
            'notFoundProductIds': not_found,
            'unsearchedProductIds': unsearched,
            'pageFailures': failures,
        }
