"""富德财产保险股份有限公司「经营的产品目录及条款」适配器。

公开信息披露里这一栏目（``/publicinfo/jydbxcpmljtk/``）是一张超长单页：按险类拆成
十二张服务端表格（机动车辆保险、企业财产保险……其他），每张表前有一个
``h3.title12`` 标题，表头固定为「编号 / 产品名称 / 上市日期 / 产品状态 / 产品风险等级」，
产品名称本身就是条款 PDF 的链接（``/upload/publicinfo/jydbxcpmljtk/provision_N/M.pdf``）。

产品状态列直接写了在售／停售，所以这里按行给出销售状态，目录本身不预设。
只给条款，费率表／现价表／说明书如实记 missing；适配器只做资料发现，不下载。
"""

from hashlib import sha256
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

ORIGIN = 'https://www.fundins.com'
PAGE = ORIGIN + '/publicinfo/jydbxcpmljtk/'
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')
STATUS_WORDS = ('在售', '停售')


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


class FundinsAdapter:
    key = 'fundins'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return (CatalogEntry('all', '经营的产品目录及条款（全部险类）', PAGE),)

    async def read_page(self, query):
        entry = query.entry
        if entry.key != 'all':
            raise ValueError('富德财险仅支持产品目录及条款总表')
        if query.cursor not in (None, 1):
            raise ValueError('富德财险产品目录为单页，不存在续页')
        try:
            response = await self.gateway.fetch_page(PAGE)
        except Exception as error:
            return CatalogPage(CatalogSource(PAGE), requested_url=PAGE, failures=(
                CatalogFailure('request_error', str(error) or type(error).__name__,
                               entry_key=entry.key, url=PAGE),))
        source = CatalogSource(response['url'], response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        rows, failures = [], []
        for table in soup.select('table'):
            header = [_text(cell) for cell in table.select('tr')[0].select('th,td')]
            if '产品名称' not in header:
                continue
            indexes = {label: position for position, label in enumerate(header)}
            name_index = indexes['产品名称']
            status_index = indexes.get('产品状态')
            category = _text(table.find_previous('h3') or table)
            for offset, tr in enumerate(table.select('tbody tr') or table.select('tr')[1:]):
                cells = tr.find_all('td', recursive=False)
                if len(cells) <= name_index:
                    continue
                link = cells[name_index].select_one('a[href]')
                name = _text(cells[name_index])
                if not link or not name:
                    continue
                target = content_url(link['href'])
                status = _text(cells[status_index]) if status_index is not None else ''
                sales_status = status if status in STATUS_WORDS else None
                attachments = [Attachment('clause', '0', 'clause', 'available',
                                          link['href'], target, name)]
                attachments.extend(Attachment(field, 'missing', field, 'missing')
                                   for field in REQUIRED_FIELDS if field != 'clause')
                key = _digest('|'.join([category, name, link['href']]))
                rows.append(CatalogRow(RowRef(entry.key, key, key), name, source,
                                       tuple(attachments),
                                       version_evidence={
                                           'category': category,
                                           'fileName': link['href'].rsplit('/', 1)[-1],
                                           'listedAt': _text(cells[indexes['上市日期']])
                                           if '上市日期' in indexes else None},
                                       row_index=offset, receipt_key=key,
                                       sales_status=sales_status))
        if not rows:
            return CatalogPage(source, requested_url=PAGE, content_type=response.get('contentType'),
                               failures=(CatalogFailure('invalid_response',
                                                        '富德未解析到产品目录行',
                                                        entry_key=entry.key, url=PAGE),))
        return CatalogPage(source, tuple(rows), observed_count=len(rows), requested_url=PAGE,
                           content_type=response.get('contentType'), failures=tuple(failures))


def content_url(href):
    """表格里的 href 都是站内相对路径，统一补成绝对地址；非法地址交回 invalid 处理。"""
    target = href if href.startswith(('http://', 'https://')) else ORIGIN + href
    parts = urlsplit(target)
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        return None
    return target
