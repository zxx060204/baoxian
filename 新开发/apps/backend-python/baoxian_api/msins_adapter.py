"""三井住友海上火灾保险（中国）有限公司官网资料目录适配器。

「公开信息披露 - 基本信息 - 产品基本信息」是一个 jQuery 页面，内容由接口按险类注入：

    https://www.ms-ins.com.cn/ajax/baseinfo02_ajax_list/{id}       id = 46 … 58

`id=57` 是「产品清单」，一次返回 1MB 的整张表格（1837 行、2034 个条款 PDF 锚点），
另外 11 个 id 是险类分页（企业财产、货运、责任、工程、意外、信用、家财、机动车、
保证、船舶、其他），每页只有几条到十几条，是清单里没有的最新条款。

表格列：产品名称（链接 PDF）｜险类｜备案号｜产品分类｜风险等级。没有销售状态列。

两个坑：

1. **接口必须带 `X-Requested-With: XMLHttpRequest`**，否则返回 1392 字节的 404 跳转页
   （HTTP 200，`<title>404</title>`），一眼看过去像「页面还在、只是没内容」。
2. 即使带了头，也偶发返回同样的 404 空壳（我们实测 6 次里出现 1 次），所以每页读不到
   PDF 锚点就重试一次，仍失败才记 pageFailure。

产品名的可信来源是 `<a>` 上的 `textvalue` 属性（部分条目的锚文本是空白），
兜底用锚文本，再兜底用 URL 文件名（少数 `/uploadfile/水险条款2/xxx条款（F款）.pdf`）。

「产品清单」是唯一能断言「官网没有这个产品」的目录，它读失败时整批产品记 unsearched，
不拿其余 11 个险类页的结果冒充全量。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import re
from urllib.parse import unquote, urljoin

from .company_adapter import detect_type
from .group_shared import BROWSER_HEADERS, build_index, match_indexed

BASE = 'https://www.ms-ins.com.cn'
MAIN_CATALOGUE = 57
CATALOGUE = (
    (46, '企业财产保险'),
    (47, '货物运输保险'),
    (48, '责任保险'),
    (49, '工程保险'),
    (50, '意外伤害保险'),
    (51, '信用保险'),
    (52, '家庭财产保险'),
    (53, '机动车保险'),
    (55, '其他保险'),
    (56, '船舶/船舶建造保险'),
    (58, '保证保险'),
)
ENTRY = BASE + '/BaseInfo/index.html?mid=0'
HEADERS = dict(BROWSER_HEADERS,
               **{'x-requested-with': 'XMLHttpRequest', 'referer': ENTRY})

ANCHOR = re.compile(r'<a\b([^>]*)>(.*?)</a>', re.S | re.I)
PDF_HREF = re.compile(r'href="([^"]+\.pdf)"', re.I)
TEXTVALUE = re.compile(r'textvalue="([^"]*)"', re.I)
TAG = re.compile(r'<[^>]+>')


def catalogue_url(catalogue_id):
    return f'{BASE}/ajax/baseinfo02_ajax_list/{catalogue_id}'


def plain(value):
    return re.sub(r'\s+', ' ', TAG.sub('', value)).strip()


def name_from_url(url):
    """哈希文件名（176515282866482c49h.pdf）说明不了产品名，只有中文文件名可用。"""
    stem = unquote(url.rsplit('/', 1)[-1])
    stem = re.sub(r'\.pdf$', '', stem, flags=re.I).strip()
    return stem if re.search(r'[\u4e00-\u9fff]', stem) else ''


def parse_items(html):
    """返回 [{name, url}]，按 PDF 地址去重，保持页面顺序。"""
    items, seen = [], set()
    for attrs, body in ANCHOR.findall(html):
        href = PDF_HREF.search(attrs)
        if not href:
            continue
        url = href.group(1)
        if url in seen:
            continue
        seen.add(url)
        attribute = TEXTVALUE.search(attrs)
        name = plain(attribute.group(1)) if attribute else ''
        name = name or plain(body) or name_from_url(url)
        if not name:
            continue
        items.append({'name': name, 'url': url})
    return items


def is_error_page(html):
    return '<title>404' in html or 'index.php/welcome' in html


class MsInsChinaAdapter:
    key = 'msins'

    def __init__(self, gateway):
        self.gateway = gateway

    async def _catalogue(self, catalogue_id):
        """读一个险类页；偶发 404 空壳时重试一次，两次都不行才抛。"""
        url = catalogue_url(catalogue_id)
        error = None
        for _ in range(2):
            try:
                page = await self.gateway.fetch_page(url, {'headers': HEADERS, 'render': 'never'})
            except Exception as failure:
                error = failure
                continue
            if is_error_page(page['html']) or not parse_items(page['html']):
                error = RuntimeError('返回 404 空壳页（接口需要 X-Requested-With 头，或源站偶发抽风）')
                continue
            return page
        raise error

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        searched, failures = [], []
        items, seen = [], set()

        main_ok = False
        try:
            page = await self._catalogue(MAIN_CATALOGUE)
        except Exception as error:
            failures.append({'url': catalogue_url(MAIN_CATALOGUE),
                             'message': f'三井住友（中国）产品清单读取失败：{error}',
                             'productIds': all_ids})
        else:
            main_ok = True
            searched.append(page['url'])
            for item in parse_items(page['html']):
                if item['url'] in seen:
                    continue
                seen.add(item['url'])
                items.append(dict(item, category='产品清单', page=page['url']))

        for catalogue_id, category in CATALOGUE:
            try:
                page = await self._catalogue(catalogue_id)
            except Exception as error:
                failures.append({'url': catalogue_url(catalogue_id),
                                 'message': f'三井住友（中国）{category}目录读取失败：{error}',
                                 'productIds': all_ids})
                continue
            searched.append(page['url'])
            for item in parse_items(page['html']):
                if item['url'] in seen:
                    continue
                seen.add(item['url'])
                items.append(dict(item, category=category, page=page['url']))

        if not items:
            return {
                'candidates': [], 'searchedPages': searched, 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': failures or [{'url': ENTRY,
                                              'message': '三井住友（中国）产品基本信息未解析出任何 PDF',
                                              'productIds': all_ids}],
            }

        index = build_index(products)
        candidates, found, seen_candidate = [], set(), set()
        for item in items:
            matched = match_indexed(item['name'], index) if products else []
            if products and not matched:
                continue
            ids = [product['id'] for product in matched]
            kind = detect_type(item['name']) or 'clause'
            url = urljoin(BASE, item['url'])
            dedupe = (url, kind, tuple(ids))
            if dedupe in seen_candidate:
                continue
            seen_candidate.add(dedupe)
            found.update(ids)
            candidates.append({
                'productIds': ids,
                'type': kind,
                'title': item['name'],
                'downloadUrl': url,
                'sourcePageUrl': item['page'],
                'sourceText': f"{item['name']}（三井住友海上（中国），{item['category']}）",
                'snapshotKind': 'html_excerpt',
                'snapshotHtml': f'<p data-name="{item["name"]}" '
                                f'data-category="{item["category"]}">{item["name"]}</p>',
            })

        # 产品清单读失败时，其余险类页只能算局部证据，不能宣称「官网没有」。
        unsearched = [] if main_ok else all_ids
        not_found = [product['id'] for product in products
                     if product['id'] not in found and product['id'] not in unsearched]
        return {
            'candidates': candidates,
            'searchedPages': searched,
            'searchedSalesStatuses': ['在售', '停售'],
            'searchedProductIds': [] if unsearched else all_ids,
            'notFoundProductIds': not_found,
            'unsearchedProductIds': unsearched,
            'pageFailures': failures,
        }
