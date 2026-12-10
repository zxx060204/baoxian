"""Harbour Life (海港人寿) public product disclosure channels.

The company publishes each material type as its own channel instead of one row
per product: 产品目录、条款 (channel 11145), 产品费率表 (11146), 产品现金价值
(11147) and 产品说明书 (11148).  Every channel is a single server-rendered page
whose product rows are ``li.clearfloat`` entries; the PDF target sits on the row
link as a ``file`` attribute (the ``href`` is ``javascript:void(0)``).
"""

from hashlib import sha256
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

ORIGIN = 'https://www.harbourlife.com.cn'
CHANNELS = (
    ('catalog_clause', '产品目录、条款', 11145, 'clause'),
    ('rate_table', '产品费率表', 11146, 'rate_table'),
    ('cash_value', '产品现金价值', 11147, 'cash_value_table'),
    ('prospectus', '产品说明书', 11148, 'prospectus'),
)


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


class HarbourLifeAdapter:
    key = 'harbourlife'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return tuple(CatalogEntry(key, label, f'{ORIGIN}/channel/{channel}.html',
                                  first_cursor=1, supports_keyword=False,
                                  params={'channel': channel, 'kind': kind})
                     for key, label, channel, kind in CHANNELS)

    async def read_page(self, query):
        known = {entry.key: entry for entry in self.list_catalogs()}
        entry = known.get(query.entry.key)
        if entry is None:
            raise ValueError('海港人寿仅支持四个产品披露栏目')
        cursor = query.cursor if query.cursor is not None else 1
        if cursor != 1:
            raise ValueError('海港人寿栏目为单页披露，不存在续页')
        try:
            response = await self.gateway.fetch_page(entry.url)
        except Exception as error:
            return CatalogPage(CatalogSource(entry.url), requested_url=entry.url,
                               failures=(CatalogFailure('request_error',
                                                        str(error) or type(error).__name__,
                                                        url=entry.url),))
        source = CatalogSource(response['url'], response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        kind = entry.params['kind']
        rows, failures = [], []
        for index, item in enumerate(soup.select('li.clearfloat')):
            link = item.select_one('a[file]')
            if link is None:
                continue
            name = ''
            title = item.select_one('.title')
            if title is not None:
                name = _text(title)
            if not name:
                failures.append(CatalogFailure('invalid_row', '栏目行缺少产品名称', details={'rowIndex': index}))
                continue
            target = (link.get('file') or '').strip()
            parts = urlsplit(target)
            valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
            columns = [_text(cell) for cell in item.select('p')]
            attachments = (Attachment(kind, '0', kind, 'available' if valid else 'invalid',
                                      target, target if valid else None, entry.label),)
            sales = next((value for value in columns if value in ('在售', '停售')), None)
            # 行的布尔列只有「历史版本」这一处是是／否，停售日期是日期，不会混淆。
            flags = [value for value in columns if value in ('是', '否')]
            version = ('historical' if flags[0] == '是' else 'current') if flags else 'unknown'
            key = _digest(f'{name}|{target}')
            rows.append(CatalogRow(RowRef(entry.key, key, _digest(target)), name, source, attachments,
                                   version,
                                   {'columns': columns, 'channel': entry.params['channel']},
                                   row_index=index, raw={'columns': columns}, receipt_key=key,
                                   identity_role='material', sales_status=sales))
        if not rows:
            return CatalogPage(source, requested_url=entry.url, content_type=response.get('contentType'),
                               failures=tuple(failures) or (CatalogFailure(
                                   'invalid_response', '海港人寿栏目未解析到任何产品行'),))
        return CatalogPage(source, tuple(rows), next_cursor=None, observed_count=len(rows),
                           observed_cursor=1, requested_url=entry.url,
                           content_type=response.get('contentType'), failures=tuple(failures))
