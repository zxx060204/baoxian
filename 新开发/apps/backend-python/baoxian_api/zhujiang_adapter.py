"""珠江人寿保险股份有限公司产品基本信息目录适配器。

「公开信息披露 → 基本信息 → 产品基本信息」的表格由前端
``/publics/js/page`` 脚本渲染，真正的数据来自服务端接口：

    https://eservice.prlife.com.cn/ebiz/website/aboutAndMessage.action
        ?action=initMsg&currentPage=/N/&pageSize=/M/&type=22&isOnSale=/0|1/

``type=22`` 是产品基本信息；``isOnSale=1`` 在售、``isOnSale=0`` 停售。
响应被包在 ``null(...)`` 里（JSONP 风味），里面 ``total`` 是**总页数**而非总条数，
所以翻页到底靠 ``currentPage`` 与 ``total`` 比较。每条记录形如：

    {"newsName": "珠江乘客意外伤害保险",
     "fileNames": "珠江乘客意外伤害保险费率表,保险条款",
     "filePaths": "https://static.prlife.com.cn/...pdf,/pdf/index/message/base/049.pdf",
     "productType": ""}

``fileNames`` 与 ``filePaths`` 用逗号一一对应，标签是「产品全名＋材料名」或者干脆只有
「保险条款」。所以类别按标签里的关键词判：条款／费率（含保险金额表）／现金价值／说明书。
相对路径挂 ``/pdf/index/...`` 的附件要补官网域名，绝对路径已经在 static 子站上。
"""

import json
import re
from urllib.parse import urljoin

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)
from hashlib import sha256

SITE = 'https://www.prlife.com.cn'
API = ('https://eservice.prlife.com.cn/ebiz/website/aboutAndMessage.action'
       '?action=initMsg&pageSize=100&type=22')
PAGE_SIZE = 100
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')
# 判定顺序有讲究：「现金价值表」要先于「费率」，「保险金额表」归到费率类。
KIND_RULES = (('cash_value_table', ('现金价值', '现价')),
              ('prospectus', ('说明书', '产品说明')),
              ('clause', ('条款',)),
              ('rate_table', ('费率', '保险金额', '保费表')))


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _kind_of(label):
    for kind, keywords in KIND_RULES:
        if any(word in label for word in keywords):
            return kind
    return 'other_material'


def _payload(text):
    """接口把 JSON 包成 null(...)，个别情况下直接给裸 JSON。"""
    body = text.strip()
    if body.startswith('null(') or body.startswith('('):
        body = body[body.index('(') + 1:]
        if body.endswith(')'):
            body = body[:-1]
    payload = json.loads(body)
    if not isinstance(payload, dict):
        raise ValueError('接口未返回对象')
    return payload


class ZhujiangAdapter:
    key = 'zhujiang'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return (CatalogEntry('on_sale', '在售产品', f'{API}&isOnSale=1&currentPage=1',
                             first_cursor=1, sales_status='在售', params={'isOnSale': 1}),
                CatalogEntry('stopped', '停售产品', f'{API}&isOnSale=0&currentPage=1',
                             first_cursor=1, sales_status='停售', params={'isOnSale': 0}))

    async def read_page(self, query):
        entry = next((item for item in self.list_catalogs() if item.key == query.entry.key), None)
        if entry is None:
            raise ValueError('珠江人寿仅支持在售与停售两本产品基本信息目录')
        cursor = query.cursor if query.cursor is not None else 1
        if not isinstance(cursor, int) or cursor < 1:
            raise ValueError('珠江人寿目录游标为页码，从 1 开始')
        url = f'{API}&isOnSale={entry.params["isOnSale"]}&currentPage={cursor}'
        try:
            response = await self.gateway.fetch_page(url)
        except Exception as error:
            return CatalogPage(CatalogSource(url, None, 'api_response'), requested_url=url,
                               failures=(CatalogFailure('request_error',
                                                        str(error) or type(error).__name__,
                                                        entry_key=entry.key, cursor=cursor,
                                                        url=url),))
        try:
            payload = _payload(response['html'])
            items = payload.get('data') or []
        except Exception as error:
            return CatalogPage(CatalogSource(response['url'], response['html'], 'api_response'),
                               requested_url=url, content_type=response.get('contentType'),
                               failures=(CatalogFailure('invalid_response',
                                                        f'目录接口返回无法解析：{error}',
                                                        entry_key=entry.key, cursor=cursor,
                                                        url=url),))
        source = CatalogSource(response['url'], response['html'], 'api_response')
        rows = [row for offset, item in enumerate(items)
                if (row := self._row(item, source, entry, offset))]
        pages = int(payload.get('total') or 0)
        next_cursor = cursor + 1 if pages and cursor < pages else None
        return CatalogPage(source, tuple(rows), next_cursor=next_cursor, observed_count=len(rows),
                           observed_cursor=cursor, requested_url=url,
                           content_type=response.get('contentType'))

    def _row(self, item, source, entry, offset):
        name = re.sub(r'\s+', ' ', str(item.get('newsName') or '')).strip()
        if not name:
            return None
        labels = [part.strip() for part in str(item.get('fileNames') or '').split(',') if part.strip()]
        paths = [part.strip() for part in str(item.get('filePaths') or '').split(',') if part.strip()]
        # 两个数组本该等长；错位就按空处理，绝不拿别的产品的文件顶上去。
        aligned = len(labels) == len(paths)
        attachments = []
        for position, label in enumerate(labels):
            kind = _kind_of(label)
            raw = paths[position] if aligned else ''
            if not raw:
                attachments.append(Attachment(kind, str(position), kind, 'empty', raw,
                                              None, label))
                continue
            target = urljoin(SITE + '/', raw)
            attachments.append(Attachment(kind, str(position), kind, 'available', raw, target, label))
        seen = {item.kind for item in attachments}
        attachments.extend(Attachment(field, 'missing', field, 'missing')
                           for field in REQUIRED_FIELDS if field not in seen)
        product_type = re.sub(r'\s+', ' ', str(item.get('productType') or '')).strip()
        # 同名产品在目录里会重复出现（翻页时重复下发、同一产品的不同报备批次），
        # 行身份按「产品名＋该行挂出的材料集合」算：内容一致的自然合并，材料不同的保持两行。
        key = _digest('|'.join((name, product_type,
                                ' '.join(sorted(item.url or item.raw or '' for item in attachments)))))
        return CatalogRow(RowRef(entry.key, key, key), name, source, tuple(attachments),
                          'current' if entry.params['isOnSale'] == 1 else 'historical',
                          {'productType': product_type, 'isOnSale': entry.params['isOnSale'],
                           'columns': [name, product_type]},
                          row_index=offset, receipt_key=key, sales_status=entry.sales_status)
