"""Tongfang Global Life (同方全球人寿) product catalog.

The company publishes no disclosure table: products are grouped into five
marketing categories under 产品博览 (健康保障／财富管理／人身保障／养老规划／子女成长),
each category page listing products that link to a ``/product/{category}/{id}.shtml``
detail page.  Neither the category nor the detail page carries 条款／费率／现金价值／
说明书 files — those simply are not published on this site, so every material
category is reported as missing instead of being pointed at the trade
association or another product's file.
"""

from hashlib import sha256
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

ORIGIN = 'https://www.aegonthtf.com'
CATEGORIES = (
    ('health', '健康保障', '/product/jkbz/'),
    ('wealth', '财富管理', '/product/cfgl/'),
    ('personal', '人身保障', '/product/rsbz/'),
    ('pension', '养老规划', '/product/ylgh/'),
    ('child', '子女成长', '/product/zncz/'),
)
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')
DETAIL_PATTERN = re.compile(r'/product/[a-z]+/+\d+\.shtml')


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


def _normalize(url):
    """站内链接有的写成 /product/jkbz//4049.shtml（双斜杠），按同一路径归一并去重。"""
    parts = urlsplit(url)
    return f'{parts.scheme}://{parts.netloc}{re.sub(r"/{2,}", "/", parts.path)}'


class TongfangAdapter:
    key = 'tongfang'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return tuple(CatalogEntry(key, label, ORIGIN + path, first_cursor=1, params={'path': path})
                     for key, label, path in CATEGORIES)

    async def read_page(self, query):
        known = {entry.key: entry for entry in self.list_catalogs()}
        entry = known.get(query.entry.key)
        if entry is None:
            raise ValueError('同方全球仅支持五个产品分类')
        cursor = query.cursor if query.cursor is not None else 1
        if cursor != 1:
            raise ValueError('同方全球分类页为单页，不存在续页')
        try:
            response = await self.gateway.fetch_page(entry.url)
        except Exception as error:
            return CatalogPage(CatalogSource(entry.url), requested_url=entry.url,
                               failures=(CatalogFailure('request_error',
                                                        str(error) or type(error).__name__,
                                                        url=entry.url),))
        source = CatalogSource(response['url'], response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        rows, failures, seen = [], [], set()
        for index, link in enumerate(self._product_links(soup)):
            name, target = link
            if not name or target in seen:
                continue
            seen.add(target)
            parts = urlsplit(target)
            valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
            if not valid:
                failures.append(CatalogFailure('invalid_row', '产品链接无效', details={'rowIndex': index}))
                continue
            attachments = tuple(Attachment(kind, 'missing', kind, 'missing') for kind in REQUIRED_FIELDS)
            key = _digest(name)
            rows.append(CatalogRow(RowRef(entry.key, key, _digest(target)), name, source, attachments,
                                   'unknown', {'detailUrl': target, 'category': entry.params['path']},
                                   row_index=index, raw={'detailUrl': target}, receipt_key=key))
        if not rows:
            return CatalogPage(source, requested_url=entry.url, content_type=response.get('contentType'),
                               failures=tuple(failures) or (CatalogFailure(
                                   'invalid_response', '同方全球分类页未解析到产品'),))
        return CatalogPage(source, tuple(rows), next_cursor=None, observed_count=len(rows),
                           observed_cursor=1, requested_url=entry.url,
                           content_type=response.get('contentType'), failures=tuple(failures))

    @staticmethod
    def _product_links(soup):
        links = []
        for node in soup.select('[onclick]'):
            match = DETAIL_PATTERN.search(node.get('onclick') or '')
            if match:
                links.append((_text(node), _normalize(ORIGIN + match.group(0))))
        for anchor in soup.select('a[href]'):
            href = anchor['href']
            if DETAIL_PATTERN.search(href):
                links.append((_text(anchor), _normalize(urljoin(ORIGIN + '/product/', href))))
        return links
