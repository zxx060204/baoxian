"""国元农业保险股份有限公司「产品基本信息」目录适配器。

``/plxx/jbxx/cpjbxx.htm`` 本身只有两条清单：

    审批或备案的产品目录和条款（商业险）  → info/1186/14929.htm
    审批或备案的产品目录和条款（农业保险） → info/1186/17665.htm

每张清单是一个详情页，页面上挂着一份 Excel 清单（「商业险在售产品清单.xls」）和几百份
条款附件（「XXX条款.doc／.docx」）。所以适配器把详情页当成子目录：父目录两行是清单本身，
子目录逐行返回条款附件，产品名从附件名剥掉「-条款」和扩展名得到，清单 Excel 单独成行。

附件地址是 ``/system/_content/download.jsp?urltype=news.DownloadAttachUrl&owner=...&wbfileid=...``
这种下载跳转，适配器只保留跳转地址，不跟进去取文件。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

from hashlib import sha256
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow, CatalogSource,
    ChildCatalogRef, RowRef,
)

ORIGIN = 'https://www.gynybx.com.cn'
INDEX = ORIGIN + '/plxx/jbxx/cpjbxx.htm'
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')
SHEET_SUFFIX = ('.xls', '.xlsx')
CLAUSE_SUFFIX = re.compile(r'[-－—]?条款(\.(docx?|pdf))?$', re.I)


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


def _product_name(label):
    stem = re.sub(r'\.(docx?|pdf)$', '', label, flags=re.I)
    return CLAUSE_SUFFIX.sub('', stem).strip() or label


class GynybxAdapter:
    key = 'gynybx'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return (CatalogEntry('index', '产品基本信息（清单入口）', INDEX, first_cursor=1),)

    async def read_page(self, query):
        if query.entry.key == 'index':
            return await self._index_page(query)
        if query.entry.key.startswith('sheet:'):
            return await self._sheet_page(query)
        raise ValueError('国元农业仅支持清单入口与其两张清单')

    async def _index_page(self, query):
        entry = self.list_catalogs()[0]
        if query.cursor not in (None, 1):
            raise ValueError('国元农业清单入口为单页目录，不存在续页')
        try:
            response = await self.gateway.fetch_page(INDEX)
        except Exception as error:
            return CatalogPage(CatalogSource(INDEX), requested_url=INDEX, failures=(
                CatalogFailure('request_error', str(error) or type(error).__name__,
                               entry_key=entry.key, url=INDEX),))
        source = CatalogSource(response['url'], response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        rows, children, failures = [], [], []
        for offset, link in enumerate(soup.select('a[href*="/info/1186/"]')):
            raw = (link.get('href') or '').strip()
            label = _text(link)
            if not raw or not label:
                continue
            # 链接把日期和附件名一起裹进来了，标题只取日期之前那一段。
            label = re.split(r'\s+20\d\d年', label)[0].strip() or label
            target = urljoin(source.url, raw)
            sheet_id = target.rsplit('/', 1)[-1].split('.')[0]
            key = _digest(target)
            row = CatalogRow(RowRef(entry.key, key, key), label, source,
                             (Attachment('other_material', '0', 'other_material', 'available',
                                         raw, target, label),),
                             'unknown', {'sheetId': sheet_id}, row_index=offset, receipt_key=key)
            rows.append(row)
            children.append(ChildCatalogRef(
                CatalogEntry(f'sheet:{sheet_id}', label, target, first_cursor=1,
                             params={'parent': label}),
                row.ref))
        if not rows:
            failures.append(CatalogFailure('invalid_response', '国元农业未找到产品清单入口',
                                           entry_key=entry.key, url=INDEX))
        return CatalogPage(source, tuple(rows), child_queries=tuple(children),
                           observed_count=len(rows), requested_url=INDEX,
                           content_type=response.get('contentType'), failures=tuple(failures))

    async def _sheet_page(self, query):
        entry = query.entry
        if query.cursor not in (None, 1):
            raise ValueError('国元农业单张清单为单页目录，不存在续页')
        try:
            response = await self.gateway.fetch_page(entry.url)
        except Exception as error:
            return CatalogPage(CatalogSource(entry.url), requested_url=entry.url, failures=(
                CatalogFailure('request_error', str(error) or type(error).__name__,
                               entry_key=entry.key, url=entry.url),))
        source = CatalogSource(response['url'], response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        rows, failures = [], []
        seen = set()
        for offset, link in enumerate(soup.select('a[href*="download.jsp"]')):
            raw = (link.get('href') or '').strip()
            label = _text(link)
            if not raw or not label:
                continue
            # 同一份附件在详情页被挂了两次（正文一处、附件清单一处），按地址去重。
            if raw in seen:
                continue
            seen.add(raw)
            target = urljoin(source.url, raw)
            parts = urlsplit(target)
            valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
            if label.lower().endswith(SHEET_SUFFIX):
                rows.append(self._row(entry, offset, label, source, raw, target, valid,
                                      'other_material'))
                continue
            rows.append(self._row(entry, offset, _product_name(label), source, raw, target, valid,
                                  'clause', extra={'fileName': label}))
        if not rows:
            failures.append(CatalogFailure('invalid_response', '国元农业清单页未解析到附件',
                                           entry_key=entry.key, url=entry.url))
        return CatalogPage(source, tuple(rows), observed_count=len(rows), requested_url=entry.url,
                           content_type=response.get('contentType'), failures=tuple(failures))

    @staticmethod
    def _row(entry, offset, name, source, raw, target, valid, kind, extra=None):
        key = _digest(name + '|' + raw)
        attachments = [Attachment(kind, '0', kind, 'available' if valid else 'invalid', raw,
                                  target if valid else None, name)]
        if kind == 'clause':
            attachments.extend(Attachment(field, 'missing', field, 'missing')
                               for field in REQUIRED_FIELDS if field != 'clause')
        evidence = {'sheet': entry.params.get('parent')}
        evidence.update(extra or {})
        return CatalogRow(RowRef(entry.key, key, key), name, source, tuple(attachments), 'unknown',
                          evidence, row_index=offset, receipt_key=key)
