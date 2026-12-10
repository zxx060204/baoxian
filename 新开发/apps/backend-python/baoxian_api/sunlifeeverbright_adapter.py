"""Sun Life Everbright (光大永明人寿) public product directory.

公开信息披露 → 产品基本信息 hosts two catalog articles: 在售产品 is
``/sleb/info/jbxx/cpjbxx/jydbxcpmljtk/index.html`` and 停售产品 is
``/sleb/info/jbxx/cpjbxx/674731/index.html``.  Each answers a server-rendered
``ul.bxcp_list_ul`` list (30 products per page); page two onwards lives on
``{dir}/{module}-{page}.html`` and the article publishes ``totalpage``.

Every product row carries a hidden dropdown of 备案 materials.  A category the
company does not publish for that product keeps an empty ``href`` — that is an
explicit "no file", not a broken link.
"""

from hashlib import sha256
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

ORIGIN = 'https://www.sunlife-everbright.com'
ON_SALE = ORIGIN + '/sleb/info/jbxx/cpjbxx/jydbxcpmljtk/index.html'
OFF_SALE = ORIGIN + '/sleb/info/jbxx/cpjbxx/674731/index.html'
ON_SALE_PAGING = '/sleb/info/jbxx/cpjbxx/jydbxcpmljtk/bb864ad7-{page}.html'
OFF_SALE_PAGING = '/sleb/info/jbxx/cpjbxx/674731/e6ccba3b-{page}.html'
PAGE_SIZE = 30
KINDS = {
    '产品条款': 'clause',
    '费率表': 'rate_table',
    '现金价值表': 'cash_value_table',
    '产品说明书': 'prospectus',
    '产品说明': 'prospectus',
}
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')


def _digest(value):
    return sha256(value.encode()).hexdigest()


class SunlifeEverbrightAdapter:
    key = 'sunlifeeverbright'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return (
            CatalogEntry('on_sale', '在售', ON_SALE, 1, False, '在售',
                         params={'paging': ON_SALE_PAGING}),
            CatalogEntry('off_sale', '停售', OFF_SALE, 1, False, '停售',
                         params={'paging': OFF_SALE_PAGING}),
        )

    async def read_page(self, query):
        if query.entry not in self.list_catalogs():
            raise ValueError('光大永明仅支持在售／停售产品目录')
        cursor = query.cursor if query.cursor is not None else query.entry.first_cursor
        if type(cursor) is not int or cursor < 1:
            raise ValueError('光大永明目录页码必须为正整数')
        url = (query.entry.url if cursor == 1
               else ORIGIN + query.entry.params['paging'].format(page=cursor))
        try:
            response = await self.gateway.fetch_page(url)
        except Exception as error:
            return CatalogPage(CatalogSource(url), requested_url=url,
                               failures=(CatalogFailure('request_error',
                                                        str(error) or type(error).__name__, url=url),))
        source = CatalogSource(response['url'], response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        lists = soup.select('ul.bxcp_list_ul')
        if not lists:
            return CatalogPage(source, requested_url=url, content_type=response.get('contentType'),
                               failures=(CatalogFailure('invalid_response', '未找到光大永明产品目录列表'),))
        rows, failures = [], []
        for index, item in enumerate(lists):
            try:
                rows.append(self._row(item, query, source, index))
            except ValueError as error:
                failures.append(CatalogFailure('invalid_row', str(error), details={'rowIndex': index}))
        pages = self._total_pages(soup)
        return CatalogPage(source, tuple(rows),
                           next_cursor=cursor + 1 if rows and (pages is None or cursor < pages) else None,
                           reported_pages=pages, observed_count=len(rows), observed_cursor=cursor,
                           requested_url=url, content_type=response.get('contentType'),
                           failures=tuple(failures))

    @staticmethod
    def _row(item, query, source, index):
        cells = item.find_all('li', recursive=False)
        if len(cells) < 3:
            raise ValueError('目录行字段不足')
        name = cells[1].get_text(' ', strip=True)
        if not name:
            raise ValueError('目录行缺少产品名称')
        attachments, order = [], []
        for link in cells[2].select('a'):
            label = link.get_text(' ', strip=True)
            kind = KINDS.get(label)
            if kind is None:
                continue
            href = (link.get('href') or '').strip()
            if kind not in order:
                order.append(kind)
            if not href or href == '#' or href.lower().startswith('javascript:'):
                attachments.append(Attachment(kind, str(len(attachments)), kind, 'empty', href, None, label))
                continue
            target = urljoin(source.url, href)
            parts = urlsplit(target)
            valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
            attachments.append(Attachment(kind, str(len(attachments)), kind,
                                          'available' if valid else 'invalid',
                                          href, target if valid else None, label))
        # 该站同一类目会同时列「产品说明书」（空）与「产品说明」（有文件）：有文件就只留有文件的，
        # 空占位不能和有文件的同一条目并列成两条。
        merged = []
        for kind in order:
            group = [item for item in attachments if item.kind == kind]
            live = [item for item in group if item.status == 'available']
            merged.append(live[0] if live else group[0])
        attachments = merged
        attachments.extend(Attachment(kind, 'missing', kind, 'missing')
                           for kind in REQUIRED_FIELDS if kind not in order)
        level = cells[-1].get_text(' ', strip=True) if len(cells) >= 5 else ''
        history = cells[-2].get_text(' ', strip=True) if len(cells) >= 4 else ''
        version = 'historical' if history == '是' else 'current'
        key = _digest(name)
        ref = RowRef(query.entry.key, key, key)
        return CatalogRow(ref, name, source, tuple(attachments), version,
                          {'level': level, 'history': history},
                          row_index=index, raw={'columns': [c.get_text(' ', strip=True) for c in cells]},
                          receipt_key=key, sales_status=query.entry.sales_status)

    @staticmethod
    def _total_pages(soup):
        for holder in soup.select('[totalpage]'):
            value = holder.get('totalpage', '').strip()
            if value.isdigit():
                return int(value)
        text = soup.get_text(' ')
        match = re.search(r'共\s*(\d+)\s*页', text)
        return int(match.group(1)) if match else None
