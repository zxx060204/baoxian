"""长江财产保险股份有限公司「产品中心」适配器。

官网产品中心不按产品拆行，只发整包：非车险条款、农险条款各是一个 zip，
产品风险等级清单是一个 pdf。三个栏目的列表结构相同——``div.news_list`` 下若干
``div.textnews_li``，左侧日期字符串（如「30 2026/11」）、右侧标题即附件链接；
农险条款那一条先落到正文页（``/nxtk/3885.jhtml``），正文里再挂 zip。

所以这本目录的三行就是三个打包文件，如实按 1 行 + 1 个附件登记，
费率表／现价表／说明书记 missing，不假装有逐产品明细。适配器只做资料发现，不下载。
"""

from hashlib import sha256
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

ORIGIN = 'https://www.cjbx.com.cn'
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')
DATE = re.compile(r'^\d{1,2}\s+\d{4}/\d{2}$')
CATALOGS = (
    ('nonvehicle', '非车险条款', ORIGIN + '/fcxtk/index.jhtml', 'clause', '在售'),
    ('agriculture', '农险条款', ORIGIN + '/nxtk/index.jhtml', 'clause', '在售'),
    ('risklevel', '产品风险等级清单', ORIGIN + '/cpfxdjqd.jhtml', 'other_material', None),
)


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


class ChangjiangAdapter:
    key = 'changjiang'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return tuple(CatalogEntry(key, label, url, sales_status=status,
                                 params={'kind': kind})
                     for key, label, url, kind, status in CATALOGS)

    async def read_page(self, query):
        entry = query.entry
        url = dict((item[0], item[2]) for item in CATALOGS).get(entry.key)
        kind = dict((item[0], item[3]) for item in CATALOGS).get(entry.key)
        if not url:
            raise ValueError('长江财险仅支持产品中心三个栏目')
        if query.cursor not in (None, 1):
            raise ValueError('长江财险产品中心各栏目均为单页')
        try:
            response = await self.gateway.fetch_page(url)
        except Exception as error:
            return CatalogPage(CatalogSource(url), requested_url=url, failures=(
                CatalogFailure('request_error', str(error) or type(error).__name__,
                               entry_key=entry.key, url=url),))
        source = CatalogSource(response['url'], response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        rows, failures = [], []
        items = soup.select('div.news_list ul > li')
        if not items:
            # 产品风险等级清单不是列表页，是一篇正文，附件直接挂在 div.gs_jj 里。
            items = soup.select('div.gs_jj a[href]')
        for offset, item in enumerate(items):
            link = item if item.name == 'a' else item.select_one('a[href]')
            if not link:
                continue
            href = link['href'].strip()
            # 列表项里 a 包住整块 div.textnews_li，标题在 h3 里，日期在 em/span 里。
            heading = item.select_one('div.news_li_zi h3') if item.name != 'a' else None
            label = _text(heading) if heading else (link.get('title') or _text(link))
            if not label or DATE.match(label):
                continue
            target = urljoin(url, href)
            if not _is_file(target):
                # 农险条款那一条先给正文页，附件在正文里。
                row, item_failures = await self._detail_row(entry, source, target, label,
                                                           kind, offset)
                failures.extend(item_failures)
            else:
                row = self._row(entry, source, label, href, target, kind, offset)
            if row is not None:
                rows.append(row)
        if not rows:
            return CatalogPage(source, requested_url=url, content_type=response.get('contentType'),
                               failures=(CatalogFailure('invalid_response',
                                                        '长江财险未解析到产品中心附件',
                                                        entry_key=entry.key, url=url),))
        return CatalogPage(source, tuple(rows), observed_count=len(rows), requested_url=url,
                           content_type=response.get('contentType'), failures=tuple(failures))

    async def _detail_row(self, entry, source, detail, label, kind, offset):
        try:
            response = await self.gateway.fetch_page(detail)
        except Exception as error:
            return None, (CatalogFailure('request_error', str(error) or type(error).__name__,
                                         entry_key=entry.key, url=detail),)
        soup = BeautifulSoup(response['html'], 'html.parser')
        row = None
        for link in soup.select('a[href]'):
            target = urljoin(detail, link['href'])
            if _is_file(target):
                row = self._row(entry, source, label, link['href'], target, kind, offset)
                break
        return row, ()

    def _row(self, entry, source, label, href, target, kind, offset):
        parts = urlsplit(target)
        valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
        attachments = [Attachment(kind, href, kind, 'available' if valid else 'invalid',
                                  href, target if valid else None, label)]
        attachments.extend(Attachment(field, 'missing', field, 'missing')
                           for field in REQUIRED_FIELDS if field != kind)
        key = _digest('|'.join([entry.key, label, href]))
        return CatalogRow(RowRef(entry.key, key, key), label, source, tuple(attachments),
                          version_evidence={'bundle': True, 'fileName': target.rsplit('/', 1)[-1]},
                          row_index=offset, receipt_key=key, sales_status=entry.sales_status)


def _is_file(url):
    tail = url.rsplit('/', 1)[-1].lower()
    return tail.endswith(('.zip', '.pdf', '.xlsx', '.xls', '.doc', '.docx', '.rar'))
