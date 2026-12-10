"""史带财产保险股份有限公司产品信息披露适配器。

「公开信息披露 → 产品基本信息」（``/disclosure/product-basic.html``）本身只是个三选一的
导航页，真正的目录在三本分册上：

    人身险        /disclosure/coverage.html          165 条
    财产险-责任险  /disclosure/product-liability.html   ?
    产品停售信息   /disclosure/product-discontinued.html 6 条公告

三本的表格体都是前端脚本填的，静态 HTML 里只有一行「正在加载数据...」，所以必须走渲染
通道；等 ``table tbody td a`` 出现再取快照（只等首屏，不加点击）。

两本在售册的列不同：人身险比财产险多一列「费率」（``/assets/docs/rsx/N.pdf``），
其余列（产品名称／产品类别／注册时间／注册号／备案号／产品条款和产品说明）一致；
条款和产品说明合成一个 PDF 挂在 ``/assets/docs/cgx/<注册号>.pdf``。停售册不是表格，
是「日期 + 公告标题 → 停售公告 PDF」的列表。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

from hashlib import sha256
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

ORIGIN = 'https://www.starrchina.cn'
LIFE = ORIGIN + '/disclosure/coverage.html'
PROPERTY = ORIGIN + '/disclosure/product-liability.html'
STOPPED = ORIGIN + '/disclosure/product-discontinued.html'
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')
KIND_RULES = (('rate_table', ('费率',)), ('cash_value_table', ('现金价值', '现价')),
              ('prospectus', ('说明书', '产品说明')), ('clause', ('条款',)))


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


def _kind_of(label):
    for kind, keywords in KIND_RULES:
        if any(word in label for word in keywords):
            return kind
    return 'other_material'


class StarrChinaAdapter:
    key = 'starrchina'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return (CatalogEntry('life', '人身险产品信息披露', LIFE, sales_status='在售',
                             params={'mode': 'table', 'rate': True}),
                CatalogEntry('property', '财产险-责任险信息披露', PROPERTY, sales_status='在售',
                             params={'mode': 'table', 'rate': False}),
                CatalogEntry('stopped', '产品停售信息', STOPPED, sales_status='停售',
                             params={'mode': 'list'}))

    async def read_page(self, query):
        entry = next((item for item in self.list_catalogs() if item.key == query.entry.key), None)
        if entry is None:
            raise ValueError('史带财险仅支持人身险、财产险、停售信息三本目录')
        if query.cursor not in (None, 1):
            raise ValueError('史带财险产品信息披露为单页目录，不存在续页')
        request = {'render': 'always',
                   'renderOptions': {'wait_for_selector': 'table tbody td a'}}
        try:
            response = await self.gateway.fetch_page(entry.url, request)
        except Exception as error:
            return CatalogPage(CatalogSource(entry.url), requested_url=entry.url, failures=(
                CatalogFailure('request_error', str(error) or type(error).__name__,
                               entry_key=entry.key, url=entry.url),))
        source = CatalogSource(response['url'], response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        if entry.params['mode'] == 'list':
            rows, failures = self._list_rows(soup, source, entry)
        else:
            rows, failures = self._table_rows(soup, source, entry)
        if not rows and not failures:
            failures = (CatalogFailure('invalid_response', '史带财险目录未解析到任何产品行',
                                       entry_key=entry.key, url=entry.url),)
        return CatalogPage(source, tuple(rows), observed_count=len(rows),
                           requested_url=entry.url, content_type=response.get('contentType'),
                           failures=tuple(failures))

    def _table_rows(self, soup, source, entry):
        table = next((item for item in soup.select('table')
                      if '产品名称' in _text(item.select_one('tr'))), None)
        if table is None:
            return [], [CatalogFailure('invalid_response', '史带财险未找到产品信息披露表',
                                       entry_key=entry.key, url=entry.url)]
        columns = self._columns(table, entry.params['rate'])
        rows, failures = [], []
        for offset, tr in enumerate(table.select('tr')):
            cells = tr.find_all('td', recursive=False)
            if len(cells) <= max(columns['name'], *(index for index, _ in columns['materials'])):
                continue
            name = _text(cells[columns['name']])
            if not name or '正在加载' in name:
                continue
            materials = []
            for index, kind in columns['materials']:
                materials.extend(self._cell_links(cells[index], source, kind))
            seen = {item.kind for item in materials}
            materials.extend(Attachment(field, 'missing', field, 'missing')
                             for field in REQUIRED_FIELDS if field not in seen)
            key = _digest(name + '|' + '|'.join(item.url or '' for item in materials))
            rows.append(CatalogRow(RowRef(entry.key, key, key), name, source, tuple(materials),
                                   entry.sales_status,
                                   {'category': _text(cells[columns['type']]),
                                    'registerNo': _text(cells[columns['register']])},
                                   row_index=offset, receipt_key=key,
                                   sales_status=entry.sales_status))
        return rows, failures

    @staticmethod
    def _columns(table, with_rate):
        header = [_text(cell) for cell in table.select_one('tr').select('th,td')]
        index = {label: position for position, label in enumerate(header)}
        clause = next((position for label, position in index.items() if '条款' in label), None)
        if clause is None:
            return {'name': 0, 'type': 1, 'register': 2, 'materials': []}
        materials = [(clause, 'clause')]
        if with_rate:
            rate = next((position for label, position in index.items() if '费率' in label), None)
            if rate is not None:
                materials.append((rate, 'rate_table'))
        return {'name': index.get('产品名称', 0), 'type': index.get('产品类别', 1),
                'register': next((position for label, position in index.items()
                                  if '注册号' in label or '备案号' in label), 2),
                'materials': materials}

    def _cell_links(self, cell, source, kind):
        attachments = []
        for link in cell.select('a[href]'):
            raw = (link.get('href') or '').strip()
            if not raw or raw == '#' or raw.lower().startswith('javascript'):
                continue
            target = urljoin(source.url, raw)
            parts = urlsplit(target)
            valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
            attachments.append(Attachment(kind, str(len(attachments)), kind,
                                          'available' if valid else 'invalid', raw,
                                          target if valid else None,
                                          _text(link) or None))
        return attachments

    def _list_rows(self, soup, source, entry):
        container = next((item for item in soup.select('ul, div')
                          if item.select('a[href$=".pdf"]') and '停售' in _text(item)), None)
        if container is None:
            container = soup
        rows, failures = [], []
        for offset, link in enumerate(container.select('a[href$=".pdf"]')):
            raw = (link.get('href') or '').strip()
            target = urljoin(source.url, raw)
            parts = urlsplit(target)
            valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
            name = _text(link)
            if not name:
                failures.append(CatalogFailure('invalid_row', '停售公告缺少标题',
                                               entry_key=entry.key, details={'rowIndex': offset}))
                continue
            materials = [Attachment('other_material', '0', 'other_material',
                                    'available' if valid else 'invalid', raw,
                                    target if valid else None, '停售公告')]
            key = _digest(name + '|' + raw)
            rows.append(CatalogRow(RowRef(entry.key, key, key), name, source, tuple(materials),
                                   entry.sales_status, {'announcement': True},
                                   row_index=offset, receipt_key=key,
                                   sales_status=entry.sales_status))
        return rows, failures
