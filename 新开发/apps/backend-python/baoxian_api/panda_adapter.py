"""Panda Life (国宝人寿) product directory.

The company does not publish one disclosure table.  产品中心 lists products as
cards under two parent channels (个人客户 ``parentId=100``, 法人客户
``parentId=95``); each card links to a product detail page which carries the
条款 PDF(s) — a product plus its riders, several files per page.  费率／现金价值／
说明书 have no channel on this site, so those categories stay missing rather
than being reported as empty.
"""

from hashlib import sha256
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

ORIGIN = 'https://www.panda-assets.com'
CHANNELS = (('personal', '个人客户', 100), ('corporate', '法人客户', 95))
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


class PandaLifeAdapter:
    key = 'panda'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return tuple(CatalogEntry(key, label, f'{ORIGIN}/Product/List?parentId={parent}',
                                  first_cursor=1, params={'parent': parent})
                     for key, label, parent in CHANNELS)

    async def read_page(self, query):
        known = {entry.key: entry for entry in self.list_catalogs()}
        entry = known.get(query.entry.key)
        if entry is None:
            raise ValueError('国宝人寿仅支持个人／法人产品目录')
        cursor = query.cursor if query.cursor is not None else 1
        if cursor != 1:
            raise ValueError('国宝人寿产品目录为单页，不存在续页')
        try:
            response = await self.gateway.fetch_page(entry.url)
        except Exception as error:
            return CatalogPage(CatalogSource(entry.url), requested_url=entry.url,
                               failures=(CatalogFailure('request_error',
                                                        str(error) or type(error).__name__,
                                                        url=entry.url),))
        source = CatalogSource(response['url'], response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        cards = [card for card in soup.select('div.product-list') if card.select_one('a[href*="/Product/Detail/"]')]
        rows, failures = [], []
        for index, card in enumerate(cards):
            link = card.select_one('a[href*="/Product/Detail/"]')
            heading = card.select_one('h3')
            name = _text(heading) if heading is not None else ''
            if not name:
                failures.append(CatalogFailure('invalid_row', '产品卡片缺少名称', details={'rowIndex': index}))
                continue
            detail_url = urljoin(source.url, link['href'])
            attachments, detail_failures = await self._detail(detail_url)
            failures.extend(detail_failures)
            key = _digest(name)
            rows.append(CatalogRow(RowRef(entry.key, key, _digest(detail_url)), name, source, attachments,
                                   'unknown', {'detailUrl': detail_url, 'parent': entry.params['parent']},
                                   row_index=index, raw={'detailUrl': detail_url}, receipt_key=key,
                                   identity_role='product'))
        if not rows:
            return CatalogPage(source, requested_url=entry.url, content_type=response.get('contentType'),
                               failures=tuple(failures) or (CatalogFailure(
                                   'invalid_response', '国宝人寿产品目录未解析到产品卡片'),))
        return CatalogPage(source, tuple(rows), next_cursor=None, observed_count=len(rows),
                           observed_cursor=1, requested_url=entry.url,
                           content_type=response.get('contentType'), failures=tuple(failures))

    async def _detail(self, url):
        try:
            response = await self.gateway.fetch_page(url)
        except Exception as error:
            return (tuple(Attachment(kind, 'missing', kind, 'missing') for kind in REQUIRED_FIELDS),
                    (CatalogFailure('detail_request_error', str(error) or type(error).__name__,
                                    url=url, details={'detailUrl': url}),))
        soup = BeautifulSoup(response['html'], 'html.parser')
        attachments, seen, urls = [], set(), set()
        for link in soup.select('a[href]'):
            href = link['href'].strip()
            if not href.lower().endswith('.pdf'):
                continue
            # 详情页同一份文件会同时出现在桌面与移动两套标记里，按绝对地址去重。
            target = urljoin(url, href)
            if target in urls:
                continue
            urls.add(target)
            label = _text(link) or href.rsplit('/', 1)[-1]
            kind = 'clause' if '条款' in href or '条款' in label else 'other_material'
            parts = urlsplit(target)
            valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
            attachments.append(Attachment(kind, str(len(attachments)), kind,
                                          'available' if valid else 'invalid',
                                          href, target if valid else None, label))
            seen.add(kind)
        attachments.extend(Attachment(kind, 'missing', kind, 'missing')
                           for kind in REQUIRED_FIELDS if kind not in seen)
        return tuple(attachments), ()
