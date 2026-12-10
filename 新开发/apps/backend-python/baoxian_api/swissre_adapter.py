"""瑞再企商保险有限公司「产品基本信息」适配器。

这家的公开信息披露里，产品被拆成三本，各自是一张服务端表格：

* 在售产品 ``/index.php/node/240``：两列「在售产品名称 / 产品说明书/产品说明」，
  左列是纯文字产品名，右列挂一份 PDF（正文标为「产品说明PDF文档」）；
* 个人保险产品（停售） ``/index.php/node/205``：七列，左列产品名本身是条款 PDF 链接，
  第二列挂费率表（docx），后面是产品类别／主附险／经营区域／注册号／备案编号；
* 产品停售公告 ``/index.php/node/192``：一行，一份停售公告 PDF 加披露时间。

三本分开登记，附件按列上的链接归类：左列算条款（在售那本左列没有文件，只有说明书），
「费率表」列算 rate_table，「说明」列算 prospectus。页面里的表格是 Drupal 富文本导出的
内联样式，没有语义 class，只能按表头文字找列。只做资料发现：不下载、不算哈希、不写库。
"""

from hashlib import sha256
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

ORIGIN = 'https://www.swissrecorporatesolutions.com.cn'
ON_SALE = ORIGIN + '/index.php/node/240'
STOPPED = ORIGIN + '/index.php/node/205'
NOTICE = ORIGIN + '/index.php/node/192'
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


def _columns(table):
    head = table.select_one('tr')
    if head is None:
        return {}
    labels = [_text(cell) for cell in head.select('th,td')]
    columns = {}
    for position, label in enumerate(labels):
        if position == 0:
            columns[position] = 'clause'
        elif '费率' in label:
            columns[position] = 'rate_table'
        elif '说明' in label:
            columns[position] = 'prospectus'
        elif '公告' in label:
            columns[position] = 'clause'
    return columns


def _attachment(cell, kind, page_url):
    for link in cell.select('a[href]'):
        raw = (link.get('href') or '').strip()
        if not raw or raw.startswith('#') or raw.startswith('javascript'):
            continue
        target = urljoin(page_url, raw)
        parts = urlsplit(target)
        valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
        label = _text(link) or raw.rsplit('/', 1)[-1]
        return Attachment(kind, '0', kind, 'available' if valid else 'invalid', raw,
                          target if valid else None, label)
    return None


class SwissreAdapter:
    key = 'swissre'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return (CatalogEntry('on_sale', '在售产品', ON_SALE, sales_status='在售'),
                CatalogEntry('stopped', '个人保险产品（停售）', STOPPED, sales_status='停售'),
                CatalogEntry('notice', '产品停售公告', NOTICE, sales_status='停售'))

    async def read_page(self, query):
        entry = next((item for item in self.list_catalogs() if item.key == query.entry.key), None)
        if entry is None:
            raise ValueError('瑞再企商仅支持在售、停售、停售公告三本目录')
        if query.cursor not in (None, 1):
            raise ValueError('瑞再企商三本目录均为单页，不存在续页')
        try:
            response = await self.gateway.fetch_page(entry.url)
        except Exception as error:
            return CatalogPage(CatalogSource(entry.url), requested_url=entry.url, failures=(
                CatalogFailure('request_error', str(error) or type(error).__name__,
                               entry_key=entry.key, url=entry.url),))
        page_url = response['url']
        source = CatalogSource(page_url, response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        table = soup.select_one('table')
        rows, failures = [], []
        if table is None:
            return CatalogPage(source, requested_url=page_url, failures=(
                CatalogFailure('invalid_response', '瑞再企商未找到产品表格',
                               entry_key=entry.key, url=page_url),))
        columns = _columns(table)
        for offset, tr in enumerate(table.select('tr')):
            cells = tr.find_all('td', recursive=False)
            if len(cells) < 2:
                continue
            name = _text(cells[0])
            if not name or not tr.select('a[href]'):
                # 表头行只有文字（产品名称/在售产品名称……），没有任何附件链接。
                continue
            materials, seen = [], set()
            for position, kind in columns.items():
                if position >= len(cells):
                    continue
                item = _attachment(cells[position], kind, page_url)
                if item is None:
                    if position == 0 and kind == 'clause':
                        # 在售那本左列只有文字，条款本身不在这一列。
                        continue
                    continue
                materials.append(item)
                seen.add(kind)
            materials.extend(Attachment(field, 'missing', field, 'missing')
                             for field in REQUIRED_FIELDS if field not in seen)
            register = next((_text(cell) for cell in cells
                             if re.match(r'^[（(]?C0\d{10,}', _text(cell))), None)
            evidence = {'registerNo': register} if register else {}
            if entry.key == 'notice':
                published = next((_text(cell) for cell in cells[1:]
                                  if re.search(r'\d{4}', _text(cell))), None)
                if published:
                    evidence['publishedAt'] = published
            key = _digest('|'.join([name] + [item.raw or '' for item in materials]))
            rows.append(CatalogRow(RowRef(entry.key, key, key), name, source, tuple(materials),
                                   entry.sales_status, evidence, row_index=offset,
                                   receipt_key=key, sales_status=entry.sales_status))
        if not rows:
            failures.append(CatalogFailure('invalid_response', '瑞再企商未解析到产品行',
                                           entry_key=entry.key, url=page_url))
        return CatalogPage(source, tuple(rows), observed_count=len(rows), requested_url=page_url,
                           content_type=response.get('contentType'), failures=tuple(failures))
