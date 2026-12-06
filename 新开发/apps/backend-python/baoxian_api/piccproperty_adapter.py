"""中国人民财产保险股份有限公司（人保财险）官网资料目录适配器。

人保财险的官网是 property.picc.com / property.picc.com.cn（集团站 picc.com 只有
集团信息，历史域名 piccnet.com.cn、e-picc.com.cn 已经下线，请求只返回
「Not Supported」）。产品材料分两个栏目发布：

1. 「公开信息披露 - 专项信息 - 意外险及短期健康险 - 个人人身保险产品在售信息」
   https://property.picc.com.cn/gkxx/zxxx/dqjkx/
   记录带四类材料：条款 01、费率表 04、产品现金价值全表 11、产品说明书 12。

2. 「公开信息披露 - 专项信息 - 意外险及短期健康险 - 产品停售信息」
   https://property.picc.com.cn/gkxx/zxxx/dqjkx/grrxbx_ts
   每条记录只有一份「停售披露文档」（type 14），内容是停售公告，不是条款，
   因此不产出候选，相关产品按「本轮未搜索」上报，不谎报为「确认没有」。

这两个栏目本身都是空壳页面，数据来自同一套 JSON 接口（POST，非 GET）：

    POST /ecenter/synthetical/lifeInsurance/list
         {"pageNo": 1, "pageSize": 10, "stopSellFlag": 0}   # 0 在售、1 停售；服务端每页固定 10 条
    POST /ecenter/synthetical/lifeInsurance/info
         {"clauseCode": "060297", "type": "01"}

`info` 返回的 `data.clauseContent` 就是材料正文——Word 导出的 HTML（含 base64 图片），
官网并不提供 PDF 原件，也没有任何 GET 下载地址。因此候选里带的是内联正文
（`inlineBody` / `inlineContentType`），由入库流程直接落库，不走 PDF 下载。

人保财险还有两个栏目未纳入本适配器：
- 「基本信息 - 产品基本信息」(/gkxx/jbxx/cpxx)：覆盖全部 25 个险类（数万个险种）的
  条款正文，同样只有 HTML，且单个条款正文可达 2MB 以上，按产品逐个拉取成本高；
- 「专项信息 - 交强险」(/gkxx/zxxx/jqx)：是交强险监管报备 PDF，不按产品编号归档。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import json
from urllib.parse import quote

from .company_adapter import normalize_text

BASE = 'https://property.picc.com.cn'
LIST_API = BASE + '/ecenter/synthetical/lifeInsurance/list'
INFO_API = BASE + '/ecenter/synthetical/lifeInsurance/info'
ON_SALE_PAGE = BASE + '/gkxx/zxxx/dqjkx/'
STOPPED_PAGE = BASE + '/gkxx/zxxx/dqjkx/grrxbx_ts'
PAGE_SIZE = 10
MAX_PAGES = 120
COMPANY_PREFIXES = ('中国人民财产保险股份有限公司', '中国人民保险公司', '人保财险')
# fileList[].type -> 系统资料类型；type 14 是停售公告，刻意不映射。
DOCUMENTS = {
    '01': ('clause', '条款'),
    '04': ('rate_table', '费率表'),
    '11': ('cash_value_table', '产品现金价值全表'),
    '12': ('prospectus', '产品说明书'),
}
ANNOUNCEMENT_TYPE = '14'


def _strip_company(name):
    value = name.strip()
    for prefix in COMPANY_PREFIXES:
        if value.startswith(prefix):
            return value[len(prefix):].strip()
    return value


def _name_keys(name):
    """产品名比对键：去公司前缀、去尾部「条款」、规范化。"""
    if not isinstance(name, str) or not name.strip():
        return set()
    keys = set()
    for value in (name, _strip_company(name)):
        normalized = normalize_text(value)
        if normalized:
            keys.add(normalized)
            if normalized.endswith('条款'):
                keys.add(normalized[:-2])
    return keys


def _document_kinds(row):
    kinds = []
    for entry in row.get('fileList') or []:
        if not isinstance(entry, dict):
            continue
        mapped = DOCUMENTS.get(str(entry.get('type') or '').strip())
        if mapped and mapped[0] not in [kind for kind, _ in kinds]:
            kinds.append(mapped)
    return kinds


def _safe_filename(name, label, clause_code):
    cleaned = ''.join(char for char in _strip_company(name) if char not in '\\/:*?"<>|').strip()
    return f'{cleaned or clause_code}-{label}.html'


class PiccPropertyAdapter:
    key = 'piccproperty'

    def __init__(self, gateway):
        self.gateway = gateway

    async def _post(self, url, payload, page_url):
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        page = await self.gateway.fetch_page(url, {
            'method': 'POST',
            'body': body,
            'headers': {'content-type': 'application/json', 'origin': BASE,
                        'referer': page_url, 'accept': 'application/json, text/plain, */*'},
        })
        try:
            data = json.loads(page['html'])
        except ValueError as error:
            raise ValueError(f'响应不是 JSON：{error}') from error
        if not isinstance(data, dict):
            raise ValueError('响应不是对象')
        if data.get('code') != 'SUC_0001':
            raise ValueError(f"接口返回 {data.get('code')}：{data.get('msg')}")
        return data.get('data') or {}, page['url']

    async def _list_rows(self, status_products, page_url, failures):
        """翻页读取在售目录；任何一页失败都记失败并把该状态组的产品交回给调用方。"""
        status_ids = [product['id'] for product in status_products]
        rows, pages = [], []
        total = None
        number = 1
        while number <= MAX_PAGES:
            payload = {'pageNo': number, 'pageSize': PAGE_SIZE, 'stopSellFlag': 0}
            try:
                data, url = await self._post(LIST_API, payload, page_url)
            except Exception as error:
                failures.append({'url': LIST_API, 'message': f'人保财险在售目录第 {number} 页读取失败：{error}',
                                 'productIds': status_ids})
                return rows, pages, False
            if number == 1:
                pages.append(url)
            page_rows = data.get('list')
            if not isinstance(page_rows, list):
                failures.append({'url': LIST_API, 'message': f'人保财险在售目录第 {number} 页缺少 list 字段',
                                 'productIds': status_ids})
                return rows, pages, False
            rows.extend(row for row in page_rows if isinstance(row, dict))
            try:
                total = int(data.get('total'))
            except (TypeError, ValueError):
                total = None
            if not page_rows:
                break
            if total is not None and len(rows) >= total:
                break
            number += 1
        if total is not None and len(rows) < total:
            failures.append({'url': LIST_API,
                             'message': f'人保财险在售目录共 {total} 条，只读到 {len(rows)} 条（已达单轮页数上限 {MAX_PAGES}）',
                             'productIds': status_ids})
            return rows, pages, False
        return rows, pages, True

    async def discover_documents(self, company, products):
        candidates, searched_pages, failures, notes = [], [], [], []
        searched_statuses, searched_ids, found = [], set(), set()
        seen = set()

        on_sale = [product for product in products if product.get('salesStatus') == 'on_sale']
        stopped = [product for product in products if product.get('salesStatus') in ('stopped', 'off_sale', 'disabled')]

        if on_sale:
            on_sale_ids = [product['id'] for product in on_sale]
            rows, pages, complete = await self._list_rows(on_sale, ON_SALE_PAGE, failures)
            searched_pages.extend(pages)
            if complete or rows:
                searched_statuses.append('在售')
                searched_ids.update(on_sale_ids)
            product_index = {}
            for product in on_sale:
                for key in _name_keys(product['name']):
                    product_index.setdefault(key, []).append(product)
            for row in rows:
                matched = []
                for key in _name_keys(row.get('clauseCName')):
                    for product in product_index.get(key, []):
                        if product not in matched:
                            matched.append(product)
                if not matched:
                    continue
                ids = [product['id'] for product in matched]
                kinds = _document_kinds(row)
                if not kinds:
                    if any(str(entry.get('type')) == ANNOUNCEMENT_TYPE for entry in row.get('fileList') or []
                           if isinstance(entry, dict)):
                        notes.append({'productIds': ids,
                                      'message': '在售目录该条记录只提供停售公告，未提供条款类材料'})
                    continue
                for kind, label in kinds:
                    # 同一产品（组）+ 同一资料类型只取第一条命中记录，同名多版本不在一轮里互相顶替。
                    dedupe = (kind, tuple(ids))
                    if dedupe in seen:
                        continue
                    seen.add(dedupe)
                    document_type = next(code for code, mapped in DOCUMENTS.items() if mapped[0] == kind)
                    payload = {'clauseCode': row.get('clauseCode'), 'type': document_type}
                    try:
                        data, _ = await self._post(INFO_API, payload, ON_SALE_PAGE)
                    except Exception as error:
                        failures.append({'url': INFO_API,
                                         'message': f"人保财险{label}正文读取失败（{row.get('clauseCode')}）：{error}",
                                         'productIds': ids})
                        continue
                    content = data.get('clauseContent')
                    if not isinstance(content, str) or not content.strip():
                        failures.append({'url': INFO_API,
                                         'message': f"人保财险{label}正文为空（{row.get('clauseCode')}）",
                                         'productIds': ids})
                        continue
                    source_text = f"{row.get('clauseCName')}（人保财险在售，{label}"
                    if row.get('registerNo'):
                        source_text += f"，注册号 {row['registerNo']}"
                    source_text += '）'
                    found.update(ids)
                    candidates.append({
                        'productIds': ids,
                        'type': kind,
                        'title': f"{_strip_company(row.get('clauseCName') or '')} {label}".strip(),
                        'downloadUrl': f"{INFO_API}?clauseCode={quote(str(row.get('clauseCode') or ''))}&type={document_type}",
                        'sourcePageUrl': ON_SALE_PAGE,
                        'snapshotKind': 'api_response',
                        'sourceText': source_text,
                        'snapshotHtml': '<pre>' + _escape(json.dumps(row, ensure_ascii=False, indent=2)) + '</pre>',
                        'filename': _safe_filename(row.get('clauseCName') or '', label, row.get('clauseCode') or ''),
                        'inlineBody': content,
                        'inlineContentType': 'text/html; charset=utf-8',
                    })

        if stopped:
            notes.append({'productIds': [product['id'] for product in stopped],
                          'message': '人保财险停售目录只发布停售公告（type 14），未提供条款/费率表/说明书/现金价值表'})

        failure_ids = {product_id for failure in failures for product_id in failure.get('productIds') or []}
        unsearched = [product['id'] for product in products
                      if product['id'] not in searched_ids]
        return {
            'candidates': candidates,
            'searchedPages': searched_pages,
            'searchedSalesStatuses': searched_statuses,
            'searchedProductIds': [product['id'] for product in products if product['id'] in searched_ids],
            'notFoundProductIds': [product['id'] for product in products
                                   if product['id'] in searched_ids
                                   and product['id'] not in found
                                   and product['id'] not in failure_ids],
            'unsearchedProductIds': unsearched,
            'pageFailures': failures,
            'notes': notes,
        }


def _escape(value):
    return (value.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;'))
