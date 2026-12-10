"""Great Wall Life (长城人寿) public product directory.

The 公开信息披露 → 产品基本信息 page hosts two iframes: 在售保险产品 is
``/site/doc.action?action=queryProDocList`` and 停售保险产品 is
``...action=queryProHaltDocList``.  Both answer a plain server-rendered table
(15 products per page, ``&page=N``), each product row carrying one dropdown of
备案 material links.  The site reports no total count and its pager only shows
a sliding window, so the end of the catalog is reached when a page comes back
without product rows.
"""

from hashlib import sha256
from urllib.parse import urlencode, urljoin, urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

ORIGIN = 'https://www.greatlife.cn'
ON_SALE = ORIGIN + '/site/doc.action?action=queryProDocList'
OFF_SALE = ORIGIN + '/site/doc.action?action=queryProHaltDocList'
PAGE_SIZE = 15
KINDS = {
    '产品条款': 'clause',
    '产品费率表': 'rate_table',
    '现金价值全表': 'cash_value_table',
    '产品说明书': 'prospectus',
    '产品说明': 'prospectus',
}
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _page_url(entry, cursor, keyword):
    params = {'keyword': keyword or '', 'page': cursor}
    return entry.url + '&' + urlencode(params)


class GreatlifeAdapter:
    key = 'greatlife'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return (
            CatalogEntry('on_sale', '在售', ON_SALE, 1, True, '在售'),
            CatalogEntry('off_sale', '停售', OFF_SALE, 1, True, '停售'),
        )

    async def read_page(self, query):
        if query.entry not in self.list_catalogs():
            raise ValueError('长城人寿仅支持在售／停售产品目录')
        cursor = query.cursor if query.cursor is not None else query.entry.first_cursor
        if type(cursor) is not int or cursor < 1:
            raise ValueError('长城人寿目录页码必须为正整数')
        url = _page_url(query.entry, cursor, query.keyword)
        try:
            response = await self.gateway.fetch_page(url)
        except Exception as error:
            return CatalogPage(CatalogSource(url), requested_url=url,
                               failures=(CatalogFailure('request_error',
                                                        str(error) or type(error).__name__, url=url),))
        source = CatalogSource(response['url'], response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        table = self._product_table(soup)
        if table is None:
            return CatalogPage(source, requested_url=url, content_type=response.get('contentType'),
                               failures=(CatalogFailure('invalid_response', '未找到长城人寿产品目录表'),))
        rows, failures = [], []
        for index, tr in enumerate(table.select('tr')):
            cells = tr.find_all('td', recursive=False)
            if len(cells) < 3:
                continue
            name = cells[1].get_text(' ', strip=True)
            if not name:
                failures.append(CatalogFailure('invalid_row', '目录行缺少产品名称', details={'rowIndex': index}))
                continue
            year = cells[3].get_text(' ', strip=True) if len(cells) > 3 else ''
            raw = [cell.get_text(' ', strip=True) for cell in cells]
            attachments = []
            for position, link in enumerate(cells[2].select('a[href]')):
                label = link.get_text(' ', strip=True)
                href = link['href'].strip()
                kind = KINDS.get(label, 'other_material')
                # 团体医疗等产品没有现价表，官网仍列该类目但挂的是 javascript:void(0)。
                if not href or href == '#' or href.lower().startswith('javascript:'):
                    attachments.append(Attachment(kind, str(position), kind, 'empty', href, None, label))
                    continue
                target = urljoin(source.url, href)
                parts = urlsplit(target)
                valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
                attachments.append(Attachment(kind, str(position), kind, 'available' if valid else 'invalid',
                                              href, target if valid else None, label))
            present = {item.kind for item in attachments}
            # A category the site does not publish stays missing, never empty.
            attachments.extend(Attachment(kind, 'missing', kind, 'missing')
                               for kind in REQUIRED_FIELDS if kind not in present)
            key = _digest(name + '|' + year)
            ref = RowRef(query.entry.key, key, key)
            rows.append(CatalogRow(ref, name, source, tuple(attachments), 'unknown',
                                   {'reportYear': year, 'level': raw[4] if len(raw) > 4 else None,
                                    'columns': raw},
                                   row_index=index, raw={'columns': raw}, receipt_key=key,
                                   sales_status=query.entry.sales_status))
        if not rows and failures:
            return CatalogPage(source, requested_url=url, content_type=response.get('contentType'),
                               failures=tuple(failures))
        return CatalogPage(source, tuple(rows), next_cursor=cursor + 1 if rows else None,
                           observed_count=len(rows), observed_cursor=cursor,
                           keyword_mode='server' if query.keyword else 'none',
                           requested_url=url, content_type=response.get('contentType'),
                           failures=tuple(failures))

    @staticmethod
    def _product_table(soup):
        for table in soup.select('table'):
            headers = [th.get_text(' ', strip=True) for th in table.select('tr th')]
            if any('产品名称' in header for header in headers):
                return table
        return None
