"""日本兴亚财产保险（中国）有限公司「保险产品目录及条款」适配器。

栏目地址 ``/zh_CN/clauses/index.html``。服务端返回的 HTML 里没有一条 <a>，目录树整棵
内联在脚本变量里：

    var jsonData = [{ id, label, html, pid, children: [...] }, ...]

节点三层：险类（企业财产保险/工程保险/责任保险/家庭财产保险/货物运输保险/意外险）→
产品（财产一切险、公众责任保险……）→ 文件（条款、条款的重要事项说明书）。附加险那一支
只有两层，第二层直接就是一份附加条款。``html`` 字段是相对路径 ``html/FAR002.html``，
正文是 HTML 不是 PDF。

这份 jsonData 里夹着被注释掉的旧条目（``// ,{ ... }``），直接 json.loads 会报错，适配器
按行去掉 ``//`` 注释并清理尾逗号后再解析。有子节点的节点算产品行，名称取产品节点自己的
label；没有子节点的叶子各自成行，名称取条款名。凡 label 提到「重要事项」「说明书」的算
prospectus，其余算 clause；费率表、现价表官网不给，如实记 missing。
只做资料发现：不下载、不算哈希、不写库。
"""

from hashlib import sha256
import json
import re
from urllib.parse import urljoin, urlsplit

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

PAGE = 'https://www.nipponkoa-cn.com/zh_CN/clauses/index.html'
BASE = 'https://www.nipponkoa-cn.com/zh_CN/clauses/'
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _strip_comments(text):
    text = re.sub(r'^\s*//.*$', '', text, flags=re.M)
    return re.sub(r',\s*([}\]])', r'\1', text)


def _payload(html):
    marker = 'var jsonData = '
    if marker not in html:
        return None
    start = html.index(marker) + len(marker)
    depth = 0
    end = None
    for position in range(start, len(html)):
        char = html[position]
        if char == '[':
            depth += 1
        elif char == ']':
            depth -= 1
            if depth == 0:
                end = position + 1
                break
    if end is None:
        return None
    try:
        return json.loads(_strip_comments(html[start:end]))
    except json.JSONDecodeError:
        return None


def _kind(label):
    if '重要事项' in label or '说明书' in label:
        return 'prospectus'
    return 'clause'


class NipponkoaAdapter:
    key = 'nipponkoa'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return (CatalogEntry('all', '保险产品目录及条款', PAGE, sales_status='在售'),)

    async def read_page(self, query):
        entry = self.list_catalogs()[0]
        if query.entry.key != entry.key:
            raise ValueError('日本兴亚仅支持保险产品目录及条款')
        if query.cursor not in (None, 1):
            raise ValueError('日本兴亚目录树为单页，不存在续页')
        try:
            response = await self.gateway.fetch_page(PAGE)
        except Exception as error:
            return CatalogPage(CatalogSource(PAGE), requested_url=PAGE, failures=(
                CatalogFailure('request_error', str(error) or type(error).__name__,
                               entry_key=entry.key, url=PAGE),))
        source = CatalogSource(response['url'], response['html'], 'html')
        tree = _payload(response['html'])
        if not tree:
            return CatalogPage(source, requested_url=PAGE, failures=(
                CatalogFailure('invalid_response', '日本兴亚未解析到目录树',
                               entry_key=entry.key, url=PAGE),))
        rows, offset = [], 0
        for category in tree:
            category_label = category.get('label') or ''
            children = category.get('children') or []
            grouped = any(child.get('children') for child in children)
            for child in children:
                if grouped:
                    documents = child.get('children') or []
                    if not documents:
                        continue
                    rows.append(self._row(entry, source, child.get('label') or '',
                                          category_label, documents, offset))
                    offset += 1
                else:
                    rows.append(self._row(entry, source, child.get('label') or '',
                                          category_label, [child], offset))
                    offset += 1
        if not rows:
            return CatalogPage(source, requested_url=PAGE, failures=(
                CatalogFailure('invalid_response', '日本兴亚目录树为空',
                               entry_key=entry.key, url=PAGE),))
        return CatalogPage(source, tuple(rows), observed_count=len(rows),
                           requested_url=response['url'],
                           content_type=response.get('contentType'))

    @staticmethod
    def _row(entry, source, name, category, documents, offset):
        materials, seen = [], set()
        for document in documents:
            raw = (document.get('html') or '').strip()
            if not raw:
                continue
            target = urljoin(BASE, raw)
            parts = urlsplit(target)
            valid = parts.scheme in ('http', 'https') and bool(parts.hostname)
            label = document.get('label') or raw.rsplit('/', 1)[-1]
            kind = _kind(label)
            materials.append(Attachment(kind, raw, kind, 'available' if valid else 'invalid',
                                        raw, target if valid else None, label))
            seen.add(kind)
        materials.extend(Attachment(field, 'missing', field, 'missing')
                         for field in REQUIRED_FIELDS if field not in seen)
        key = _digest('|'.join([name, category] + [item.raw or '' for item in materials]))
        return CatalogRow(RowRef(entry.key, key, key), name, source, tuple(materials),
                          entry.sales_status, {'category': category}, row_index=offset,
                          receipt_key=key, sales_status=entry.sales_status)
