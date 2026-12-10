"""诚泰财产保险股份有限公司「保险产品目录、条款、说明书」适配器。

栏目首页 ``/Productinformation/`` 是一张 14 行的目录：一行一个险类，点进去是一篇列表页
（``/Productinformation/20200909/4987.html`` 之类），每篇列表页里是若干张服务端表格。

表格本身不好按列取：序号列用了 ``rowspan``，同一张表里行的 td 数量是 5 个或 6 个，
直接按列下标会错位。适配器改成按单元格内容定位——

* 条款：行里唯一一个 ``.pdf`` 链接，产品名取这个链接的文字；
* 备案号：文本匹配 ``(诚泰财险)(备-...`` 的单元格；
* 主附险：文本正好是「主险」或「附加险」的单元格；
* 停用日期：文本形如「2025年12月1日」的单元格，有这个日期就是停售产品。

13 个险类各登记一本，列表页没有分页控件（实测 14 篇都是单页）。条款之外，费率表／现价表／
说明书官网这一栏不单独披露，如实记 missing。只做资料发现：不下载、不算哈希、不写库。
"""

from hashlib import sha256
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

ORIGIN = 'https://www.champion-ic.com'
INDEX = ORIGIN + '/Productinformation/'
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')
DATE = re.compile(r'^\d{4}年\d{1,2}月\d{1,2}日$')
REGISTER = re.compile(r'备-')
CATALOGS = (
    # 栏目里那条「诚泰财产保险股份有限公司产品目录及产品说明」（8805.html）只有标题，
    # 正文既没有表格也没有附件，属占位文章，不当作一本目录登记。
    ('短期健康保险', '/Productinformation/20200909/4998.html'),
    ('责任保险', '/Productinformation/20200909/4997.html'),
    ('意外伤害保险', '/Productinformation/20200909/4996.html'),
    ('信用保险', '/Productinformation/20200909/4995.html'),
    ('机动车辆保险', '/Productinformation/20200909/4994.html'),
    ('农业保险', '/Productinformation/20200909/4993.html'),
    ('家庭财产保险', '/Productinformation/20200909/4992.html'),
    ('船舶保险', '/Productinformation/20200909/4991.html'),
    ('保证保险', '/Productinformation/20200909/4990.html'),
    ('工程保险', '/Productinformation/20200909/4989.html'),
    ('货物运输保险', '/Productinformation/20200909/4988.html'),
    ('企业财产保险', '/Productinformation/20200909/4987.html'),
    ('其他类', '/Productinformation/20230615/7486.html'),
)


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


class ChampionAdapter:
    key = 'champion'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return tuple(CatalogEntry('cat_%d' % position, label, ORIGIN + path)
                     for position, (label, path) in enumerate(CATALOGS))

    async def read_page(self, query):
        entry = next((item for item in self.list_catalogs() if item.key == query.entry.key), None)
        if entry is None:
            raise ValueError('诚泰财险仅支持 13 个险类的目录页')
        if query.cursor not in (None, 1):
            raise ValueError('诚泰财险各险类目录为单页，不存在续页')
        try:
            response = await self.gateway.fetch_page(entry.url)
        except Exception as error:
            return CatalogPage(CatalogSource(entry.url), requested_url=entry.url, failures=(
                CatalogFailure('request_error', str(error) or type(error).__name__,
                               entry_key=entry.key, url=entry.url),))
        page_url = response['url']
        source = CatalogSource(page_url, response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        rows, failures, seen_rows = [], [], set()
        offset = 0
        for table in soup.select('table'):
            for tr in table.select('tr'):
                cells = tr.find_all('td', recursive=False)
                if not cells:
                    continue
                link = next((anchor for anchor in tr.select('a[href]')
                             if '.pdf' in (anchor.get('href') or '').lower()), None)
                if link is None:
                    continue
                raw = (link.get('href') or '').strip()
                target = urljoin(page_url, raw)
                parts = urlsplit(target)
                valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
                name = _text(link) or raw.rsplit('/', 1)[-1]
                texts = [_text(cell) for cell in cells]
                register = next((value for value in texts if REGISTER.search(value)), None)
                stopped = next((value for value in texts if DATE.match(value)), None)
                kind_of_product = next((value for value in texts
                                        if value in ('主险', '附加险')), None)
                category = next((value for value in texts
                                 if value and value not in (name, register, stopped, kind_of_product)
                                 and value != '&nbsp;' and not value.isdigit()), None)
                identity = register or name
                if identity in seen_rows:
                    continue
                seen_rows.add(identity)
                attachments = [Attachment('clause', '0', 'clause',
                                          'available' if valid else 'invalid', raw,
                                          target if valid else None, name)]
                attachments.extend(Attachment(field, 'missing', field, 'missing')
                                   for field in REQUIRED_FIELDS if field != 'clause')
                evidence = {}
                if register:
                    evidence['registerNo'] = register
                if kind_of_product:
                    evidence['mainOrRider'] = kind_of_product
                if category:
                    evidence['category'] = category
                if stopped:
                    evidence['stoppedAt'] = stopped
                status = '停售' if stopped else '在售'
                key = _digest('|'.join([entry.key, identity, raw]))
                rows.append(CatalogRow(RowRef(entry.key, key, key), name, source,
                                       tuple(attachments), status, evidence, row_index=offset,
                                       receipt_key=key, sales_status=status))
                offset += 1
        if not rows:
            failures.append(CatalogFailure('invalid_response', '诚泰险类目录页未解析到条款行',
                                           entry_key=entry.key, url=page_url))
        return CatalogPage(source, tuple(rows), observed_count=len(rows), requested_url=page_url,
                           content_type=response.get('contentType'), failures=tuple(failures))
