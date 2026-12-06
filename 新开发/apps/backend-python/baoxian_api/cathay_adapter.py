"""国泰财产保险有限责任公司官网资料目录适配器。

「公开信息披露」`https://www.cathay-ins.com.cn/information` 是 Next.js 页面，正文
**服务端渲染**在 `__NEXT_DATA__` 里，目录树也一起下发：

    props.pageProps.sidebar -> 116 基本信息 / 119 专项信息 / 120 重大事项 …
      160 产品基本信息
        161 企业财产险 -> 192 在售主险 / 199 在售附加险 / 230 停售
        162 责任险   -> 177 / 188 / 220
        … 共 14 个险类

`fileType == '4'` 的叶子就是可翻页的列表，每页 10 条（`pageSize` 固定，传 `pageSize=`
参数无效），翻页只要改查询串：

    GET /information?id=192&page=2&keyWord=
    -> __NEXT_DATA__.props.pageProps.content
         .list[] = {title, file_path}
         .page = {totalRecords, current, pageSize}

实测 39 个叶子、3450 条记录，`file_path` 全部落在
`cathay-website.cn-hangzhou-finance.oss.aliyuncs.com/production/information/*.pdf`，
就是条款本体（抽样打开首页文本：「…财产综合险（2026 版）条款 / C0001333061202512…」）。

三个坑：

1. 列表标题**不带**「条款」二字（`国泰产险山东省（不含青岛地区）财产综合险（2026版）`），
   类型不能靠标题后缀判断；这一站只披露条款，没有费率表 / 说明书位，统一按 clause 收。
2. 销售状态在**节点名**里（在售主险 / 在售附加险 / 停售），不在行里，必须把叶子名带下来。
3. 每页只有 10 条，3450 条要 345 次请求，所以 `MAX_PAGES` 按单个叶子设上限并允许分页
   中途失败——失败就整批记 unsearched，不冒充全量。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import json
import re

from .group_shared import BROWSER_HEADERS, build_index, match_indexed

BASE = 'https://www.cathay-ins.com.cn'
ENTRY = BASE + '/information'
PAGE = ENTRY + '?id={node}&page={page}&keyWord='
PAGE_SIZE = 10
MAX_PAGES = 60
PRODUCT_ROOT = '产品基本信息'

HEADERS = dict(BROWSER_HEADERS, **{'referer': ENTRY})


def next_data(html):
    match = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not match:
        raise ValueError('国泰官网页面缺少 __NEXT_DATA__')
    try:
        return json.loads(match.group(1))
    except ValueError as error:
        raise ValueError(f'国泰官网 __NEXT_DATA__ 不是合法 JSON：{error}') from error


def sidebar(html):
    return ((next_data(html).get('props') or {}).get('pageProps') or {}).get('sidebar')


def product_leaves(sidebar_nodes):
    """在产品基本信息子树里找 fileType=4 的叶子，返回 [(节点 id, 险类, 状态)]。"""
    root = _find(sidebar_nodes, PRODUCT_ROOT)
    if root is None:
        raise ValueError('国泰官网披露目录里没有「产品基本信息」')

    leaves = []

    def walk(node, category):
        for child in _nodes(node.get('son_array')):
            name = (child.get('name') or '').strip()
            if str(child.get('fileType')) == '4' and str(child.get('id') or '').isdigit():
                status = '停售' if '停售' in name else '在售'
                leaves.append((str(child['id']), category or name, status))
            else:
                walk(child, category or name)

    walk(root, '')
    return leaves


def _find(nodes, name):
    """目录树是按「父节点 → son_array」嵌着的（产品基本信息在基本信息下面），要递归找。"""
    for node in _nodes(nodes):
        if (node.get('name') or '').strip() == name:
            return node
        found = _find(node.get('son_array'), name)
        if found is not None:
            return found
    return None


def _nodes(nodes):
    if isinstance(nodes, dict):
        return list(nodes.values())
    return [node for node in nodes or [] if isinstance(node, dict)]


def page_content(html):
    """返回 (totalRecords, rows)。"""
    payload = ((next_data(html).get('props') or {}).get('pageProps') or {}).get('content') or {}
    page = payload.get('page') or {}
    try:
        total = int(page.get('totalRecords') or 0)
    except (TypeError, ValueError):
        total = 0
    rows = [row for row in payload.get('list') or [] if isinstance(row, dict)]
    return total, rows


def doc_kind(title):
    if '费率表' in title:
        return 'rate_table'
    if '说明书' in title:
        return 'prospectus'
    return 'clause'


class CathayPropertyAdapter:
    key = 'cathay'

    def __init__(self, gateway):
        self.gateway = gateway

    async def _page(self, node, page_number):
        response = await self.gateway.fetch_page(PAGE.format(node=node, page=page_number),
                                                 {'headers': HEADERS, 'render': 'never'})
        return page_content(response['html'])

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        try:
            seed = await self.gateway.fetch_page(ENTRY, {'headers': HEADERS, 'render': 'never'})
            leaves = product_leaves(sidebar(seed['html']))
        except Exception as error:
            return {
                'candidates': [], 'searchedPages': [ENTRY], 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': [{'url': ENTRY, 'productIds': all_ids,
                                  'message': f'国泰官网披露目录读取失败：{error}'}],
            }

        rows, searched, failures = [], [ENTRY], []
        statuses = []
        broken = False
        for node, category, status in leaves:
            if status not in statuses:
                statuses.append(status)
            try:
                total, first = await self._page(node, 1)
            except Exception as error:
                failures.append({'url': PAGE.format(node=node, page=1), 'productIds': all_ids,
                                 'message': f'国泰「{category}/{status}」列表读取失败：{error}'})
                broken = True
                continue
            rows.extend((row, category, status) for row in first)
            pages = min((total + PAGE_SIZE - 1) // PAGE_SIZE or 1, MAX_PAGES)
            if total > MAX_PAGES * PAGE_SIZE:
                failures.append({'url': PAGE.format(node=node, page=1), 'productIds': all_ids,
                                 'message': f'国泰「{category}/{status}」声明 {total} 条，已按 {MAX_PAGES} 页截断'})
                broken = True
            for page_number in range(2, pages + 1):
                try:
                    _, more = await self._page(node, page_number)
                except Exception as error:
                    failures.append({'url': PAGE.format(node=node, page=page_number),
                                     'productIds': all_ids,
                                     'message': f'国泰「{category}/{status}」第 {page_number} 页读取失败：{error}'})
                    broken = True
                    break
                rows.extend((row, category, status) for row in more)
            searched.append(PAGE.format(node=node, page=1))

        if not rows:
            return {
                'candidates': [], 'searchedPages': searched, 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': failures or [{'url': ENTRY, 'productIds': all_ids,
                                              'message': '国泰产品基本信息列表为空'}],
            }

        index = build_index(products)
        candidates, found, seen = [], set(), set()
        for row, category, status in rows:
            title = (row.get('title') or '').strip()
            url = (row.get('file_path') or '').strip()
            if not title or not url.lower().split('?')[0].endswith('.pdf'):
                continue
            matched = match_indexed(title, index) if products else []
            if products and not matched:
                continue
            ids = [product['id'] for product in matched]
            kind = doc_kind(title)
            dedupe = (url, kind, tuple(ids))
            if dedupe in seen:
                continue
            seen.add(dedupe)
            found.update(ids)
            candidates.append({
                'productIds': ids,
                'type': kind,
                'title': title,
                'downloadUrl': url,
                'sourcePageUrl': ENTRY,
                'sourceText': f'{title}（国泰产险，{category}，{status}）',
                'snapshotKind': 'api_response',
                'snapshotHtml': '<pre>' + json.dumps(
                    {'title': title, 'category': category, 'status': status},
                    ensure_ascii=False) + '</pre>',
            })

        unsearched = all_ids if broken else []
        return {
            'candidates': candidates,
            'searchedPages': searched,
            'searchedSalesStatuses': statuses,
            'searchedProductIds': [] if unsearched else all_ids,
            'notFoundProductIds': [] if unsearched else
                                  [product['id'] for product in products if product['id'] not in found],
            'unsearchedProductIds': unsearched,
            'pageFailures': failures,
        }
