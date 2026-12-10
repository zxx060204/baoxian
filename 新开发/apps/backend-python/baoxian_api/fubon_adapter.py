"""富邦财产保险有限公司「产品条款」目录适配器。

公开信息披露在站内落成「产品条款」页（``/products/loadProdRisk.do``）：一张两列的
服务端表格，左列产品名，右列是 PDF 文件名，地址不是 href 而是
``onclick="productsClause('<文件名>.pdf')"``——页面脚本把它拼成
``/UIReadFTPFile?fileaddress=/upload/<文件名>`` 再提交下载。适配器按同样的规则还原
绝对地址，不点脚本、不下载。

单页全量（实测 14 行），没有分页控件。目录只给条款，费率表／现价表／说明书如实记 missing。
适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

from hashlib import sha256
import re
from urllib.parse import quote, urljoin, urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

ORIGIN = 'https://www.fubon.com.cn'
PAGE = ORIGIN + '/products/loadProdRisk.do'
FILE_URL = ORIGIN + '/UIReadFTPFile?fileaddress=/upload/'
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')
CLAUSE_CALL = re.compile(r"""productsClause\(\s*'([^']+)'\s*\)""")


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


class FubonAdapter:
    key = 'fubon'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return (CatalogEntry('all', '产品条款（全部）', PAGE, sales_status='在售'),)

    async def read_page(self, query):
        entry = self.list_catalogs()[0]
        if query.entry.key != entry.key:
            raise ValueError('富邦财险仅支持产品条款目录')
        if query.cursor not in (None, 1):
            raise ValueError('富邦财险产品条款为单页目录，不存在续页')
        try:
            response = await self.gateway.fetch_page(PAGE)
        except Exception as error:
            return CatalogPage(CatalogSource(PAGE), requested_url=PAGE, failures=(
                CatalogFailure('request_error', str(error) or type(error).__name__,
                               entry_key=entry.key, url=PAGE),))
        source = CatalogSource(response['url'], response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        rows, failures = [], []
        for offset, tr in enumerate(soup.select('table tr')):
            cells = tr.find_all('td', recursive=False)
            if len(cells) < 2:
                continue
            name = _text(cells[0])
            match = CLAUSE_CALL.search(str(tr))
            if not name or not match:
                continue
            filename = match.group(1).strip()
            target = FILE_URL + quote(filename)
            parts = urlsplit(target)
            valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
            attachments = [Attachment('clause', '0', 'clause', 'available' if valid else 'invalid',
                                      filename, target if valid else None, filename)]
            attachments.extend(Attachment(field, 'missing', field, 'missing')
                               for field in REQUIRED_FIELDS if field != 'clause')
            key = _digest(name + '|' + filename)
            rows.append(CatalogRow(RowRef(entry.key, key, key), name, source, tuple(attachments),
                                   entry.sales_status, {'fileName': filename},
                                   row_index=offset, receipt_key=key,
                                   sales_status=entry.sales_status))
        if not rows:
            return CatalogPage(source, requested_url=PAGE, content_type=response.get('contentType'),
                               failures=(CatalogFailure('invalid_response',
                                                        '富邦未解析到产品条款行',
                                                        entry_key=entry.key, url=PAGE),))
        return CatalogPage(source, tuple(rows), observed_count=len(rows), requested_url=PAGE,
                           content_type=response.get('contentType'), failures=tuple(failures))
