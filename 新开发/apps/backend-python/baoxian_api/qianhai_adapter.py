"""前海人寿保险股份有限公司产品基本信息目录适配器。

「公开信息披露 → 基本信息 → 产品基本信息」（``https://www.foresealife.com/publicInfo.html``）
整页由前端脚本按在售／停售两个标签渲染，静态 HTML 里表格体是空的，所以必须走渲染通道，
停售那一本还要点一次 ``.sell-base-2`` 才会把行换过来。实测在售 92 条、停售 326 条。

渲染后的行结构（表 ``#cpjbxxTB``，九列）：

    序号 / 产品名称 / 产品条款 / 产品费率表 / 产品说明书-产品说明 / 现金价值 /
    其他材料 / 历史版本 / 产品分类分级

条款、费率表、说明书三列不是 <a href>，而是 ``onclick="OPEN_WIN_YS('/upload/file/...pdf')"``；
「其他材料」才是真 href（常见是 zip 打包）；「现金价值」和「历史版本」都只有
``onclick="cashValue('T4066')"`` 这类**编码入口**，官网不在这张表里给现价表直链——
点开以后是另一个按险种编码查参数的表单，跟目录不是一回事。所以现价类目这里如实记
``empty``，并把险种编码留在 ``raw``／``cashValueCode`` 里，不编造文件地址。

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

ORIGIN = 'https://www.foresealife.com'
PAGE = ORIGIN + '/publicInfo.html'
TABLE_ID = 'cpjbxxTB'
TAB_JS = "sell_base('停售', document.querySelector('.sell-base-2'))"
TAB_WAIT_MS = 2500
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')
FILE_CALL = re.compile(r"""OPEN_WIN_YS\(\s*['"]([^'"]+)['"]""")
CODE_CALL = re.compile(r"""cashValue\(\s*['"]([^'"]+)['"]""")
HISTORY_CALL = re.compile(r"""qryProductHistory\(\s*['"]([^'"]+)['"]""")
# 列标题在页面里被换行符切开（「产品说明书/ 产品说明」「产品分 类分级」），按关键词认列。
COLUMNS = (('clause', '产品条款'), ('rate_table', '产品费率表'),
           ('prospectus', '产品说明书'), ('cash_value_table', '现金价值'),
           ('other_material', '其他材料'))
# 这两列不是材料：历史版本/分类分级只作为行证据留着。
EXTRA_COLUMNS = (('history', '历史版本'), ('grade', '产品分'))


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


class QianhaiAdapter:
    key = 'qianhai'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return (CatalogEntry('on_sale', '在售产品', PAGE, first_cursor=1, sales_status='在售',
                             params={'tab': None}),
                CatalogEntry('stopped', '停售产品', PAGE, first_cursor=1, sales_status='停售',
                             params={'tab': '停售'}))

    async def read_page(self, query):
        entry = next((item for item in self.list_catalogs() if item.key == query.entry.key), None)
        if entry is None:
            raise ValueError('前海人寿仅支持在售与停售两本产品基本信息目录')
        cursor = query.cursor if query.cursor is not None else 1
        if cursor != 1:
            raise ValueError('前海人寿产品基本信息为单页目录，不存在续页')
        render_options = {'wait_for_selector': f'#{TABLE_ID} tbody.products tr'}
        if entry.params['tab']:
            # 标签栏在隐藏的 tab-pane 里，点不到，直接调页面函数切到停售。
            render_options['clicks'] = [{'js': TAB_JS, 'wait_ms': TAB_WAIT_MS}]
        try:
            response = await self.gateway.fetch_page(PAGE, {'render': 'always',
                                                           'renderOptions': render_options})
        except Exception as error:
            return CatalogPage(CatalogSource(PAGE), requested_url=PAGE, failures=(
                CatalogFailure('request_error', str(error) or type(error).__name__,
                               entry_key=entry.key, url=PAGE),))
        source = CatalogSource(response['url'], response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        table = soup.find('table', id=TABLE_ID)
        body = table.select_one('tbody.products') if table else None
        if body is None or not body.select('tr'):
            return CatalogPage(source, requested_url=PAGE, content_type=response.get('contentType'),
                               failures=(CatalogFailure('invalid_response',
                                                        '前海人寿产品表渲染后仍无产品行',
                                                        entry_key=entry.key, url=PAGE,
                                                        details={'title': response.get('title'),
                                                                  'clickFailures':
                                                                      response.get('clickFailures')}),))
        index = self._columns(table)
        rows = []
        for offset, tr in enumerate(body.select('tr')):
            cells = tr.find_all('td', recursive=False)
            name_at = index.get('name')
            if name_at is None or len(cells) <= name_at:
                continue
            name = _text(cells[name_at])
            if not name:
                continue
            rows.append(self._row(entry, name, cells, index, source, offset))
        return CatalogPage(source, tuple(rows), next_cursor=None, observed_count=len(rows),
                           observed_cursor=1, requested_url=PAGE,
                           content_type=response.get('contentType'))

    def _row(self, entry, name, cells, index, source, offset):
        attachments = []
        for kind, _ in COLUMNS:
            position = index.get(kind)
            cell = cells[position] if position is not None and position < len(cells) else None
            attachments.append(self._attachment(kind, cell, source, position))
        attachments = [item for item in attachments if item is not None]
        seen = {item.kind for item in attachments}
        attachments.extend(Attachment(field, 'missing', field, 'missing')
                           for field in REQUIRED_FIELDS if field not in seen)
        grade_cell = cells[index['grade']] if index.get('grade') is not None and index['grade'] < len(cells) else None
        grade = _text(grade_cell) if grade_cell else ''
        code = next((item.raw for item in attachments
                     if item.kind == 'cash_value_table' and item.raw), '')
        key = _digest('|'.join((name, entry.key, str(code))))
        return CatalogRow(RowRef(entry.key, key, key), name, source, tuple(attachments),
                          'current' if entry.key == 'on_sale' else 'historical',
                          {'grade': grade, 'cashValueCode': code or None,
                           'columns': [_text(cell) for cell in cells]},
                          row_index=offset, receipt_key=key, sales_status=entry.sales_status)

    def _attachment(self, kind, cell, source, position):
        if cell is None:
            return None
        field = str(position) if position is not None else kind
        raw = ''
        link = cell.select_one('a[href]')
        if link is not None:
            href = (link.get('href') or '').strip()
            onclick = link.get('onclick') or ''
            match = FILE_CALL.search(onclick)
            raw = match.group(1) if match else href
            if raw and raw not in ('#', 'javascript:;', 'javascript:void(0)'):
                target = urljoin(source.url, raw)
                parts = urlsplit(target)
                valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
                return Attachment(kind, field, kind, 'available' if valid else 'invalid', raw,
                                  target if valid else None, kind)
        onclick = ' '.join(node.get('onclick') or '' for node in cell.select('[onclick]'))
        code = CODE_CALL.search(onclick)
        if code and kind == 'cash_value_table':
            # 现价表只有险种编码入口，目录页不给文件，按 empty 记并保留编码。
            return Attachment(kind, field, kind, 'empty', code.group(1), None, kind)
        return Attachment(kind, field, kind, 'empty')

    @staticmethod
    def _columns(table):
        index, heads = {}, []
        for row in table.select('thead tr'):
            heads = [_text(cell) for cell in row.select('td,th')]
        for position, head in enumerate(heads):
            for kind, keyword in COLUMNS + EXTRA_COLUMNS:
                if keyword in head and kind not in index:
                    index[kind] = position
            if '产品名称' in head and 'name' not in index:
                index['name'] = position
        return index
