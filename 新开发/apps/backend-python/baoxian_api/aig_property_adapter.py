"""美亚财产保险有限公司（AIG 中国）「产品基本信息」目录适配器。

``/individuals/information-disclosures/basic-info/product-basic-info`` 是 AEM 页面，
整块正文（``.doc_downloads``）由前端组件渲染，纯 HTTP 只拿到空挂载点，必须渲染并滚到底
等空闲后再取快照。

正文不是表格，是一段富文本：``<p><b>企业财产保险</b></p>`` 这样的分类标题后面跟一个
``<ol>``，每个 ``<li>`` 是一条产品，里面可能有一个或两个 ``<a>`` 指向
``/content/dam/aig/apac/china/documents/brochures/<注册号>-wording.pdf``——两个 ``<a>``
是标题被拆开写（「美亚」+「财产保险有限公司财产一切险」），要拼起来才是完整产品名。

实测整页 90 余条，一次给全，没有分页。适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

from hashlib import sha256
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

ORIGIN = 'https://www.aig.com.cn'
PAGE = ORIGIN + '/individuals/information-disclosures/basic-info/product-basic-info'
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')
HEADING_NOISE = ('序列号', '条款名称')


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).replace('\xa0', ' ').strip()


class AigPropertyAdapter:
    key = 'aig_property'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return (CatalogEntry('all', '产品基本信息（全部）', PAGE, sales_status='在售'),)

    async def read_page(self, query):
        entry = self.list_catalogs()[0]
        if query.entry.key != entry.key:
            raise ValueError('美亚财产保险仅支持产品基本信息目录')
        if query.cursor not in (None, 1):
            raise ValueError('美亚产品基本信息为单页目录，不存在续页')
        request = {'render': 'always',
                   'renderOptions': {'scroll_to_bottom': True, 'wait_for_idle_ms': 6000}}
        try:
            response = await self.gateway.fetch_page(PAGE, request)
        except Exception as error:
            return CatalogPage(CatalogSource(PAGE), requested_url=PAGE, failures=(
                CatalogFailure('request_error', str(error) or type(error).__name__,
                               entry_key=entry.key, url=PAGE),))
        source = CatalogSource(response['url'], response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        container = soup.select_one('.doc_downloads') or soup.select_one('.text')
        if container is None:
            return CatalogPage(source, requested_url=PAGE, content_type=response.get('contentType'),
                               failures=(CatalogFailure('invalid_response',
                                                        '美亚未找到产品信息正文',
                                                        entry_key=entry.key, url=PAGE),))
        rows, failures = [], []
        category = None
        for offset, node in enumerate(container.find_all(['p', 'li'])):
            if node.name == 'p':
                text = _text(node)
                if text and node.find('a') is None and not any(word in text for word in HEADING_NOISE):
                    category = text
                continue
            links = [link for link in node.select('a[href]')
                     if (link.get('href') or '').strip().lower().endswith('.pdf')]
            if not links:
                continue
            name = _text(node)
            if not name:
                failures.append(CatalogFailure('invalid_row', '产品条目缺少标题',
                                               entry_key=entry.key, url=PAGE,
                                               details={'rowIndex': offset}))
                continue
            attachments = []
            for position, link in enumerate(links):
                raw = (link.get('href') or '').strip()
                target = urljoin(source.url, raw)
                parts = urlsplit(target)
                valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
                attachments.append(Attachment('clause', str(position), 'clause',
                                              'available' if valid else 'invalid', raw,
                                              target if valid else None, _text(link) or None))
            attachments.extend(Attachment(field, 'missing', field, 'missing')
                               for field in REQUIRED_FIELDS if field != 'clause')
            key = _digest(name + '|' + '|'.join(item.url or '' for item in attachments))
            rows.append(CatalogRow(RowRef(entry.key, key, key), name, source, tuple(attachments),
                                   entry.sales_status, {'category': category},
                                   row_index=offset, receipt_key=key,
                                   sales_status=entry.sales_status))
        if not rows:
            return CatalogPage(source, requested_url=PAGE, content_type=response.get('contentType'),
                               failures=(CatalogFailure('invalid_response',
                                                        '美亚未解析到产品条目',
                                                        entry_key=entry.key, url=PAGE),))
        return CatalogPage(source, tuple(rows), observed_count=len(rows), requested_url=PAGE,
                           content_type=response.get('contentType'), failures=tuple(failures))
