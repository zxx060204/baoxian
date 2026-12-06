"""招商信诺人寿保险有限公司官网资料目录适配器。

「信息披露 - 基本信息 - 在售/停售保险产品目录及条款」两页都是空壳，列表走同一个接口：

    POST /projects/api/index.php?m=WbProductClause&c=getClauseList
         type=1 在售，type=2 停售；page 从 1 开始；keyWords 留空
         -> {"code":200,"data":{"total":5,"currentPage":1,"list":[...]}}

`total` 是页数而不是条数，每页固定 25 条（末页可能不满）。单条记录只有三个字段：

    lid      内部编号
    lname    产品全名（含「招商信诺」前缀）
    tkInfo   「2026-11-24 00:00:00|/sc/doc/tiaokuan/xxx.pdf」，竖线后是条款 PDF

只发条款一种资料，没有费率表、说明书、现金价值表。实测在售 5 页 113 条、停售 31 页约
760 条，合计约 870 条。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import json
from urllib.parse import urljoin

from .company_adapter import detect_type
from .group_shared import BROWSER_HEADERS, build_index, match_indexed

BASE = 'https://www.cignacmb.com'
API = BASE + '/projects/api/index.php?m=WbProductClause&c=getClauseList'
PAGE = BASE + '/xinxi/jibenxinxi/chanpin/?type=1'
COMPANY_PREFIXES = ('招商信诺人寿保险有限公司', '招商信诺人寿', '招商信诺')
PAGE_SIZE = 25
MAX_PAGES = 60
STATUS_TYPES = ((1, '在售'), (2, '停售'))


def product_name(value):
    name = (value or '').strip()
    for prefix in COMPANY_PREFIXES:
        if name.startswith(prefix):
            return name[len(prefix):].strip(' -—')
    return name


def clause_url(info):
    """tkInfo 是「日期|路径」，只取竖线后的路径；没有竖线时整串当路径。"""
    text = (info or '').strip()
    path = text.split('|')[-1].strip()
    if not path.lower().split('?')[0].endswith('.pdf'):
        return ''
    return urljoin(BASE + '/', path)


def parse_page(text):
    """解析一页接口响应，返回 (total_pages, [{name, url, date}])。"""
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as error:
        raise ValueError(f'招商信诺条款接口不是合法 JSON：{error}') from error
    if not isinstance(data, dict):
        raise ValueError('招商信诺条款接口返回的不是对象')
    if data.get('code') not in (200, '200'):
        raise ValueError(f"招商信诺条款接口返回 {data.get('code')}：{data.get('message')}")
    payload = data.get('data') or {}
    try:
        total = int(payload.get('total') or 0)
    except (TypeError, ValueError):
        total = 0
    rows = []
    for item in payload.get('list') or []:
        if not isinstance(item, dict):
            continue
        name = product_name(item.get('lname'))
        url = clause_url(item.get('tkInfo'))
        if not name or not url:
            continue
        rows.append({'name': name, 'url': url,
                     'date': (item.get('tkInfo') or '').split('|')[0].strip()[:10]})
    return total, rows


class CinacmbAdapter:
    key = 'cinacmb'

    def __init__(self, gateway):
        self.gateway = gateway

    async def _fetch(self, type_code, page_number):
        payload = f'type={type_code}&page={page_number}&keyWords='
        response = await self.gateway.fetch_page(API, {
            'method': 'POST',
            'body': payload.encode('utf-8'),
            'headers': {**BROWSER_HEADERS, 'content-type': 'application/x-www-form-urlencoded',
                        'referer': PAGE, 'x-requested-with': 'XMLHttpRequest'},
            'render': 'never',
        })
        return response['html']

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        index = build_index(products)
        candidates, seen, found = [], set(), set()
        searched, failures, statuses = [PAGE], [], []
        broken = False

        for type_code, status in STATUS_TYPES:
            try:
                total, rows = parse_page(await self._fetch(type_code, 1))
            except Exception as error:
                failures.append({'url': API, 'productIds': all_ids,
                                 'message': f'招商信诺{status}产品目录第 1 页读取失败：{error}'})
                broken = True
                continue
            statuses.append(status)
            pages = min(total, MAX_PAGES)
            if total > MAX_PAGES:
                failures.append({'url': API, 'productIds': all_ids,
                                 'message': f'招商信诺{status}目录声明 {total} 页，已按 {MAX_PAGES} 页截断'})
                broken = True
            for page_number in range(2, pages + 1):
                try:
                    _, more = parse_page(await self._fetch(type_code, page_number))
                except Exception as error:
                    failures.append({'url': API, 'productIds': all_ids,
                                     'message': f'招商信诺{status}目录第 {page_number} 页读取失败：{error}'})
                    broken = True
                    continue
                rows.extend(more)

            for row in rows:
                matched = match_indexed(row['name'], index)
                if not matched:
                    continue
                ids = [product['id'] for product in matched]
                found.update(ids)
                dedupe = (row['url'], tuple(ids))
                if dedupe in seen:
                    continue
                seen.add(dedupe)
                kind = detect_type('条款') or 'clause'
                candidates.append({
                    'productIds': ids,
                    'type': kind,
                    'title': f"{row['name']} 条款",
                    'downloadUrl': row['url'],
                    'sourcePageUrl': PAGE,
                    'sourceText': f"{row['name']}（招商信诺，{status}，{row['date']}）",
                    'snapshotKind': 'api_response',
                    'snapshotHtml': f'<pre>{json.dumps({"lname": row["name"], "tkInfo": row["url"]}, ensure_ascii=False)}</pre>',
                })

        if broken:
            unsearched, not_found = all_ids, []
        else:
            unsearched = []
            not_found = [product['id'] for product in products if product['id'] not in found]
        return {
            'candidates': candidates,
            'searchedPages': searched,
            'searchedSalesStatuses': statuses,
            'searchedProductIds': [] if broken else all_ids,
            'notFoundProductIds': not_found,
            'unsearchedProductIds': unsearched,
            'pageFailures': failures,
        }
