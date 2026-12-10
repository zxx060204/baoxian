"""东京海上日动火灾保险（中国）有限公司「产品基本信息」适配器。

公开信息披露 → 基本信息 → 产品基本信息（``/cn/184.htm``）这一页正文只有一句话加一个
「点击查看」链接，链接指向集团文件库里的一个 Word 文档，文件名带日期：

    /UploadImage/edit/files/经营的保险产品目录及条款（20261207）.doc

也就是说这家公司不按产品拆页，而是把「产品目录 + 条款」整本发在一个文档里，且按月更新
（文件名里的日期会变）。适配器按 ``/UploadImage/edit/files/`` 前缀识别这份文档，把文件名里的
日期作为版本证据，其余四类材料如实记 missing——目录文档里有没有费率表，官网没有单独披露，
不臆造。只做资料发现：不下载、不算哈希、不判重、不写库。
"""

from hashlib import sha256
import re
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

PAGE = 'https://www.tokiomarine.com.cn/cn/184.htm'
ORIGIN = 'https://www.tokiomarine.com.cn'
FILE_MARK = '/UploadImage/edit/files/'
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')
DATE = re.compile(r'(\d{8})')


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


class TokiomarineAdapter:
    key = 'tokiomarine'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return (CatalogEntry('all', '经营的保险产品目录及条款', PAGE, sales_status='在售'),)

    async def read_page(self, query):
        entry = self.list_catalogs()[0]
        if query.entry.key != entry.key:
            raise ValueError('东京海上日动仅支持产品基本信息目录')
        if query.cursor not in (None, 1):
            raise ValueError('东京海上日动目录为单页，不存在续页')
        try:
            response = await self.gateway.fetch_page(PAGE)
        except Exception as error:
            return CatalogPage(CatalogSource(PAGE), requested_url=PAGE, failures=(
                CatalogFailure('request_error', str(error) or type(error).__name__,
                               entry_key=entry.key, url=PAGE),))
        source = CatalogSource(response['url'], response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        rows = []
        for offset, link in enumerate(soup.select('a[href]')):
            raw = (link.get('href') or '').strip()
            if FILE_MARK not in raw:
                continue
            target = urljoin(ORIGIN, raw)
            file_name = unquote(raw.rsplit('/', 1)[-1])
            label = _text(link)
            # 页面上的链接文字只有「点击查看」，真正有意义的是文件名（含版本日期）。
            name = file_name if not label or label in ('点击查看', '查看', '下载') else label
            parts = urlsplit(target)
            valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
            evidence = {'fileName': file_name}
            stamp = DATE.search(file_name)
            if stamp:
                evidence['publishedAt'] = stamp.group(1)
            attachments = [Attachment('clause', '0', 'clause', 'available' if valid else 'invalid',
                                      raw, target if valid else None, name)]
            attachments.extend(Attachment(field, 'missing', field, 'missing')
                               for field in REQUIRED_FIELDS if field != 'clause')
            key = _digest(name + '|' + raw)
            rows.append(CatalogRow(RowRef(entry.key, key, key), name, source, tuple(attachments),
                                   entry.sales_status, evidence, row_index=offset,
                                   receipt_key=key, sales_status=entry.sales_status))
        if not rows:
            return CatalogPage(source, requested_url=PAGE,
                               content_type=response.get('contentType'),
                               failures=(CatalogFailure('invalid_response',
                                                        '东京海上日动未找到产品目录文档',
                                                        entry_key=entry.key, url=PAGE),))
        return CatalogPage(source, tuple(rows), observed_count=len(rows), requested_url=PAGE,
                           content_type=response.get('contentType'))
