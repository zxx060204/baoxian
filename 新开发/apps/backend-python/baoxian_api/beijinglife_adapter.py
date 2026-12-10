"""Beijing Life (北京人寿) product basic-information directory.

公开信息披露 → 基本信息 → 产品基本信息 (``/publicInfo/basicInfo/productBasicInfo/``)
answers two server-rendered tables on one page: 在售产品 and 停售产品.  Each row
carries four material columns 条款／费率表／现金价值表／产品说明(说明书); a cell
either has a download link (``/zcms/contentcore/resource/download?ID=...``) or is
empty for that product, which means the category exists but this file does not —
empty, not missing.  Columns differ per table (the 停售 table ends with 停售日期
instead of 产品分级), so every table is read by its own header row.
"""

from hashlib import sha256
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

ORIGIN = 'https://www.beijinglife.com.cn'
DIRECTORY = ORIGIN + '/publicInfo/basicInfo/productBasicInfo/'
MATERIAL_HEADERS = (('clause', '条款'), ('rate_table', '费率表'),
                    ('cash_value_table', '现金价值表'), ('prospectus', '产品说明'))
REQUIRED_FIELDS = tuple(kind for kind, _ in MATERIAL_HEADERS)


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


class BeijingLifeAdapter:
    key = 'beijinglife'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return (CatalogEntry('all', '全部产品（含在售与停售）', DIRECTORY, first_cursor=1),)

    async def read_page(self, query):
        if query.entry != self.list_catalogs()[0]:
            raise ValueError('北京人寿仅支持产品基本信息目录')
        cursor = query.cursor if query.cursor is not None else 1
        if cursor != 1:
            raise ValueError('北京人寿产品基本信息为单页目录，不存在续页')
        try:
            response = await self.gateway.fetch_page(DIRECTORY)
        except Exception as error:
            return CatalogPage(CatalogSource(DIRECTORY), requested_url=DIRECTORY,
                               failures=(CatalogFailure('request_error',
                                                        str(error) or type(error).__name__,
                                                        url=DIRECTORY),))
        source = CatalogSource(response['url'], response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        rows, failures = [], []
        for table in self._tables(soup):
            rows.extend(self._rows(table, source, failures))
        if not rows:
            return CatalogPage(source, requested_url=DIRECTORY, content_type=response.get('contentType'),
                               failures=tuple(failures) or (CatalogFailure(
                                   'invalid_response', '北京人寿目录未解析到产品行'),))
        return CatalogPage(source, tuple(rows), next_cursor=None, observed_count=len(rows),
                           observed_cursor=1, requested_url=DIRECTORY,
                           content_type=response.get('contentType'), failures=tuple(failures))

    def _rows(self, table, source, failures):
        trs = table.select('tr')
        headers = [_text(cell) for cell in trs[0].select('th,td')]
        index = {label: position for position, label in enumerate(headers)}
        name_at = index.get('产品名称')
        if name_at is None:
            return []
        positions = []
        for kind, label in MATERIAL_HEADERS:
            # 表头是「产品说明/产品说明书」，按标签包含匹配，别用全等漏掉说明书。
            found = next((position for position, header in enumerate(headers) if label in header), None)
            if found is not None:
                positions.append((kind, found))
        status_at = next((position for label, position in index.items() if '状态' in label), None)
        stop_at = index.get('停售日期')
        level_at = index.get('产品分级')
        rows = []
        for offset, tr in enumerate(trs[1:]):
            cells = tr.find_all('td', recursive=False)
            if len(cells) <= name_at:
                continue
            name = _text(cells[name_at])
            if not name:
                failures.append(CatalogFailure('invalid_row', '目录行缺少产品名称',
                                               details={'rowIndex': offset}))
                continue
            attachments = []
            for kind, position in positions:
                link = cells[position].select_one('a[href]') if position < len(cells) else None
                if link is None:
                    attachments.append(Attachment(kind, str(position), kind, 'empty', None, None))
                    continue
                target = urljoin(source.url, link['href'])
                parts = urlsplit(target)
                valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
                attachments.append(Attachment(kind, str(position), kind,
                                              'available' if valid else 'invalid',
                                              link['href'], target if valid else None,
                                              link.get('title') or kind))
            attachments.extend(Attachment(kind, 'missing', kind, 'missing')
                               for kind in REQUIRED_FIELDS
                               if kind not in {item.kind for item in attachments})
            sales = _text(cells[status_at]) if status_at is not None and status_at < len(cells) else ''
            stop = _text(cells[stop_at]) if stop_at is not None and stop_at < len(cells) else ''
            level = _text(cells[level_at]) if level_at is not None and level_at < len(cells) else ''
            version = 'historical' if stop else 'current'
            key = _digest(name + '|' + sales)
            rows.append(CatalogRow(RowRef('all', key, key), name, source, tuple(attachments), version,
                                   {'salesStatus': sales, 'stopDate': stop, 'level': level,
                                    'columns': [_text(cell) for cell in cells]},
                                   row_index=offset, raw={'columns': [_text(cell) for cell in cells]},
                                   receipt_key=key, sales_status=sales or None))
        return rows

    @staticmethod
    def _tables(soup):
        tables = []
        for table in soup.select('table'):
            trs = table.select('tr')
            if not trs:
                continue
            headers = [_text(cell) for cell in trs[0].select('th,td')]
            if '产品名称' in headers and '条款' in headers:
                tables.append(table)
        return tables
