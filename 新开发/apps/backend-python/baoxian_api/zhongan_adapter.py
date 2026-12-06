"""众安在线财产保险股份有限公司官网资料目录适配器。

「公开信息披露 - 基本信息 - 产品基本信息」页

    https://www.zhongan.com/channel/public/publicInfo_cpjbxx2018.html

本身只有 9.6KB 的导航壳，正文区是八个险类入口，每个入口是一张完整的静态列表页，
条款和费率表以 `.pdf` 锚点直接列出：

    /channel/public/cpjbxx2021_jkx.html      健康险        916 份
    /channel/public/cpjbxx2021_ywx.html      意外险        188 份
    /channel/public/cpjbxx2021_jtqyccx.html  家庭/企业财产险 247 份
    /channel/public/cpjbxx2021_zrx.html      责任险        298 份
    /channel/public/cpjbxx2021_xybzx.html    信用保证险     10 份
    /channel/public/cpjbxx2021_hyx.html      货运险         25 份
    /channel/public/cpjbxx2021_jdclbx.html   机动车辆保险    9 份
    /channel/public/cpjbxx2021_qt.html       其他险        221 份

实测 8 页合计 1914 个 PDF（条款 1362、费率表 552），一页就是全量，没有分页。

几个坑：

1. 锚点地址是协议相对的 `//static.zhongan.com/upload/online/material/<时间戳>.pdf`，
   文件名是无意义的时间戳，产品名只能取锚文本。
2. 标题后缀是唯一的类型信号：以「费率表」结尾的是费率表，其余都是条款。
   有些标题把「条款」夹在中间——`…个人医疗保险条款（互联网2026版E款）`——
   所以比对产品名前要按 `条款(?=（|$)` 剥掉标记，否则永远匹配不上。
3. 「专项信息 - 短期健康/意外险」页（`publicInfo_dqjkbx2021.html`）虽有 336 个 PDF，
   但全是「特定药品清单」「民营医疗机构清单」「停售公告」，没有条款；
   「互联网保险」「关联交易」两页同理。别把那几页当目录去翻。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import re

from bs4 import BeautifulSoup

from .group_shared import BROWSER_HEADERS, build_index, match_indexed

BASE = 'https://www.zhongan.com'
ENTRY = BASE + '/channel/public/publicInfo_cpjbxx2018.html'
PAGE = BASE + '/channel/public/cpjbxx2021_{}.html'

# 八个险类页 → 报告里的来源说明
CATEGORIES = (
    ('jkx', '健康险'),
    ('ywx', '意外险'),
    ('jtqyccx', '家庭/企业财产险'),
    ('zrx', '责任险'),
    ('xybzx', '信用保证险'),
    ('hyx', '货运险'),
    ('jdclbx', '机动车辆保险'),
    ('qt', '其他险'),
)

HEADERS = BROWSER_HEADERS
CLAUSE_MARK = re.compile(r'条款(?=（|$)')


def page_url(category):
    return PAGE.format(category)


def doc_kind(title):
    """标题后缀是唯一的类型信号：费率表收，其他一律按条款收。"""
    return 'rate_table' if title.endswith('费率表') else 'clause'


def product_title(title, kind):
    """剥掉资料标记后的产品名，只用于和系统产品比对，不改显示标题。"""
    if kind == 'rate_table':
        return title[:-len('费率表')] if title.endswith('费率表') else title
    return CLAUSE_MARK.sub('', title)


def parse_page(html, page):
    """返回 [{title, kind, url}]，按 PDF 地址去重，保持页面顺序。"""
    items, seen = [], set()
    soup = BeautifulSoup(html, 'html.parser')
    for anchor in soup.select('a[href]'):
        href = (anchor.get('href') or '').strip()
        if '.pdf' not in href.lower():
            continue
        title = anchor.get_text(' ', strip=True)
        if not title:
            continue
        url = href if href.startswith('http') else ('https:' + href if href.startswith('//')
                                                   else BASE + '/' + href.lstrip('/'))
        if url in seen:
            continue
        seen.add(url)
        items.append({'title': title, 'kind': doc_kind(title), 'url': url, 'page': page})
    return items


class ZhonganOnlineAdapter:
    key = 'zhongan'

    def __init__(self, gateway):
        self.gateway = gateway

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        items, searched, failures, seen = [], [], [], set()
        failed_pages = 0

        for category, label in CATEGORIES:
            url = page_url(category)
            try:
                page = await self.gateway.fetch_page(url, {'headers': HEADERS, 'render': 'never'})
            except Exception as error:
                failed_pages += 1
                failures.append({'url': url, 'productIds': all_ids,
                                 'message': f'众安在线「{label}」目录页读取失败：{error}'})
                continue
            searched.append(page['url'])
            for item in parse_page(page['html'], page['url']):
                if item['url'] in seen:
                    continue
                seen.add(item['url'])
                items.append(dict(item, category=label))

        if not items:
            return {
                'candidates': [], 'searchedPages': searched, 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': failures or [{'url': ENTRY, 'productIds': all_ids,
                                              'message': '众安在线产品基本信息八个险类页都没解析出 PDF'}],
            }

        index = build_index(products)
        candidates, found, seen_candidate = [], set(), set()
        for item in items:
            name = product_title(item['title'], item['kind'])
            matched = match_indexed(name, index) if products else []
            if products and not matched:
                continue
            ids = [product['id'] for product in matched]
            dedupe = (item['url'], item['kind'], tuple(ids))
            if dedupe in seen_candidate:
                continue
            seen_candidate.add(dedupe)
            found.update(ids)
            candidates.append({
                'productIds': ids,
                'type': item['kind'],
                'title': item['title'],
                'downloadUrl': item['url'],
                'sourcePageUrl': item['page'],
                'sourceText': f"{item['title']}（众安在线，{item['category']}）",
                'snapshotKind': 'html_excerpt',
                'snapshotHtml': f'<p data-name="{item["title"]}" '
                                f'data-category="{item["category"]}">{item["title"]}</p>',
            })

        # 八页里只要有页没读到，就可能漏掉该险类下的产品，整批不宣称「官网没有」。
        unsearched = all_ids if failed_pages else []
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
