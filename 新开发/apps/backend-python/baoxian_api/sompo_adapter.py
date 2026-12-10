"""日本财产保险（中国）有限公司「商品信息」目录适配器。

「公开信息披露 → 基本信息 → 商品信息」（``https://www.sompo-cn.com/cn/about.aspx?TypeId=10069``）
是一张服务端渲染的两列表：左列「险种」，右列「条款内容及产品说明书（退保条款等）」。

右列不是一列直链，而是一段富文本：先是「产品分类：P1」这样的分类标记，随后用顿号
串起若干 ``a.ke-insertfile``——条款 PDF 的文字里带注册号，说明书 PDF 的文字是
「重要事项说明书（包含产品说明）」。有的行还挂着费率表。所以产品名从条款链接的文字里取，
材料按链接文字归类，而不是按列位置取。

单页全量（实测 84 行），没有分页控件。适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

from hashlib import sha256
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

ORIGIN = 'https://www.sompo-cn.com'
PAGE = ORIGIN + '/cn/about.aspx?TypeId=10069'
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')
KIND_RULES = (('rate_table', ('费率',)), ('cash_value_table', ('现金价值', '现价')),
              ('prospectus', ('说明书', '产品说明')), ('clause', ('条款', '注册号')))
REGISTER_NO = re.compile(r'注册号[：:]\s*([A-Za-z0-9]+)')


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


def _kind_of(label):
    for kind, keywords in KIND_RULES:
        if any(word in label for word in keywords):
            return kind
    return 'other_material'


class SompoJapanAdapter:
    key = 'sompo'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return (CatalogEntry('all', '商品信息（全部）', PAGE, sales_status='在售'),)

    async def read_page(self, query):
        entry = self.list_catalogs()[0]
        if query.entry.key != entry.key:
            raise ValueError('日本财产保险仅支持商品信息目录')
        if query.cursor not in (None, 1):
            raise ValueError('日本财险商品信息为单页目录，不存在续页')
        try:
            response = await self.gateway.fetch_page(PAGE)
        except Exception as error:
            return CatalogPage(CatalogSource(PAGE), requested_url=PAGE, failures=(
                CatalogFailure('request_error', str(error) or type(error).__name__,
                               entry_key=entry.key, url=PAGE),))
        source = CatalogSource(response['url'], response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        table = next((item for item in soup.select('table')
                      if item.select('a.ke-insertfile')), None)
        if table is None:
            return CatalogPage(source, requested_url=PAGE, content_type=response.get('contentType'),
                               failures=(CatalogFailure('invalid_response',
                                                        '日本财险未找到商品信息表',
                                                        entry_key=entry.key, url=PAGE),))
        rows, failures = [], []
        for offset, tr in enumerate(table.select('tr')):
            cells = tr.find_all('td', recursive=False)
            links = [link for link in tr.select('a.ke-insertfile') if (link.get('href') or '').strip()]
            if not links:
                continue
            attachments = []
            for position, link in enumerate(links):
                raw = (link.get('href') or '').strip()
                target = urljoin(source.url, raw)
                parts = urlsplit(target)
                valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
                label = _text(link)
                attachments.append(Attachment(_kind_of(label), str(position), _kind_of(label),
                                              'available' if valid else 'invalid', raw,
                                              target if valid else None, label or None))
            clause = next((item for item in attachments if item.kind == 'clause'), None)
            if clause is None or not clause.source_category:
                failures.append(CatalogFailure('invalid_row', '商品信息行缺少条款链接文字',
                                               entry_key=entry.key,
                                               details={'rowIndex': offset}))
                continue
            name = clause.source_category
            seen = {item.kind for item in attachments}
            attachments.extend(Attachment(field, 'missing', field, 'missing')
                               for field in REQUIRED_FIELDS if field not in seen)
            match = REGISTER_NO.search(name)
            key = _digest('|'.join((name, clause.url or '')))
            rows.append(CatalogRow(RowRef(entry.key, key, key), name, source,
                                   tuple(attachments), entry.sales_status,
                                   {'category': _text(cells[0]) if cells else None,
                                    'registerNo': match.group(1) if match else None},
                                   row_index=offset, receipt_key=key,
                                   sales_status=entry.sales_status))
        return CatalogPage(source, tuple(rows), observed_count=len(rows), requested_url=PAGE,
                           content_type=response.get('contentType'), failures=tuple(failures))
