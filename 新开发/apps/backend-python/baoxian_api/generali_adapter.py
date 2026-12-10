"""中意财产保险有限公司「保险产品」适配器。

公开信息披露 → 基本信息 → 保险产品，在售与停售是两本独立的服务端表格：

    在售 ``/c/www/bxcpzs.jhtml``　停售 ``/c/www/bxcpts.jhtml``

表格列固定为 icon / 条款名称 / 下载 / 产品说明 / 产品等级 / 状态，行上带语义 class：
``td.d-td-title`` 产品名、``td.d-td-boxTwo a.d-td-download`` 条款、``td.d-td-explain a``
产品说明、``td.d-td-level`` 风险等级、``td.d-td-stats`` 在售/停售。

两个下载链接都不是直链，而是站内 PDF 阅读器：

    /r/cms/www/default/generic/web/viewer.html?file=/u/cms/www/202612/08155834to94.pdf

适配器把 ``file`` 参数取出来拼成真正文件地址，阅读器外壳不当作附件地址。费率表、现价表
官网这两本表里没有，如实记 missing。只做资料发现：不下载、不算哈希、不写库。
"""

from hashlib import sha256
import re
from urllib.parse import parse_qs, urljoin, urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

ORIGIN = 'https://www.generali.com.cn'
ON_SALE = ORIGIN + '/c/www/bxcpzs.jhtml'
STOPPED = ORIGIN + '/c/www/bxcpts.jhtml'
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


def _file_url(link, page_url):
    raw = (link.get('href') or '').strip()
    if not raw or raw.startswith('#') or raw.startswith('javascript'):
        return None, None
    target = urljoin(page_url, raw)
    parts = urlsplit(target)
    if 'viewer.html' in parts.path:
        inner = (parse_qs(parts.query).get('file') or [''])[0].strip()
        if inner:
            target = urljoin(page_url, inner)
            parts = urlsplit(target)
    valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
    return (target if valid else None), (raw if not valid else target)


class GeneraliAdapter:
    key = 'generali'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return (CatalogEntry('on_sale', '在售产品', ON_SALE, sales_status='在售'),
                CatalogEntry('stopped', '停售产品', STOPPED, sales_status='停售'))

    async def read_page(self, query):
        entry = next((item for item in self.list_catalogs() if item.key == query.entry.key), None)
        if entry is None:
            raise ValueError('中意财险仅支持在售与停售两本目录')
        if query.cursor not in (None, 1):
            raise ValueError('中意财险两本目录均为单页，不存在续页')
        try:
            response = await self.gateway.fetch_page(entry.url)
        except Exception as error:
            return CatalogPage(CatalogSource(entry.url), requested_url=entry.url, failures=(
                CatalogFailure('request_error', str(error) or type(error).__name__,
                               entry_key=entry.key, url=entry.url),))
        page_url = response['url']
        source = CatalogSource(page_url, response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        rows, failures = [], []
        for offset, tr in enumerate(soup.select('tr')):
            title = tr.select_one('td.d-td-title')
            if title is None:
                continue
            name = _text(title)
            if not name:
                continue
            materials, seen = [], set()
            for selector, field in (('td.d-td-boxTwo a', 'clause'),
                                    ('td.d-td-explain a', 'prospectus')):
                link = tr.select_one(selector)
                if link is None:
                    continue
                target, raw = _file_url(link, page_url)
                label = _text(link) or field
                materials.append(Attachment(field, raw or '', field,
                                            'available' if target else 'invalid',
                                            raw, target, label))
                seen.add(field)
            materials.extend(Attachment(field, 'missing', field, 'missing')
                             for field in REQUIRED_FIELDS if field not in seen)
            level = tr.select_one('td.d-td-level')
            status = tr.select_one('td.d-td-stats')
            evidence = {'category': _text(level)} if level is not None and _text(level) else {}
            if status is not None and _text(status):
                evidence['salesStatus'] = _text(status)
            key = _digest('|'.join([name] + [item.raw or '' for item in materials]))
            rows.append(CatalogRow(RowRef(entry.key, key, key), name, source, tuple(materials),
                                   entry.sales_status, evidence, row_index=offset,
                                   receipt_key=key, sales_status=entry.sales_status))
        if not rows:
            failures.append(CatalogFailure('invalid_response', '中意财险未解析到产品行',
                                           entry_key=entry.key, url=page_url))
        return CatalogPage(source, tuple(rows), observed_count=len(rows), requested_url=page_url,
                           content_type=response.get('contentType'), failures=tuple(failures))
