"""中国大地财产保险股份有限公司（大地财险）官网资料目录适配器。

「公开信息披露 - 基本信息 - 产品基本信息」的入口
https://www.ccic-net.com.cn/gkxxpl/jbxx/cpjbxx/ 只是一个 meta refresh 跳板，
真正的目录页是 /cpxx/p/product.html。目录页本身是空壳（正文只有「正在加载数据...」），
数据来自一套纯静态 JSON（`product-info-api.js` 里 DATA_SOURCE = 'json'）：

    /cpxx/data/product-index.json          13 个险类的清单
                                           每条给出 {name, file, total, counts}
    /cpxx/data/products/<file>.json        该险类的全部产品条目

条目字段：

    title       产品全名（含「中国大地财产保险股份有限公司」前缀和「条款」后缀）
    category    产品分级 P1/P2/P3
    status      在售中 / 已停用（statusGroup 同义）
    termUrl     条款 PDF，如 ../t/67061.pdf
    bookletUrl  产品说明书 PDF，如 ../s/67752.pdf

合计 1494 条（车辆险 6、企业财产险 39、家庭财产险 60、货物运输险 17、船舶险 15、
农业保险 687、特殊风险 12、意外险与短期健康险 507、信用险 11、保证险 19、
工程险 7、责任险 71、其他 43）。全部是 PDF，路径相对于 data/products/ 目录解析。

只有这两个资料位：没有单独发布费率表、现金价值表。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import json
import re
from urllib.parse import urljoin

from .group_shared import BROWSER_HEADERS, build_index, match_indexed

BASE = 'https://www.ccic-net.com.cn'
INDEX_URL = BASE + '/cpxx/data/product-index.json'
CATALOG_PAGE = BASE + '/cpxx/p/product.html'
# 资料位 -> 系统资料类型。站方字段名比标题可靠，不靠 detect_type 猜。
DOCUMENT_FIELDS = (('termUrl', 'clause', '条款'), ('bookletUrl', 'prospectus', '产品说明书'))
COMPANY_PREFIXES = ('中国大地财产保险股份有限公司', '中国大地保险', '大地财险')


def _strip_company(name):
    value = (name or '').strip()
    for prefix in COMPANY_PREFIXES:
        if value.startswith(prefix):
            return value[len(prefix):].strip()
    return value


def _load_json(payload, what):
    """接受原始文本或已解析的 dict，统一返回 dict。"""
    if isinstance(payload, dict):
        return payload
    try:
        data = json.loads(payload)
    except (TypeError, ValueError) as error:
        raise ValueError(f'{what}不是合法 JSON：{error}') from error
    if not isinstance(data, dict):
        raise ValueError(f'{what}不是对象')
    return data


def parse_index(payload):
    """解析险类清单，返回 [{name, file, total}]。"""
    data = _load_json(payload, '大地产品索引')
    types = data.get('types')
    if not isinstance(types, list):
        raise ValueError('大地产品索引缺少 types 字段')
    rows = []
    for entry in types:
        if not isinstance(entry, dict):
            continue
        name = (entry.get('name') or '').strip()
        file = (entry.get('file') or '').strip()
        if not name or not file:
            continue
        try:
            total = int(entry.get('total') or 0)
        except (TypeError, ValueError):
            total = 0
        rows.append({'name': name, 'file': file, 'total': total})
    return rows


def parse_items(payload):
    """解析一个险类的产品条目，返回原始 dict 列表。"""
    data = _load_json(payload, '大地产品条目')
    items = data.get('items')
    if not isinstance(items, list):
        raise ValueError('大地产品条目缺少 items 字段')
    return [item for item in items if isinstance(item, dict)]


def documents_of(item, page_url=CATALOG_PAGE):
    """把一条目录记录拆成 [(kind, url, label)]。

    termUrl/bookletUrl 是相对「目录页」写的（../t/67061.pdf → /cpxx/t/67061.pdf），
    不是相对 JSON 文件。按 JSON 地址解析会得到 /cpxx/data/t/... 的 404 地址。
    """
    documents = []
    for field, kind, label in DOCUMENT_FIELDS:
        href = (item.get(field) or '').strip()
        if not href:
            continue
        url = urljoin(page_url, href)
        if not url.lower().split('?')[0].endswith('.pdf'):
            continue
        documents.append((kind, url, label))
    return documents


def title_of(item):
    name = _strip_company(item.get('title'))
    if not name:
        return ''
    # 目录标题基本都是「xx保险条款」「xx保险示范条款（2020版）」，而系统产品名里没有
    # 「条款」二字，且它经常夹在中间（示范条款（2020版）），只去尾部会匹配不上。
    if '条款' in name:
        name = name.replace('条款', '')
    return re.sub(r'\s+', ' ', name).strip()


class DadiPropertyAdapter:
    key = 'dadi_property'

    def __init__(self, gateway):
        self.gateway = gateway

    async def _fetch_json(self, url, what):
        page = await self.gateway.fetch_page(url, {'headers': BROWSER_HEADERS, 'render': 'never'})
        return _load_json(page['html'], what), page['url']

    async def discover_documents(self, company, products):
        candidates, searched, failures = [], [], []
        found, seen = set(), set()
        index = build_index(products)
        all_ids = [product['id'] for product in products]

        try:
            payload, index_url = await self._fetch_json(INDEX_URL, '大地产品索引')
            rows = parse_index(payload)
        except Exception as error:
            failures.append({'url': INDEX_URL, 'message': f'大地产品索引读取失败：{error}',
                             'productIds': all_ids})
            return {
                'candidates': [], 'searchedPages': [], 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids, 'pageFailures': failures,
            }

        searched.append(CATALOG_PAGE)
        if index_url != CATALOG_PAGE:
            searched.append(index_url)
        broken = []
        for row in rows:
            list_url = urljoin(index_url, row['file'])
            try:
                payload, list_url = await self._fetch_json(list_url, f"大地{row['name']}目录")
                items = parse_items(payload)
            except Exception as error:
                broken.append(row['name'])
                failures.append({'url': list_url,
                                 'message': f"大地{row['name']}目录读取失败：{error}",
                                 'productIds': all_ids})
                continue
            if row['total'] and len(items) != row['total']:
                failures.append({'url': list_url,
                                 'message': f"大地{row['name']}目录声明 {row['total']} 条，实际解析出 {len(items)} 条",
                                 'productIds': all_ids})
            for item in items:
                title = title_of(item)
                if not title:
                    continue
                matched = match_indexed(title, index)
                if not matched:
                    continue
                ids = [product['id'] for product in matched]
                documents = documents_of(item)
                if not documents:
                    continue
                found.update(ids)
                grade = (item.get('category') or '').strip()
                status = (item.get('status') or '').strip()
                source_text = '，'.join(part for part in (row['name'], grade, status) if part)
                for kind, url, label in documents:
                    dedupe = (url, kind, tuple(ids))
                    if dedupe in seen:
                        continue
                    seen.add(dedupe)
                    candidates.append({
                        'productIds': ids,
                        'type': kind,
                        'title': f'{title} {label}'.strip(),
                        'downloadUrl': url,
                        'sourcePageUrl': CATALOG_PAGE,
                        'sourceText': f'{title}（大地财险，{source_text}）',
                        'snapshotHtml': '<pre>' + _escape(json.dumps(item, ensure_ascii=False, indent=2)) + '</pre>',
                    })

        # 有一类目录没读全，就不能说「其余产品官网确实没有」——整批按未搜索上报。
        if broken:
            unsearched = all_ids
            not_found = []
        else:
            unsearched = []
            not_found = [product['id'] for product in products if product['id'] not in found]
        return {
            'candidates': candidates,
            'searchedPages': searched,
            'searchedSalesStatuses': ['在售', '停售'],
            'searchedProductIds': [] if broken else all_ids,
            'notFoundProductIds': not_found,
            'unsearchedProductIds': unsearched,
            'pageFailures': failures,
        }


def _escape(value):
    return value.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
