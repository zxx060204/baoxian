"""幸福人寿保险股份有限公司产品基本信息目录适配器。

「信息披露 → 基本信息 → 产品基本信息」是一张服务端表格，地址形如
``https://www.happyinsurance.com.cn/info/list_25_26_1.html``，第 N 页是
``list_25_26_N.html``（实测 5 页 97 条，末页 17 条）。表头三列：序号／产品名称／产品材料。

产品材料一列是下拉盒（``div.down-dl > dd > div.bx > p > a``），一个产品挂几条就是几个
``<a href="/upload/file/YYYYMMDD/xxx.pdf">标签</a>``。标签写法不统一，同一类材料在不同
产品上可能写成「条款／产品条款」「现金价值表／现金价值全表」「产品说明书／产品说明」
「费率表／保险金额表」，所以按关键词归类，不按标签全等匹配。

列表页只给材料链接，不再进详情页；适配器只做资料发现，不下载、不判重、不写库。
"""

import re
from hashlib import sha256
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

ORIGIN = 'https://www.happyinsurance.com.cn'
LIST = ORIGIN + '/info/list_25_26_{page}.html'
PAGE_LINK = re.compile(r'list_25_26_(\d+)\.html')
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')
KIND_RULES = (('cash_value_table', ('现金价值', '现价')),
              ('prospectus', ('说明书', '产品说明')),
              ('clause', ('条款',)),
              ('rate_table', ('费率', '保险金额', '保费')))


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


def _kind_of(label):
    for kind, keywords in KIND_RULES:
        if any(word in label for word in keywords):
            return kind
    return 'other_material'


class XingfuAdapter:
    key = 'xingfu'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return (CatalogEntry('all', '产品基本信息（全部）', LIST.format(page=1), first_cursor=1),)

    async def read_page(self, query):
        entry = self.list_catalogs()[0]
        if query.entry.key != entry.key or query.entry.url != entry.url:
            raise ValueError('幸福人寿仅支持产品基本信息目录')
        cursor = query.cursor if query.cursor is not None else 1
        if not isinstance(cursor, int) or cursor < 1:
            raise ValueError('幸福人寿目录游标为页码，从 1 开始')
        url = LIST.format(page=cursor)
        try:
            response = await self.gateway.fetch_page(url)
        except Exception as error:
            return CatalogPage(CatalogSource(url), requested_url=url, failures=(
                CatalogFailure('request_error', str(error) or type(error).__name__,
                               entry_key=entry.key, cursor=cursor, url=url),))
        source = CatalogSource(response['url'], response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        table = self._table(soup)
        if table is None:
            return CatalogPage(source, requested_url=url, content_type=response.get('contentType'),
                               failures=(CatalogFailure('invalid_response',
                                                        '幸福人寿目录未找到产品基本信息表',
                                                        entry_key=entry.key, cursor=cursor,
                                                        url=url),))
        rows, failures = [], []
        for offset, tr in enumerate(table.select('tr')[1:]):
            cells = tr.find_all('td', recursive=False)
            if len(cells) < 2:
                continue
            name = _text(cells[1])
            if not name:
                failures.append(CatalogFailure('invalid_row', '目录行缺少产品名称',
                                               entry_key=entry.key, cursor=cursor,
                                               details={'rowIndex': offset}))
                continue
            materials = self._materials(cells, source)
            key = _digest(name)
            rows.append(CatalogRow(RowRef('all', key, key), name, source, materials, 'unknown',
                                   {'materials': [item.kind for item in materials]},
                                   row_index=offset, receipt_key=key))
        pages = [int(value) for value in PAGE_LINK.findall(response['html'])]
        last = max(pages) if pages else cursor
        return CatalogPage(source, tuple(rows), next_cursor=cursor + 1 if cursor < last else None,
                           observed_count=len(rows), observed_cursor=cursor, requested_url=url,
                           content_type=response.get('contentType'), failures=tuple(failures))

    def _materials(self, cells, source):
        attachments = []
        for position, link in enumerate(cells[-1].select('a[href]')):
            raw = (link.get('href') or '').strip()
            label = _text(link)
            if not raw or raw == '#' or raw.lower().startswith('javascript:'):
                continue
            target = urljoin(source.url, raw)
            parts = urlsplit(target)
            valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
            attachments.append(Attachment(_kind_of(label), str(position), _kind_of(label),
                                          'available' if valid else 'invalid', raw,
                                          target if valid else None, label or None))
        seen = {item.kind for item in attachments}
        attachments.extend(Attachment(field, 'missing', field, 'missing')
                           for field in REQUIRED_FIELDS if field not in seen)
        return tuple(attachments)

    @staticmethod
    def _table(soup):
        for table in soup.select('table'):
            trs = table.select('tr')
            if not trs:
                continue
            headers = [_text(cell) for cell in trs[0].select('th,td')]
            if '产品名称' in headers and any('材料' in header for header in headers):
                return table
        return None
