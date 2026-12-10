"""长安责任保险股份有限公司「产品基本信息」目录适配器。

``https://www.capli.com.cn/cpjbxx`` 是服务端渲染的十行一页的表格，第 N 页是
``/cpjbxx_N``（实测 2721 条 / 273 页，末页 1 条）。列：序号／产品名称／险种类别／经营区域。

产品名不是 ``<a href>``，而是 ``<span class="blue" onclick="showPdf('/pdfyd?file=<pdf>',
'<pdf>','<产品名>')">``——第一个参数是预览页（/pdfyd?file=...），第二个才是 PDF 本体，
第三个是产品名。适配器取第二个参数拼绝对地址，产品名取 span 文本。

目录只有条款这一个类目；费率表、现金价值表、产品说明书官网不在这张表里给，如实记 missing。
适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

from hashlib import sha256
import asyncio
import re
import time
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

ORIGIN = 'https://www.capli.com.cn'
FIRST = ORIGIN + '/cpjbxx'
PAGE = ORIGIN + '/cpjbxx_{page}'
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')
SHOW_PDF = re.compile(r"""showPdf\(\s*'([^']*)'\s*,\s*'([^']*)'\s*,\s*'([^']*)'""")
PAGER = re.compile(r'共\s*(\d+)\s*条记录\s*(\d+)\s*/\s*(\d+)\s*页')


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


def _page_url(cursor):
    return FIRST if cursor == 1 else PAGE.format(page=cursor)


class CapliAdapter:
    key = 'capli'

    def __init__(self, gateway):
        self.gateway = gateway
        # 官网分页的排序不稳定（同一个页码多次请求会返回不同行），这里自己记住已经见过的行，
        # 一旦整页都是老行就重取，避免把「官网换了一次顺序」当成末页到达。
        self._seen: set[str] = set()
        # 连续快速翻页时官网会把上一页的缓存错位回给下一页（实测 0.5s 间隔就会串页，
        # 1.5s 间隔则按页码稳定递增），所以在适配器里自己兜一层翻页间隔。
        self._last_fetch = 0.0

    def list_catalogs(self):
        return (CatalogEntry('all', '产品基本信息（全部）', FIRST, first_cursor=1),)

    async def read_page(self, query):
        page = await self._fetch(query)
        attempts = 0
        while (attempts < 2 and page.rows and not page.failures
               and {row.receipt_key for row in page.rows} <= self._seen):
            attempts += 1
            page = await self._fetch(query)
        self._seen.update(row.receipt_key for row in page.rows if row.receipt_key)
        return page

    async def _fetch(self, query):
        entry = self.list_catalogs()[0]
        if query.entry.key != entry.key:
            raise ValueError('长安责任仅支持产品基本信息目录')
        cursor = query.cursor if query.cursor is not None else 1
        if not isinstance(cursor, int) or cursor < 1:
            raise ValueError('长安责任目录游标为页码，从 1 开始')
        url = _page_url(cursor)
        await self._pace()
        try:
            response = await self.gateway.fetch_page(url)
        except Exception as error:
            return CatalogPage(CatalogSource(url), requested_url=url, failures=(
                CatalogFailure('request_error', str(error) or type(error).__name__,
                               entry_key=entry.key, cursor=cursor, url=url),))
        source = CatalogSource(response['url'], response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        table = next((item for item in soup.select('table')
                      if '产品名称' in _text(item.select_one('tr'))), None)
        if table is None:
            return CatalogPage(source, requested_url=url, content_type=response.get('contentType'),
                               failures=(CatalogFailure('invalid_response',
                                                        '长安责任未找到产品基本信息表',
                                                        entry_key=entry.key, cursor=cursor,
                                                        url=url),))
        rows, failures = [], []
        for offset, tr in enumerate(table.select('tbody tr') or table.select('tr')[1:]):
            cells = tr.find_all('td', recursive=False)
            if len(cells) < 2:
                continue
            match = SHOW_PDF.search(str(tr))
            name = _text(cells[1])
            if not match or not name:
                failures.append(CatalogFailure('invalid_row', '产品行缺少条款地址或产品名',
                                               entry_key=entry.key, cursor=cursor,
                                               details={'rowIndex': offset}))
                continue
            raw_pdf = match.group(2).strip()
            target = urljoin(source.url, raw_pdf) if raw_pdf else None
            parts = urlsplit(target) if target else None
            valid = bool(parts and parts.scheme in ('http', 'https') and parts.hostname)
            attachments = [Attachment('clause', '0', 'clause', 'available' if valid else 'invalid',
                                      raw_pdf, target if valid else None, name)]
            attachments.extend(Attachment(field, 'missing', field, 'missing')
                               for field in REQUIRED_FIELDS if field != 'clause')
            # 同一款附加条款会在不同险种下重复出现，序号（1..2721）才是官网自己的行号。
            serial = _text(cells[0])
            key = _digest('|'.join((serial, name, raw_pdf)))
            rows.append(CatalogRow(RowRef(entry.key, key, key), name, source, tuple(attachments),
                                   'unknown', {'category': _text(cells[2]) if len(cells) > 2 else None,
                                               'region': _text(cells[3]) if len(cells) > 3 else None},
                                   row_index=offset, receipt_key=key))
        total, page_no, last = self._pager(response['html'], cursor)
        return CatalogPage(source, tuple(rows), next_cursor=cursor + 1 if cursor < last else None,
                           reported_total=total, reported_pages=last,
                           observed_count=len(rows), observed_cursor=cursor, requested_url=url,
                           content_type=response.get('contentType'), failures=tuple(failures))

    async def _pace(self, gap=1.4):
        remain = gap - (time.monotonic() - self._last_fetch)
        if self._last_fetch and remain > 0:
            await asyncio.sleep(remain)
        self._last_fetch = time.monotonic()

    @staticmethod
    def _pager(html, cursor):
        match = PAGER.search(html)
        if not match:
            return None, cursor, cursor
        return int(match.group(1)), int(match.group(2)), int(match.group(3)) or cursor
