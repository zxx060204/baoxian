"""锦泰财产保险股份有限公司「产品目录、条款及费率」适配器。

栏目页 ``/posts/productClause.html`` 本身只有筛选项，数据来自一次 POST：

    POST https://www.ejintai.com/posts/productClauseInfos.do
    prdName=&pageNo=1&category=prop&prdClassificationId=4

``category`` 是栏目一级分类（car 车险／acc 短期人身险／agro 农险／credit 信用保证保险／
prop 财产险），``prdClassificationId`` 是二级分类编号（020 商业车险、010 交强险、6 意外险、
5 健康险、2 农业保险、8 保证保险、12 信用保险、3 责任险、4 企财险、7 工程险、9 货运险、
10 家财险、11 船舶险、13 其他）。一页 10 条，``data.pageNum`` 是总页数。

每条记录三个文件 id：``clauseFileId`` 条款、``rateFileId`` 费率表、``descFileId`` 产品说明。
页面原本靠 ``showPDF.do`` 换出下载地址，实测换出来的地址是稳定可拼的：

    https://www.ejintai.com/uploadFile/downloadClauseFile.do?prdFileIdStr=<id>

所以适配器直接拼地址，不再为每份文件多打一次请求。``cancelDate`` 有值的行是已注销产品，
官网把条款链接撤成「/」，这里按 empty 记（位置在、官网不给下载），不当作缺失。
短期人身险按条款属性区分个人/团体，团体那一档官网不给费率，无 id 时如实记 missing。
只做资料发现：不下载、不算哈希、不写库。
"""

from hashlib import sha256
import json
import re

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

API = 'https://www.ejintai.com/posts/productClauseInfos.do'
FILE = 'https://www.ejintai.com/uploadFile/downloadClauseFile.do?prdFileIdStr='
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')
FIELD_IDS = (('clauseFileId', 'clause'), ('rateFileId', 'rate_table'),
             ('descFileId', 'prospectus'))
CATALOGS = (
    ('car_020', '商业车险', 'car', '020'),
    ('car_010', '交强险', 'car', '010'),
    ('acc_6', '意外险', 'acc', '6'),
    ('acc_5', '健康险', 'acc', '5'),
    ('agro_2', '农业保险', 'agro', '2'),
    ('credit_8', '保证保险', 'credit', '8'),
    ('credit_12', '信用保险', 'credit', '12'),
    ('prop_3', '责任保险', 'prop', '3'),
    ('prop_4', '企业财产保险', 'prop', '4'),
    ('prop_7', '工程保险', 'prop', '7'),
    ('prop_9', '货物运输保险', 'prop', '9'),
    ('prop_10', '家庭财产保险', 'prop', '10'),
    ('prop_11', '船舶保险', 'prop', '11'),
    ('prop_13', '其他保险', 'prop', '13'),
)


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip()


class EjintaiAdapter:
    key = 'ejintai'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return tuple(CatalogEntry(key, label, API, first_cursor=1,
                                  params={'category': category, 'prdClassificationId': code})
                     for key, label, category, code in CATALOGS)

    async def read_page(self, query):
        entry = next((item for item in self.list_catalogs() if item.key == query.entry.key), None)
        if entry is None:
            raise ValueError('锦泰财险仅支持产品目录条款费率的下设分类')
        cursor = query.cursor if query.cursor is not None else 1
        if not isinstance(cursor, int) or cursor < 1:
            raise ValueError('锦泰财险目录游标为页码，从 1 开始')
        body = ('prdName=&pageNo=%d&category=%s&prdClassificationId=%s'
                % (cursor, entry.params['category'], entry.params['prdClassificationId']))
        request = {'method': 'POST', 'body': body,
                   'headers': {'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
                               'X-Requested-With': 'XMLHttpRequest',
                               'Referer': 'https://www.ejintai.com/posts/productClause.html'}}
        try:
            response = await self.gateway.fetch_page(API, request)
        except Exception as error:
            return CatalogPage(CatalogSource(API, None, 'api_response'), requested_url=API,
                               failures=(CatalogFailure('request_error',
                                                        str(error) or type(error).__name__,
                                                        entry_key=entry.key, cursor=cursor,
                                                        url=API),))
        source = CatalogSource(API, response['html'], 'api_response')
        try:
            payload = json.loads(response['html'])
        except json.JSONDecodeError:
            return CatalogPage(source, requested_url=API, observed_cursor=cursor,
                               failures=(CatalogFailure('invalid_response',
                                                        '锦泰目录接口未返回 JSON',
                                                        entry_key=entry.key, cursor=cursor,
                                                        url=API),))
        records = payload.get('data') or []
        total_pages = payload.get('pageNum') or 0
        rows, seen_keys = [], set()
        for offset, record in enumerate(records):
            name = _text(record.get('clauseName'))
            if not name:
                continue
            cancelled = bool(_text(record.get('cancelDate')))
            materials, seen = [], set()
            for field_id, kind in FIELD_IDS:
                value = _text(record.get(field_id))
                if not value:
                    continue
                if cancelled:
                    materials.append(Attachment(kind, value, kind, 'empty', value, None, kind))
                else:
                    materials.append(Attachment(kind, value, kind, 'available', value,
                                                FILE + value, kind))
                seen.add(kind)
            materials.extend(Attachment(field, 'missing', field, 'missing')
                             for field in REQUIRED_FIELDS if field not in seen)
            evidence = {}
            if _text(record.get('clauseType')):
                evidence['category'] = _text(record.get('clauseType'))
            if _text(record.get('cancelDate')):
                evidence['cancelDate'] = _text(record.get('cancelDate'))
            status = '停售' if cancelled else '在售'
            key = _digest('|'.join([name, entry.key, _text(record.get('cancelDate'))]
                                  + [item.raw or '' for item in materials]))
            if key in seen_keys:
                # 官网同一页里偶尔把同一条记录放两次，去重后再交给目录遍历。
                continue
            seen_keys.add(key)
            rows.append(CatalogRow(RowRef(entry.key, key, key), name, source, tuple(materials),
                                   status, evidence, row_index=offset, receipt_key=key,
                                   sales_status=status))
        next_cursor = cursor + 1 if total_pages and cursor < total_pages else None
        return CatalogPage(source, tuple(rows), next_cursor=next_cursor,
                           reported_pages=total_pages or None, observed_count=len(rows),
                           observed_cursor=cursor, requested_url=API,
                           content_type=response.get('contentType'))
