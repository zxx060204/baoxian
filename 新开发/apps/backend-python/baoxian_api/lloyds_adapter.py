"""劳合社保险（中国）有限公司「产品基本信息」适配器。

官网是 Angular SPA（``/#/OpenInfoBase/1``），页面本身没有内容：控制器
``OpenInfoBaseController`` 去 ``GET /Data/BaseInfo?isPub=1`` 取 JSON，正文放在
``baseInfo[].Content`` 里，再用 ``dy-compile`` 编译成 HTML。所以适配器不渲染页面，
直接调同一个 JSON 接口，取 ``Title == 产品基本信息`` 那一条。

那条正文是一段富文本：每行一个小标题（``<strong>职业责任保险`` 之类）后面跟若干条
条款 PDF 链接（``/UploadFile/file/日期/文件.pdf``）。同一个险种往往挂多个版本
（中文版、Markel 承保部版本），所以按小标题聚成一行、多份条款挂在同一行上，
比硬拆成「一个版本一行」更贴近官网的分法；标题缺失的链接按险种 + 序号记名。

只给条款，费率表／现价表／说明书如实记 missing；适配器只做资料发现，不下载。
"""

from hashlib import sha256
import json
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, NavigableString, Tag

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

ORIGIN = 'https://www.lloyds.com.cn'
API = ORIGIN + '/Data/BaseInfo?isPub=1'
TARGET = '产品基本信息'
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


class LloydsAdapter:
    key = 'lloyds'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return (CatalogEntry('products', '产品基本信息', API),)

    async def read_page(self, query):
        entry = query.entry
        if entry.key != 'products':
            raise ValueError('劳合社中国仅支持产品基本信息目录')
        if query.cursor not in (None, 1):
            raise ValueError('劳合社中国产品基本信息为单页目录')
        try:
            response = await self.gateway.fetch_page(API)
        except Exception as error:
            return CatalogPage(CatalogSource(API), requested_url=API, failures=(
                CatalogFailure('request_error', str(error) or type(error).__name__,
                               entry_key=entry.key, url=API),))
        try:
            payload = json.loads(response['html'])
        except ValueError as error:
            return CatalogPage(CatalogSource(API), requested_url=API, failures=(
                CatalogFailure('invalid_response', f'劳合社接口返回的不是 JSON：{error}',
                               entry_key=entry.key, url=API),))
        section = next((item for item in payload.get('baseInfo') or []
                        if (item.get('Title') or '').strip() == TARGET), None)
        if section is None:
            return CatalogPage(CatalogSource(API, response['html'], 'json'), requested_url=API,
                               failures=(CatalogFailure('invalid_response',
                                                        '劳合社未找到产品基本信息栏目',
                                                        entry_key=entry.key, url=API),))
        content = section.get('Content') or ''
        source = CatalogSource(API, content, 'html')
        groups = self._group(content)
        rows, failures = [], []
        for offset, (category, links) in enumerate(groups):
            attachments = []
            for index, (label, href) in enumerate(links, start=1):
                target = urljoin(ORIGIN + '/', href.lstrip('/'))
                parts = urlsplit(target)
                valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
                name = label or f'{category}条款（{index}）'
                attachments.append(Attachment('clause', href, 'clause',
                                              'available' if valid else 'invalid',
                                              href, target if valid else None, name))
            if not attachments:
                continue
            clause_count = len(attachments)
            key = _digest('|'.join([category] + [item.raw for item in attachments]))
            seen = {item.kind for item in attachments}
            attachments.extend(Attachment(field, 'missing', field, 'missing')
                               for field in REQUIRED_FIELDS if field not in seen)
            rows.append(CatalogRow(RowRef(entry.key, key, key), category, source,
                                   tuple(attachments),
                                   version_evidence={'category': category,
                                                     'clauses': clause_count},
                                   row_index=offset, receipt_key=key))
        if not rows:
            return CatalogPage(source, requested_url=API, content_type=response.get('contentType'),
                               failures=(CatalogFailure('invalid_response',
                                                        '劳合社产品基本信息未解析到条款链接',
                                                        entry_key=entry.key, url=API),))
        return CatalogPage(source, tuple(rows), observed_count=len(rows), requested_url=API,
                           content_type=response.get('contentType'), failures=tuple(failures))

    @staticmethod
    def _group(content):
        """按富文本里的小标题分组：小标题是 <strong> 里的纯文字，条款是 <a> 上的 pdf 链接。"""
        soup = BeautifulSoup(content, 'html.parser')
        groups, category, current = [], '产品基本信息', []
        for node in soup.descendants:
            if isinstance(node, NavigableString):
                continue
            if not isinstance(node, Tag):
                continue
            if node.name == 'strong':
                title = _text(node)
                if title and not node.select_one('a'):
                    if current:
                        groups.append((category, current))
                        current = []
                    category = title
                continue
            if node.name == 'a' and node.get('href'):
                href = node['href'].strip()
                if not href.lower().endswith(('.pdf', '.doc', '.docx')):
                    continue
                current.append((_text(node), href))
        if current:
            groups.append((category, current))
        return [(name, links) for name, links in groups if links]
