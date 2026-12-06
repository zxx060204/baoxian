"""华安财产保险股份有限公司（华安财险）官网资料目录适配器。

「保险条款查询 / 产品大全」页面
    https://www.sinosafe.com.cn/shop/product/index/
第一屏 HTML 只有筛选器和「加载中...」，产品表由前端模板渲染，数据来自两个 JSON 接口：

    GET  /pup/cmscenter/product/webQueryProNames
         -> 险类清单 [{proCode: "01", proType: "企财险"}, ...]（17 类）
    POST /pup/cmscenter/product/webQueryProductList   Content-Type: application/json
         {"keyWord": "", "pageNow": 1, "pageSize": 10, "proCode": "", "status": ""}
         -> {"data": {"pageCount": 396, "proClauses": [...]}}

`pageCount` 是页数（不是条数），每页 10 条，一页到底约 3960 条产品。单条记录：

    clauseCode   条款编码（ZQ12-9146）
    clauseName   产品全名（含「华安财产保险股份有限公司」前缀）
    version      版本号，取文件时必须带上
    status       "1" 在售 / "2"（停售，站方前端另有停售时间字段）
    recordNo     注册/备案/审批号
    isView / isRateFileView / isInstructionsView   "1" 表示该资料可查

三类资料的地址都是网关跳转（302 到阿里云 OSS 签名地址，签名有有效期）：

    /pup/cmscenter/product/webGetClauseUrl?clauseCode=<code>&version=<v>          条款
    /pup/cmscenter/product/webGetRateFileUrl?clauseCode=<code>&version=<v>        费率表
    /pup/cmscenter/product/webGetInstructionsFileUrl?clauseCode=<code>&version=<v> 产品说明书

候选里存的是网关地址而不是 OSS 签名地址：签名一小时后失效，存下来第二天重试全是 403；
入库侧下载时跟随 302 即可拿到 PDF。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import json

from .group_shared import BROWSER_HEADERS, build_index, match_indexed

BASE = 'https://www.sinosafe.com.cn'
LIST_API = BASE + '/pup/cmscenter/product/webQueryProductList'
PAGE = BASE + '/shop/product/index/'
PAGE_SIZE = 10
MAX_PAGES = 450
COMPANY_PREFIXES = ('华安财产保险股份有限公司', '华安财险')
# (可查标记字段, 网关路径, 系统资料类型, 名称)
DOCUMENTS = (
    ('isView', '/pup/cmscenter/product/webGetClauseUrl', 'clause', '条款'),
    ('isRateFileView', '/pup/cmscenter/product/webGetRateFileUrl', 'rate_table', '费率表'),
    ('isInstructionsView', '/pup/cmscenter/product/webGetInstructionsFileUrl', 'prospectus', '产品说明书'),
)


def _strip_company(name):
    value = (name or '').strip()
    for prefix in COMPANY_PREFIXES:
        if value.startswith(prefix):
            return value[len(prefix):].strip()
    return value


def title_of(clause):
    name = _strip_company(clause.get('clauseName'))
    if name.endswith('条款'):
        name = name[:-2]
    return name.strip()


def parse_list(payload):
    """解析一页列表，返回 (pageCount, [clause, ...])。"""
    if not isinstance(payload, dict):
        raise ValueError('华安产品列表响应不是对象')
    if payload.get('errCode') not in (0, '0'):
        raise ValueError(f"华安产品列表返回 {payload.get('errCode')}：{payload.get('errMsg')}")
    data = payload.get('data') or {}
    if not isinstance(data, dict):
        raise ValueError('华安产品列表缺少 data 字段')
    rows = [row for row in data.get('proClauses') or [] if isinstance(row, dict)]
    try:
        page_count = int(data.get('pageCount') or 0)
    except (TypeError, ValueError):
        page_count = 0
    return page_count, rows


def document_urls(clause):
    """按可查标记拼出资料地址，返回 [(kind, url, label)]。"""
    code = str(clause.get('clauseCode') or '').strip()
    if not code:
        return []
    version = str(clause.get('version') or '').strip() or '1'
    documents = []
    for flag, path, kind, label in DOCUMENTS:
        if str(clause.get(flag) or '').strip() != '1':
            continue
        documents.append((kind, f'{BASE}{path}?clauseCode={code}&version={version}', label))
    return documents


class SinosafePropertyAdapter:
    key = 'sinosafe_property'

    def __init__(self, gateway):
        self.gateway = gateway

    async def _fetch_list(self, page_number, query):
        payload = {'keyWord': '', 'pageNow': page_number, 'pageSize': PAGE_SIZE}
        payload.update(query)
        page = await self.gateway.fetch_page(LIST_API, {
            'method': 'POST',
            'body': json.dumps(payload, ensure_ascii=False).encode('utf-8'),
            'headers': {**BROWSER_HEADERS, 'content-type': 'application/json',
                        'referer': PAGE, 'x-requested-with': 'XMLHttpRequest'},
            'render': 'never',
        })
        return page

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        failures, searched = [], []
        rows, page_count, number = [], 0, 1
        while number <= MAX_PAGES:
            try:
                page = await self._fetch_list(number, {'proCode': '', 'status': ''})
                page_count, page_rows = parse_list(_json_of(page))
            except Exception as error:
                failures.append({'url': LIST_API,
                                 'message': f'华安产品目录第 {number} 页读取失败：{error}',
                                 'productIds': all_ids})
                return {
                    'candidates': [], 'searchedPages': searched, 'searchedSalesStatuses': [],
                    'searchedProductIds': [], 'notFoundProductIds': [],
                    'unsearchedProductIds': all_ids, 'pageFailures': failures,
                }
            if number == 1 and page['url']:
                searched.append(page['url'])
            rows.extend(page_rows)
            if not page_rows or (page_count and number >= page_count):
                break
            number += 1
        if page_count and number < page_count:
            failures.append({'url': LIST_API,
                             'message': f'华安产品目录共 {page_count} 页，只读到第 {number} 页（已达单轮页数上限 {MAX_PAGES}）',
                             'productIds': all_ids})
            return {
                'candidates': [], 'searchedPages': searched, 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids, 'pageFailures': failures,
            }

        if not rows:
            failures.append({'url': LIST_API, 'message': '华安产品目录未返回任何产品',
                             'productIds': all_ids})
            return {
                'candidates': [], 'searchedPages': searched, 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids, 'pageFailures': failures,
            }

        index = build_index(products)
        candidates, found, seen = [], set(), set()
        for clause in rows:
            title = title_of(clause)
            if not title:
                continue
            matched = match_indexed(title, index)
            if not matched:
                continue
            ids = [product['id'] for product in matched]
            documents = document_urls(clause)
            if not documents:
                continue
            found.update(ids)
            status = '在售' if str(clause.get('status') or '') == '1' else '停售'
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
                    'sourcePageUrl': PAGE,
                    'sourceText': f'{clause.get("clauseName")}（华安财险，{status}'
                                  + (f'，{clause.get("recordNo")}' if clause.get('recordNo') else '') + '）',
                    'snapshotHtml': '<pre>' + _escape(_dumps(clause)) + '</pre>',
                })

        return {
            'candidates': candidates,
            'searchedPages': searched,
            'searchedSalesStatuses': ['在售', '停售'],
            'searchedProductIds': all_ids,
            'notFoundProductIds': [product['id'] for product in products if product['id'] not in found],
            'unsearchedProductIds': [],
            'pageFailures': failures,
        }


def _json_of(page):
    try:
        return json.loads(page['html'])
    except ValueError as error:
        raise ValueError(f'响应不是 JSON：{error}') from error


def _dumps(value):
    return json.dumps(value, ensure_ascii=False, indent=2)


def _escape(value):
    return value.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
