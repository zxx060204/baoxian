"""浙商财产保险股份有限公司官网资料目录适配器。

「信息披露 - 产品基本信息」页

    https://www.zsins.com/webDoc/information/infolist.html?id=cpjyxx

是 jQuery 页面，正文全部由两个 POST 接口注入（不带 `X-Requested-With` 也返回 JSON，
但页面自己会带，我们照样带）：

    POST /service/getDir   body dir=cpjyxx
      -> {"code": 0, "data": {"subMenuList": [{directory: "jkx", columnname: "健康险"}, ...]}}

    POST /service/getList  body dir=jkx&currPage=1&pageSize=12&type=tk
      -> {"code": 0, "data": {"pages": 2, "page": {"rows": [...]}}}

`type` 有三个取值：`tk` 产品条款、`fl` 产品费率（只有意外险 / 健康险的页签才显示）、
`sm` 产品说明书；留空是三者并集。`currPage` 从 1 起，`pageSize` 实测可放大到 100。

单行记录里：

    fulltitle  「浙商财产保险股份有限公司…保险条款」，尾部就是资料类型
    pdfpath    `/profile/upload/attachments/xxx.pdf`，少数是 .xlsx / .zip（下载器只认 PDF）

14 个险类目录、实测 1633 行里 1622 个是 PDF，标题后缀只有「条款」「费率」两种（另有
14 条「产品分类分级清单」，是分类分级表不是产品资料，按后缀规则自然被跳过）。

坑：
1. `cpflfjxx`（产品分类分级信息）目录里只有一份「产品分类分级条款说明」，不是产品资料，
   整目录不收。
2. 机动车辆保险目录下 `机动车辆保险条款` / `机动车辆保险产品说明文件` 是 **zip 包**，
   机动车保险目录是 xlsx，都不能当 PDF 收。
3. 标题会出现「…附加扩展条款条款」这种后缀重复，类型判断只看结尾，不影响。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import json

from .group_shared import BROWSER_HEADERS, build_index, clamp_pages, match_indexed

BASE = 'https://www.zsins.com'
ENTRY = BASE + '/webDoc/information/infolist.html?id=cpjyxx'
DIR_API = BASE + '/service/getDir'
LIST_API = BASE + '/service/getList'
PAGE_SIZE = 100
MAX_PAGES = 20

HEADERS = dict(BROWSER_HEADERS,
               **{'referer': ENTRY, 'x-requested-with': 'XMLHttpRequest',
                  'content-type': 'application/x-www-form-urlencoded; charset=UTF-8'})

# 险类目录 → 报告里的来源说明。cpflfjxx（产品分类分级信息）不是产品资料，不列。
CATEGORIES = (
    ('jdcl', '机动车辆保险'),
    ('qcx', '企财险'),
    ('zrx', '责任险'),
    ('cbx', '船舶险'),
    ('gcx', '工程险'),
    ('jcx', '家财险'),
    ('hyx', '货运险'),
    ('bzx', '保证险'),
    ('ywx', '意外险'),
    ('jkx', '健康险'),
    ('nybx', '农业保险'),
    ('qtx', '其他'),
    ('tsfxbx', '特殊风险保险'),
    ('xybx', '信用保险'),
)


def doc_kind(title):
    """标题后缀是唯一可靠的类型信号；「产品分类分级清单」等非产品资料返回 None。"""
    value = (title or '').strip()
    if value.endswith('费率'):
        return 'rate_table'
    if value.endswith('条款'):
        return 'clause'
    if value.endswith('说明书') or value.endswith('说明文件'):
        return 'prospectus'
    return None


def rows_of(payload):
    """一页响应 -> (总页数, 行列表)。"""
    data = (payload or {}).get('data') or {}
    page = data.get('page') or {}
    try:
        pages = int(data.get('pages') or 1)
    except (TypeError, ValueError):
        pages = 1
    return pages, [row for row in page.get('rows') or [] if isinstance(row, dict)]


class ZsinsPropertyAdapter:
    key = 'zsins'

    def __init__(self, gateway):
        self.gateway = gateway

    async def _page(self, directory, page_number):
        body = (f'dir={directory}&currPage={page_number}'
                f'&pageSize={PAGE_SIZE}&type=').encode('utf-8')
        response = await self.gateway.fetch_page(LIST_API, {
            'method': 'POST', 'body': body, 'headers': HEADERS, 'render': 'never'})
        try:
            payload = json.loads(response['html'])
        except ValueError as error:
            raise ValueError(f'浙商财险目录接口不是合法 JSON：{error}') from error
        if payload.get('code') != 0:
            raise ValueError(f"浙商财险目录接口返回失败：{payload.get('msg')}")
        return rows_of(payload)

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        searched, failures, rows = [], [], []
        broken = False

        for directory, label in CATEGORIES:
            try:
                pages, first = await self._page(directory, 1)
            except Exception as error:
                failures.append({'url': LIST_API, 'productIds': all_ids,
                                 'message': f'浙商财险「{label}」目录读取失败：{error}'})
                broken = True
                continue
            searched.append(f'{ENTRY}#{directory}')
            pages, truncated = clamp_pages(pages, MAX_PAGES)
            if truncated:
                failures.append({'url': LIST_API, 'productIds': all_ids,
                                 'message': f'浙商财险「{label}」目录超过适配器上限 {MAX_PAGES} 页，'
                                            '本次只扫到上限页'})
                broken = True
            page_rows = [(row, label) for row in first]
            for page_number in range(2, pages + 1):
                try:
                    _, more = await self._page(directory, page_number)
                except Exception as error:
                    failures.append({'url': LIST_API, 'productIds': all_ids,
                                     'message': f'浙商财险「{label}」第 {page_number} 页读取失败：{error}'})
                    broken = True
                    break
                page_rows.extend((row, label) for row in more)
            rows.extend(page_rows)

        index = build_index(products)
        candidates, found, seen = [], set(), set()
        for row, label in rows:
            title = (row.get('fulltitle') or '').strip()
            path = (row.get('pdfpath') or '').strip()
            kind = doc_kind(title)
            if not title or not kind or not path.lower().split('?')[0].endswith('.pdf'):
                continue
            matched = match_indexed(title, index) if products else []
            if products and not matched:
                continue
            ids = [product['id'] for product in matched]
            url = path if path.startswith('http') else BASE + path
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
                'sourceText': f'{title}（浙商财险，{label}）',
                'snapshotKind': 'api_response',
                'snapshotHtml': '<pre>' + json.dumps(
                    {'fulltitle': title, 'dir': label}, ensure_ascii=False) + '</pre>',
            })

        if not rows and not failures:
            failures.append({'url': ENTRY, 'productIds': all_ids,
                             'message': '浙商财险产品目录解析出 0 条记录'})
        # 任一险类页读失败，就可能漏掉该险类下的产品：整批记 unsearched，不宣称「官网没有」。
        unsearched = all_ids if broken else []
        return {
            'candidates': candidates,
            'searchedPages': searched,
            'searchedSalesStatuses': ['在售', '停售'],
            'searchedProductIds': [] if unsearched else all_ids,
            'notFoundProductIds': [] if unsearched else
                                  [product['id'] for product in products if product['id'] not in found],
            'unsearchedProductIds': unsearched,
            'pageFailures': failures,
        }
