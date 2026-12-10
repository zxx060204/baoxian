"""和泰人寿保险股份有限公司公司产品基本信息目录适配器。

「公开信息披露 → 基本信息 → 公司产品基本信息」是 Nuxt 单页，服务端返回的 HTML 里
只有表头（备案产品名称／条款编码／产品分类／条款／费率表／现价表／产品说明书），
数据要等前端发一次 POST 才出来：

    POST https://www.htlic.com/owmsProxy/api/clause/getProductClauseList
    {"ifWebView":"T","ifSelling":"T","showHead":"T","page":1,"pageSize":200}

``ifSelling=T`` 在售、``F`` 停售；响应 ``data.rowTotal`` 是总条数，``data.pageData`` 是本页。
每条记录把材料放在不同字段上，凡是对象带 ``link`` 的就是一份文件：

    licenseFile 条款 / productRate 费率表 / productPriceBook 现金价值全表 /
    instructionBook 产品说明书

链接是协议相对的 ``//internet-public-prd-sh-v5-....myqcloud.com/...``，取文件时补 https。
现价表有少数产品给的是 xlsx，仍然按 available 记，交给下载环节去转换，适配器不预判格式。
"""

import json
from hashlib import sha256
import re

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

API = 'https://www.htlic.com/owmsProxy/api/clause/getProductClauseList'
PAGE_SIZE = 100
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')
FIELD_KINDS = (('licenseFile', 'clause'), ('productRate', 'rate_table'),
               ('productPriceBook', 'cash_value_table'), ('instructionBook', 'prospectus'))


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _absolute(link):
    value = (link or '').strip()
    if value.startswith('//'):
        return 'https:' + value
    if value.startswith('/'):
        return 'https://www.htlic.com' + value
    return value


class HetaiAdapter:
    key = 'hetai'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return (CatalogEntry('on_sale', '在售产品', API, first_cursor=1, sales_status='在售',
                             params={'ifSelling': 'T'}),
                CatalogEntry('stopped', '停售产品', API, first_cursor=1, sales_status='停售',
                             params={'ifSelling': 'F'}))

    async def read_page(self, query):
        entry = next((item for item in self.list_catalogs() if item.key == query.entry.key), None)
        if entry is None:
            raise ValueError('和泰人寿仅支持在售与停售两本产品基本信息目录')
        cursor = query.cursor if query.cursor is not None else 1
        if not isinstance(cursor, int) or cursor < 1:
            raise ValueError('和泰人寿目录游标为页码，从 1 开始')
        payload = {'ifWebView': 'T', 'ifSelling': entry.params['ifSelling'], 'showHead': 'T',
                   'page': cursor, 'pageSize': PAGE_SIZE}
        request = {'method': 'POST', 'body': json.dumps(payload, ensure_ascii=False),
                   'headers': {'Content-Type': 'application/json;charset=UTF-8',
                               'Accept': 'application/json, text/plain, */*'}}
        try:
            response = await self.gateway.fetch_page(API, request)
        except Exception as error:
            return CatalogPage(CatalogSource(API, None, 'api_response'), requested_url=API,
                               failures=(CatalogFailure('request_error',
                                                        str(error) or type(error).__name__,
                                                        entry_key=entry.key, cursor=cursor,
                                                        url=API),))
        try:
            body = json.loads(response['html'])
            data = body['data']
            items = data.get('pageData') or []
            total = int(data.get('rowTotal') or 0)
        except Exception as error:
            return CatalogPage(CatalogSource(response['url'], response['html'], 'api_response'),
                               requested_url=API, content_type=response.get('contentType'),
                               failures=(CatalogFailure('invalid_response',
                                                        f'产品接口返回无法解析：{error}',
                                                        entry_key=entry.key, cursor=cursor,
                                                        url=API),))
        source = CatalogSource(response['url'], response['html'], 'api_response')
        rows = [row for offset, item in enumerate(items)
                if (row := self._row(item, source, entry, offset))]
        pages = (total + PAGE_SIZE - 1) // PAGE_SIZE if total else 0
        return CatalogPage(source, tuple(rows),
                           next_cursor=cursor + 1 if pages and cursor < pages else None,
                           observed_count=len(rows), observed_cursor=cursor, requested_url=API,
                           content_type=response.get('contentType'), reported_total=total or None)

    def _row(self, item, source, entry, offset):
        name = re.sub(r'\s+', ' ', str(item.get('productName') or '')).strip()
        if not name:
            return None
        attachments = []
        for field, kind in FIELD_KINDS:
            file_info = item.get(field)
            link = _absolute(file_info.get('link')) if isinstance(file_info, dict) else ''
            if link:
                attachments.append(Attachment(kind, field, kind, 'available', file_info.get('link'),
                                              link, kind))
            else:
                attachments.append(Attachment(kind, field, kind, 'missing'))
        record = str(item.get('identifyNo') or '')
        report = str(item.get('reportNo') or '')
        key = _digest('|'.join((name, record, report)))
        return CatalogRow(RowRef(entry.key, key, key), name, source, tuple(attachments),
                          'current' if item.get('ifSelling') else 'historical',
                          {'identifyNo': record, 'reportNo': report,
                           'riskLevel': item.get('riskLevel'),
                           'ifInternet': item.get('ifInternet'),
                           'updatedDate': item.get('updatedDate')},
                          row_index=offset, receipt_key=key, sales_status=entry.sales_status)
