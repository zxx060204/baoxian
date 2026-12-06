"""中邮人寿保险股份有限公司官网资料目录适配器。

「公开信息披露 - 基本信息 - 产品基本信息」分成在售、停售两个栏目，各自是 TRS CMS
的静态分页列表：

    在售 https://www.chinapost-life.com/publish/publish1/publish1_3/publish1_3_1/
    停售 https://www.chinapost-life.com/publish/publish1/publish1_3/publish1_3_2/

栏目首页只返回 63 字节的跳转脚本（`window.location.href='./publish1_3_1/'`），
真正的列表在子目录里，所以入口 URL 必须写成带 `publish1_3_1/` 的完整路径，
直接请求 `publish1_3/` 会拿到一个空壳。列表页数与页码写在页脚脚本里：

    createPageHTML(10, 0, "index", "html","")

即 `index.html` 是第 1 页，`index_1.html` … `index_9.html` 是第 2~10 页；
请求 `index_10.html` 会被 302 弹回。列表条目形如：

    <li><a href="./202611/t20261112_12568.html"><h3>中邮臻享一生2026A款终身寿险（分红型）</h3></a></li>

产品资料不在列表页，要再打开详情页。详情页固定挂四个 PDF（个别产品只有条款）：

    中邮XX保险条款.pdf / 中邮XX保险费率表.pdf /
    中邮XX保险产品说明书.pdf / 中邮XX保险现金价值表.pdf

文件名就是产品全名加资料类型，所以类型判定直接看锚文本即可。实测 6 个详情页
全部是 4 件套，结构非常规整；代价是「一个产品一次请求」，在售 94 个 + 停售约 130 个，
全量跑约 220 次请求，因此只对匹配上的产品拉详情页，不匹配的不发请求。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import re
from urllib.parse import urljoin

from .company_adapter import detect_type
from .group_shared import BROWSER_HEADERS, build_index, match_indexed

BASE = 'https://www.chinapost-life.com'
COLUMNS = (
    ('在售', '/publish/publish1/publish1_3/publish1_3_1/'),
    ('停售', '/publish/publish1/publish1_3/publish1_3_2/'),
)

# 只认列表主体里的条目：侧栏和新闻区也有 <li><a><h3>，靠 ./YYYYMM/tXXXX.html
# 这个详情页命名把它们排除掉。
ITEM = re.compile(r'<a[^>]+href="(\./\d{6}/t\d+_\d+\.html)"[^>]*>\s*<h3>(.*?)</h3>', re.S)
PAGE_COUNT = re.compile(r'createPageHTML\(\s*(\d+)\s*,')
ANCHOR = re.compile(r'<a\b[^>]*href="([^"]+\.pdf)"[^>]*>(.*?)</a>', re.I | re.S)


def doc_title(name, label):
    """锚文本本身就是产品全名 + 类型，别再拼一遍产品名。"""
    text = re.sub(r'\s+', ' ', label).strip()
    return text if name and name in text else f'{name} {text}'.strip()


def page_count(html):
    """页脚脚本里的总页数；多个调用取最大值，读不到就按 1 页处理。"""
    numbers = [int(value) for value in PAGE_COUNT.findall(html)]
    return max(numbers) if numbers else 1


def parse_list(html):
    """返回 [(产品名, 详情页绝对地址)]，按出现顺序去重。"""
    rows, seen = [], set()
    for href, body in ITEM.findall(html):
        name = re.sub(r'<[^>]+>', '', body)
        name = re.sub(r'\s+', ' ', name).strip()
        if not name or href in seen:
            continue
        seen.add(href)
        rows.append((name, href))
    return rows


def parse_detail(html, page_url):
    """返回 [{kind, url, label}]，同一地址只留一次。

    「基本保险金额表」不属于四类标准资料，detect_type 会返回 None，直接跳过。
    """
    documents, seen = [], set()
    for href, body in ANCHOR.findall(html):
        label = re.sub(r'<[^>]+>', '', body)
        label = re.sub(r'\s+', ' ', label).strip()
        label = re.sub(r'\.pdf$', '', label, flags=re.I)
        if not label:
            continue
        kind = detect_type(label)
        if not kind:
            continue
        url = urljoin(page_url, href)
        if url in seen:
            continue
        seen.add(url)
        documents.append({'kind': kind, 'url': url, 'label': label})
    return documents


class ChinapostLifeAdapter:
    key = 'chinapostlife'

    def __init__(self, gateway):
        self.gateway = gateway

    async def _list_page(self, url):
        return await self.gateway.fetch_page(url, {'headers': BROWSER_HEADERS, 'render': 'never'})

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        entries, searched, failures = [], [], []
        failed_columns = []

        for status, path in COLUMNS:
            first = BASE + path + 'index.html'
            try:
                page = await self._list_page(first)
            except Exception as error:
                failed_columns.append(status)
                failures.append({'url': first,
                                 'message': f'中邮人寿{status}目录第 1 页读取失败：{error}',
                                 'productIds': all_ids})
                continue
            searched.append(page['url'])
            total = page_count(page['html'])
            items = parse_list(page['html'])
            if not items:
                failures.append({'url': first,
                                 'message': f'中邮人寿{status}目录第 1 页未解析出产品条目',
                                 'productIds': all_ids})
            for name, href in items:
                entries.append({'name': name, 'status': status, 'url': urljoin(first, href)})

            for number in range(1, total):
                url = f'{BASE}{path}index_{number}.html'
                try:
                    page = await self._list_page(url)
                except Exception as error:
                    failures.append({'url': url,
                                     'message': f'中邮人寿{status}目录第 {number + 1} 页读取失败：{error}',
                                     'productIds': all_ids})
                    break
                searched.append(page['url'])
                for name, href in parse_list(page['html']):
                    entries.append({'name': name, 'status': status,
                                    'url': urljoin(url, href)})

        if not entries:
            return {
                'candidates': [], 'searchedPages': searched, 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': failures or [{'url': BASE, 'message': '中邮人寿产品目录未解析出任何产品',
                                              'productIds': all_ids}],
            }

        index = build_index(products)
        targets = []
        for entry in entries:
            matched = match_indexed(entry['name'], index) if products else []
            if products and not matched:
                continue
            targets.append((entry, matched))

        candidates, found, seen = [], set(), set()
        for entry, matched in targets:
            ids = [product['id'] for product in matched]
            try:
                page = await self._list_page(entry['url'])
            except Exception as error:
                failures.append({'url': entry['url'],
                                 'message': f"{entry['name']} 详情页读取失败：{error}",
                                 'productIds': ids})
                continue
            documents = parse_detail(page['html'], page['url'])
            if not documents:
                failures.append({'url': entry['url'],
                                 'message': f"{entry['name']} 详情页未解析出任何 PDF",
                                 'productIds': ids})
                continue
            found.update(ids)
            for document in documents:
                dedupe = (document['url'], document['kind'], tuple(ids))
                if dedupe in seen:
                    continue
                seen.add(dedupe)
                candidates.append({
                    'productIds': ids,
                    'type': document['kind'],
                    'title': doc_title(entry['name'], document['label']),
                    'downloadUrl': document['url'],
                    'sourcePageUrl': entry['url'],
                    'sourceText': f"{entry['name']}（中邮人寿，{entry['status']}）",
                    'snapshotKind': 'html_excerpt',
                    'snapshotHtml': f'<p data-name="{entry["name"]}" data-status="{entry["status"]}">'
                                    f'{document["label"]}</p>',
                })

        failed_ids = {product_id for failure in failures
                      for product_id in failure.get('productIds') or []}
        not_found = [product['id'] for product in products
                     if product['id'] not in found and product['id'] not in failed_ids]
        unsearched = all_ids if failed_columns else []
        return {
            'candidates': candidates,
            'searchedPages': searched,
            'searchedSalesStatuses': [status for status, _ in COLUMNS if status not in failed_columns],
            'searchedProductIds': [] if unsearched else all_ids,
            'notFoundProductIds': not_found,
            'unsearchedProductIds': unsearched,
            'pageFailures': failures,
        }
