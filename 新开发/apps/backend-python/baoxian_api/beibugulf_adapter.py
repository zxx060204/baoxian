"""北部湾财产保险股份有限公司「产品基本信息」／「停售产品目录」适配器。

这家没有逐产品铺开的目录表，公开信息披露栏目是 CMS 频道页：

* 产品基本信息（频道 462）首页只列三行险类——车险产品、农险产品、非车非农产品；
  每一行打开是一篇正文，正文里挂三个整包附件：产品清单（xlsx）、产品条款（zip）、
  产品使用说明（zip）。也就是说官网只发「险类级打包」，不给单产品一行。
* 停售产品目录（频道 442）是一串停售公告，每条一篇公告正文（无附件）。
* 在售保险产品目录（频道 441）频道本身没有内容，列表取回来是空数组，按空目录如实记。

栏目列表不是静态 HTML，页面上的 ``ul.faqlist`` 是空的，真正的数据在
``/new/generalService/generalListShowStyle/{频道}/{页码}?searchText=`` 这个 GET 接口里，
分页信息写在返回片段的 ``var maxPageNum=parseInt('N')`` 上。适配器只调这个接口取列表、
再取详情正文，不下载附件。
"""

from hashlib import sha256
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

ORIGIN = 'http://bgic.com'
LIST = ORIGIN + '/new/generalService/generalListShowStyle/{channel}/{page}?searchText='
DETAIL = ORIGIN + '/new/generalService/generalContentDetailShow/{id}'
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')
MAX_PAGE = re.compile(r"var\s+maxPageNum\s*=\s*parseInt\('(\d*)'\)")
ITEM = re.compile(r'generalContentDetailShow/(\d+)')
CATALOGS = (('products', '产品基本信息（按险类打包）', '462', '在售'),
            ('discontinued', '停售产品目录', '442', '停售'))


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


def _kind(label):
    if '条款' in label:
        return 'clause'
    if '费率' in label:
        return 'rate_table'
    if '现金价值' in label or '现价' in label:
        return 'cash_value_table'
    if '说明' in label:
        return 'prospectus'
    return 'other_material'


class BeibuGulfAdapter:
    key = 'beibugulf'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return tuple(CatalogEntry(key, label, LIST.format(channel=channel, page=1),
                                  first_cursor=1, sales_status=status,
                                  params={'channel': channel})
                     for key, label, channel, status in CATALOGS)

    async def read_page(self, query):
        entry = query.entry
        channel = entry.params.get('channel') if entry.params else None
        if not channel:
            raise ValueError('北部湾财险目录条目缺少频道号')
        cursor = query.cursor or 1
        url = LIST.format(channel=channel, page=cursor)
        try:
            response = await self.gateway.fetch_page(url)
        except Exception as error:
            return CatalogPage(CatalogSource(url), requested_url=url, failures=(
                CatalogFailure('request_error', str(error) or type(error).__name__,
                               entry_key=entry.key, url=url),))
        source = CatalogSource(response['url'], response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        rows, failures = [], []
        for offset, item in enumerate(soup.select('ul.faqlist li')):
            link = item.select_one('a[href*="generalContentDetailShow"]')
            if not link:
                continue
            name = (link.get('title') or _text(link)).strip()
            detail = urljoin(ORIGIN + '/', link['href'].lstrip('/'))
            if entry.key == 'products':
                row, material_failures = await self._product_row(entry, source, detail, name, offset)
                failures.extend(material_failures)
            else:
                row = CatalogRow(RowRef(entry.key, _digest(detail), _digest(detail)), name, source,
                                 (), version_evidence={'detailUrl': detail},
                                 row_index=offset, receipt_key=_digest(detail),
                                 sales_status=entry.sales_status)
            if row is not None:
                rows.append(row)
        last = self._last_page(response['html'], cursor)
        return CatalogPage(source, tuple(rows), next_cursor=cursor + 1 if cursor < last else None,
                           reported_pages=last, observed_count=len(rows), observed_cursor=cursor,
                           requested_url=url, content_type=response.get('contentType'),
                           failures=tuple(failures))

    async def _product_row(self, entry, source, detail, name, offset):
        """产品基本信息的一行是一个险类，正文里挂着整包清单／条款／说明书。"""
        try:
            response = await self.gateway.fetch_page(detail)
        except Exception as error:
            return None, (CatalogFailure('request_error', str(error) or type(error).__name__,
                                         entry_key=entry.key, url=detail),)
        soup = BeautifulSoup(response['html'], 'html.parser')
        box = soup.select_one('div.details div.conts') or soup.select_one('div.details')
        attachments = []
        for link in (box.select('a[href]') if box else []):
            label = _text(link) or link['href'].rsplit('/', 1)[-1]
            target = urljoin(ORIGIN + '/', link['href'].lstrip('/'))
            parts = urlsplit(target)
            valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
            attachments.append(Attachment(_kind(label), link['href'], _kind(label),
                                           'available' if valid else 'invalid',
                                           link['href'], target if valid else None, label))
        seen = {item.kind for item in attachments}
        attachments.extend(Attachment(field, 'missing', field, 'missing')
                           for field in REQUIRED_FIELDS if field not in seen)
        key = _digest('|'.join([detail] + [item.raw or '' for item in attachments]))
        row = CatalogRow(RowRef(entry.key, key, key), name, source, tuple(attachments),
                         version_evidence={'detailUrl': detail}, row_index=offset,
                         receipt_key=key, sales_status=entry.sales_status)
        return row, ()

    @staticmethod
    def _last_page(html, cursor):
        match = MAX_PAGE.search(html)
        if not match or not match.group(1):
            return cursor
        return max(cursor, int(match.group(1)))
