"""太平洋安信农业保险股份有限公司「产品信息」目录适配器。

公开信息披露 → 基本信息 → 产品信息（``/axnybx/gkxxpl/jbxx/cpxx/?subMenu=1&inSub=3``）
是一张 1MB 出头的服务端页：顶部三份目录性文件（产品分类分级清单、产品目录信息披露清单、
金融产品查询平台），下面是按品种手风琴分组的条款列表——种植业保险、养殖业保险……每组的
``ul.productMsg-ul`` 里一行一个产品，``<a href="https://www.cpic.com.cn/upload/resources/
file/YYYY/MM/DD/NNNNN.pdf?oldName=…">`` 直接指向集团文件库的条款 PDF，旁边的 div 是发布
时间。整页一次给全，没有分页控件。

适配器把每组的第一层手风琴标题当品种写进证据，产品名取链接文字（去掉空白），条款以外的
文件（xls 清单、外部查询平台）记 other_material。适配器只做资料发现：不下载、不判重、不写库。
"""

from hashlib import sha256
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

ORIGIN = 'https://www.aaic.com.cn'
PAGE = ORIGIN + '/axnybx/gkxxpl/jbxx/cpxx/?subMenu=1&inSub=3'
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


class AaicAdapter:
    key = 'aaic'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return (CatalogEntry('all', '产品信息（全部）', PAGE, sales_status='在售'),)

    async def read_page(self, query):
        entry = self.list_catalogs()[0]
        if query.entry.key != entry.key:
            raise ValueError('太平洋安信农险仅支持产品信息目录')
        if query.cursor not in (None, 1):
            raise ValueError('太平洋安信农险产品信息为单页目录，不存在续页')
        try:
            response = await self.gateway.fetch_page(PAGE)
        except Exception as error:
            return CatalogPage(CatalogSource(PAGE), requested_url=PAGE, failures=(
                CatalogFailure('request_error', str(error) or type(error).__name__,
                               entry_key=entry.key, url=PAGE),))
        source = CatalogSource(response['url'], response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        rows, failures = [], []
        for offset, item in enumerate(soup.select('li.productMsg-li')):
            link = item.select_one('a[href]')
            if link is None:
                continue
            raw = (link.get('href') or '').strip()
            name = _text(link)
            if not raw or not name or raw.lower().startswith('javascript'):
                continue
            target = urljoin(source.url, raw)
            parts = urlsplit(target)
            valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
            kind = 'clause' if parts.path.lower().endswith('.pdf') else 'other_material'
            date = _text(item.select_one('div:last-of-type')) or None
            attachments = [Attachment(kind, '0', kind, 'available' if valid else 'invalid', raw,
                                      target if valid else None, name)]
            if kind == 'clause':
                attachments.extend(Attachment(field, 'missing', field, 'missing')
                                   for field in REQUIRED_FIELDS if field != 'clause')
            key = _digest(name + '|' + raw)
            rows.append(CatalogRow(RowRef(entry.key, key, key), name, source, tuple(attachments),
                                   entry.sales_status,
                                   {'category': self._category(item), 'publishedAt': date},
                                   row_index=offset, receipt_key=key,
                                   sales_status=entry.sales_status))
        if not rows:
            return CatalogPage(source, requested_url=PAGE, content_type=response.get('contentType'),
                               failures=(CatalogFailure('invalid_response',
                                                        '安信农险未解析到产品行',
                                                        entry_key=entry.key, url=PAGE),))
        return CatalogPage(source, tuple(rows), observed_count=len(rows), requested_url=PAGE,
                           content_type=response.get('contentType'), failures=tuple(failures))

    @staticmethod
    def _category(item):
        for parent in item.parents:
            header = parent.select_one('.accordionul-header span') if hasattr(parent, 'select_one') else None
            if header is not None:
                return _text(header) or None
        return None
