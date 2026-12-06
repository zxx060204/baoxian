"""中意人寿保险有限公司官网资料目录适配器。

「公开信息披露 - 产品基本信息 - 在售产品材料 / 停售产品材料」是两套独立栏目：

    在售 https://www.generalichina.com/gexianzaishou/
    停售 https://www.generalichina.com/gexiantingshou/

栏目首页是 `index.html`，第 2 页起是 `index_2.html`、`index_3.html`，注意没有
`index_1.html`（直接 404），末页之后的页码也返回 404，所以翻页靠 404 终止，
不能靠「读不到 next_page 就停」——每页都带着指向下一页的链接，最后一页也有。

列表条目：

    <li class="list_main_content disclosure_list">
      <a class="main_content_title" href="/gexianzaishou/20261125/14585.html">中意一生我爱（庆业版）终身寿险（分红型）</a>
      <a class="visible-md visible-lg" href="/gexianzaishou/20261125/14585.html">…</a>
    </li>

同一个产品挂了两个 `<a>`（桌面端图标），只认带 `main_content_title` 的那个，
否则每条会重复一次。

产品资料在详情页里：

    <a href="/u/cms/www/202611/2513213659yj.pdf">中意一生我爱（庆业版）终身寿险（分红型）- 条款</a>

锚文本是「产品全名 - 资料类型」，类型判定看后缀即可。「基本保险金额表」不属四类
标准资料，会被 detect_type 判成 None 而跳过。实测在售 5 页、停售 15 页，各约 30 条一页。

代价同样是「一个产品一次请求」：在售 137 个 + 停售 461 个，全量跑约 600 次请求，
因此只对匹配上的产品拉详情页。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import re
from urllib.parse import urljoin

from .company_adapter import detect_type
from .group_shared import BROWSER_HEADERS, build_index, match_indexed

BASE = 'https://www.generalichina.com'
COLUMNS = (('在售', '/gexianzaishou/'), ('停售', '/gexiantingshou/'))
MAX_PAGES = 80

# 每条挂两个 <a>：href 在前、class 在后，而且第二个是图标链接。按 <li> 取第一个
# 锚点，比按 class 位置匹配稳。
ITEM = re.compile(r'<li class="list_main_content[^"]*">\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', re.S)
ANCHOR = re.compile(r'<a\b[^>]*href="([^"]+\.pdf)"[^>]*>(.*?)</a>', re.I | re.S)


def parse_list(html):
    """返回 [(产品名, 详情页绝对地址)]，按出现顺序去重。"""
    rows, seen = [], set()
    for href, body in ITEM.findall(html):
        name = re.sub(r'<[^>]+>', '', body)
        name = re.sub(r'\s+', ' ', name).strip()
        if not name or href in seen:
            continue
        seen.add(href)
        rows.append((name, urljoin(BASE, href)))
    return rows


def parse_detail(html, page_url):
    """返回 [{kind, url, label}]，同一地址只留一次。"""
    documents, seen = [], set()
    for href, body in ANCHOR.findall(html):
        label = re.sub(r'<[^>]+>', '', body)
        label = re.sub(r'\s+', ' ', label).strip()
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


def doc_title(name, label):
    """锚文本是「产品全名 - 资料类型」，本身已含产品名，不再重复拼接。"""
    text = re.sub(r'\s+', ' ', label).strip()
    return text if name and name in text else f'{name} {text}'.strip()


def product_name(label):
    """把「中意XX保险 - 条款」的锚文本还原成产品名。"""
    return re.sub(r'\s*[-—]\s*(条款|产品说明书|费率表|现金价值表)$', '', label).strip()


class GeneraliChinaAdapter:
    key = 'generalichina'

    def __init__(self, gateway):
        self.gateway = gateway

    async def _get(self, url):
        return await self.gateway.fetch_page(url, {'headers': BROWSER_HEADERS, 'render': 'never'})

    async def _column(self, status, path, searched, failures, all_ids):
        """翻完一个栏目，返回 [{name, status, url}]；404 表示到末页，正常结束。"""
        entries = []
        for number in range(1, MAX_PAGES + 1):
            name = 'index.html' if number == 1 else f'index_{number}.html'
            url = f'{BASE}{path}{name}'
            try:
                page = await self._get(url)
            except Exception as error:
                if getattr(error, 'status', None) == 404:
                    break
                failures.append({'url': url,
                                 'message': f'中意人寿{status}目录第 {number} 页读取失败：{error}',
                                 'productIds': all_ids})
                break
            searched.append(page['url'])
            rows = parse_list(page['html'])
            if not rows:
                break
            entries.extend({'name': row[0], 'status': status, 'url': row[1]} for row in rows)
        return entries

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        searched, failures, entries = [], [], []
        for status, path in COLUMNS:
            entries.extend(await self._column(status, path, searched, failures, all_ids))

        if not entries:
            return {
                'candidates': [], 'searchedPages': searched, 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': failures or [{'url': BASE, 'message': '中意人寿产品目录未解析出任何产品',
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
                page = await self._get(entry['url'])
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
                    'sourceText': f"{entry['name']}（中意人寿，{entry['status']}）",
                    'snapshotKind': 'html_excerpt',
                    'snapshotHtml': f'<p data-name="{entry["name"]}" data-status="{entry["status"]}">'
                                    f'{document["label"]}</p>',
                })

        failed_ids = {product_id for failure in failures
                      for product_id in failure.get('productIds') or []}
        not_found = [product['id'] for product in products
                     if product['id'] not in found and product['id'] not in failed_ids]
        return {
            'candidates': candidates,
            'searchedPages': searched,
            'searchedSalesStatuses': [status for status, _ in COLUMNS],
            'searchedProductIds': all_ids,
            'notFoundProductIds': not_found,
            'unsearchedProductIds': [],
            'pageFailures': failures,
        }
