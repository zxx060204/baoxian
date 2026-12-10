"""华农财产保险股份有限公司「产品基本信息」目录适配器。

``https://www.chinahuanong.com.cn/category/124.html`` 是服务端渲染的十二行一页的表格，
分页写成 ``/category/124.html?1&p=12``、``?1&p=24``……``p`` 是行偏移（不是页码），
所以游标取页码，第 N 页的偏移是 ``(N-1)*12``。

列：序号／产品名称／状态（在售·停售）／产品类别／主附险类型／审批备案编号／报备时间／产品信息。
「产品信息」列里是「条款」链接，直接指向 ``/static/kindeditor/attached/file/...pdf``；
费率表、现价表、说明书这一页不给，如实记 missing。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

from hashlib import sha256
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

ORIGIN = 'https://www.chinahuanong.com.cn'
FIRST = ORIGIN + '/category/124.html'
PAGED = FIRST + '?1&p={offset}'
PAGE_SIZE = 12
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')
PAGE_LINK = re.compile(r'[?&]p=(\d+)')


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


class ChinahuanongAdapter:
    key = 'chinahuanong'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return (CatalogEntry('all', '产品基本信息（全部）', FIRST, first_cursor=1),)

    async def read_page(self, query):
        entry = self.list_catalogs()[0]
        if query.entry.key != entry.key:
            raise ValueError('华农财产保险仅支持产品基本信息目录')
        cursor = query.cursor if query.cursor is not None else 1
        if not isinstance(cursor, int) or cursor < 1:
            raise ValueError('华农目录游标为页码，从 1 开始')
        url = FIRST if cursor == 1 else PAGED.format(offset=(cursor - 1) * PAGE_SIZE)
        try:
            response = await self.gateway.fetch_page(url)
        except Exception as error:
            return CatalogPage(CatalogSource(url), requested_url=url, failures=(
                CatalogFailure('request_error', str(error) or type(error).__name__,
                               entry_key=entry.key, cursor=cursor, url=url),))
        source = CatalogSource(response['url'], response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        # 表头是 <thead> 里一串裸 <td>（不在 tr 里），按整表文字认表。
        table = next((item for item in soup.select('table')
                      if '产品名称' in _text(item) and '产品信息' in _text(item)), None)
        if table is None:
            return CatalogPage(source, requested_url=url, content_type=response.get('contentType'),
                               failures=(CatalogFailure('invalid_response',
                                                        '华农未找到产品基本信息表',
                                                        entry_key=entry.key, cursor=cursor,
                                                        url=url),))
        rows, failures = [], []
        for offset, tr in enumerate(table.select('tbody tr') or table.select('tr')[1:]):
            cells = tr.find_all('td', recursive=False)
            if len(cells) < 3:
                continue
            name = _text(cells[1])
            if not name:
                failures.append(CatalogFailure('invalid_row', '目录行缺少产品名称',
                                               entry_key=entry.key, cursor=cursor,
                                               details={'rowIndex': offset}))
                continue
            status = _text(cells[2]) or None
            attachments = []
            for position, link in enumerate(tr.select('a[href]')):
                raw = (link.get('href') or '').strip()
                if not raw or raw == '#':
                    continue
                target = urljoin(source.url, raw)
                parts = urlsplit(target)
                valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
                label = _text(link)
                attachments.append(Attachment('clause', str(position), 'clause',
                                              'available' if valid else 'invalid', raw,
                                              target if valid else None, label or None))
            seen = {item.kind for item in attachments}
            attachments.extend(Attachment(field, 'missing', field, 'missing')
                               for field in REQUIRED_FIELDS if field not in seen)
            key = _digest('|'.join([name, status or '', _text(cells[5]) if len(cells) > 5 else '']
                                  + [item.url or '' for item in attachments]))
            rows.append(CatalogRow(RowRef(entry.key, key, key), name, source, tuple(attachments),
                                   status or 'unknown',
                                   {'category': _text(cells[3]) if len(cells) > 3 else None,
                                    'registerNo': _text(cells[5]) if len(cells) > 5 else None},
                                   row_index=offset, receipt_key=key, sales_status=status))
        last = self._has_next(response['html'], cursor)
        return CatalogPage(source, tuple(rows), next_cursor=cursor + 1 if last else None,
                           observed_count=len(rows),
                           observed_cursor=cursor, requested_url=url,
                           content_type=response.get('contentType'), failures=tuple(failures))

    @staticmethod
    def _has_next(html, cursor):
        """分页控件只给 1..10 的窗口和一条「下一页」，用下一页是否存在判断末页。"""
        soup = BeautifulSoup(html, 'html.parser')
        for link in soup.select('a[href]'):
            if _text(link) == '下一页' and PAGE_LINK.search(link.get('href') or ''):
                return True
        return False
