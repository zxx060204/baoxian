"""利宝保险有限公司官网资料目录适配器。

「公开信息披露 - 产品基本信息分类」

    https://www.libertymutual.com.cn/chan-pin-ji-ben-xin-xi.html

是一张两列表格（个人保险 / 商业保险），每格一个险类，指向 `/archives/<拼音>.html`。
险类页是静态长页，条款以 `.pdf` 锚点直接列出，一页就是全量、无分页：

    个人保险  机动车辆 8 / 家庭财产 36 / 健康 311 / 意外 274 / 责任 13 / 其他 17
    商业保险  保证 4 / 财产 257 / 个人险及疾病 1 / 工程 37 / 货运 445
              健康 17 / 意外 235 / 责任 858 / 其他 22

实测 15 个险类、2538 个 PDF 锚点（去重后约 2535 份）。

坑：

1. 页面是 Vue + `v-cloak`，但条款清单是**服务端直出**在 HTML 里的，不需要渲染；
   只有站内嵌了一段反爬脚本（`/fHRsaShXzYva/*.js`），纯 HTTP 取页面不受影响。
2. 锚文本常把备案号写在前面（`C00006030912021011901582-展览会责任保险条款`），
   也有锚文本被截断、只剩险种名的情况；产品名一律按锚文本，缺锚文本时退回
   URL 的文件名（URL 里有中文，需 `unquote`）。
3. 标题里没有「条款」二字的条目占 18%（463/2538），不能拿后缀当类型过滤器；
   这一站只披露条款（另有 7 份「说明书」），缺省按 clause 收。
4. `/archives/` 下还有重大事项、投诉、隐私政策等非产品页，只取表格里的 15 个险类。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import json
from urllib.parse import unquote

from bs4 import BeautifulSoup

from .group_shared import BROWSER_HEADERS, build_index, match_indexed

BASE = 'https://www.libertymutual.com.cn'
ENTRY = BASE + '/chan-pin-ji-ben-xin-xi.html'
ARCHIVE = BASE + '/archives/{slug}.html'

HEADERS = dict(BROWSER_HEADERS, **{'referer': ENTRY})

# 险类页 → 报告里的来源说明（与「产品基本信息分类」表格一致）
CATEGORIES = (
    ('ge-ren-bao-xian-ji-dong-che-liang-bao-xian', '个人保险·机动车辆保险'),
    ('ge-ren-bao-xian-jia-ting-cai-chan-bao-xian', '个人保险·家庭财产保险'),
    ('ge-ren-bao-xian-jian-kang-bao-xian', '个人保险·健康保险'),
    ('ge-ren-bao-xian-yi-wai-shang-hai-bao-xian', '个人保险·意外伤害保险'),
    ('ge-ren-bao-xian-ze-ren-bao-xian', '个人保险·责任保险'),
    ('ge-ren-bao-xian-qi-ta-bao-xian', '个人保险·其他保险'),
    ('shang-ye-bao-xian-bao-zheng-bao-xian', '商业保险·保证保险'),
    ('shang-ye-bao-xian-cai-chan-xian', '商业保险·财产险'),
    ('shang-ye-bao-xian-ge-ren-xian-ji-bing-bao-xian', '商业保险·个人险及疾病保险'),
    ('shang-ye-bao-xian-gong-cheng-xian', '商业保险·工程险'),
    ('shang-ye-bao-xian-huo-yun-xian', '商业保险·货运险'),
    ('shang-ye-bao-xian-jian-kang-xian', '商业保险·健康险'),
    ('shang-ye-bao-xian-yi-wai-xian', '商业保险·意外险'),
    ('shang-ye-bao-xian-ze-ren-xian', '商业保险·责任险'),
    ('shang-ye-bao-xian-qi-ta-bao-xian', '商业保险·其他保险'),
)


def category_url(slug):
    return ARCHIVE.format(slug=slug)


def doc_kind(title):
    if '费率表' in title:
        return 'rate_table'
    if '说明书' in title:
        return 'prospectus'
    return 'clause'


def parse_page(html):
    """返回 [{title, kind, url}]，按 PDF 地址去重，保持页面顺序。"""
    items, seen = [], set()
    soup = BeautifulSoup(html, 'html.parser')
    for anchor in soup.select('a[href]'):
        href = (anchor.get('href') or '').strip()
        if not href.lower().split('?')[0].endswith('.pdf'):
            continue
        title = anchor.get_text(' ', strip=True)
        if not title:
            title = unquote(href.rsplit('/', 1)[-1])[:-4].strip()
        if not title:
            continue
        url = href if href.startswith('http') else BASE + href
        if url in seen:
            continue
        seen.add(url)
        items.append({'title': title, 'kind': doc_kind(title), 'url': url})
    return items


class LibertyPropertyAdapter:
    key = 'liberty'

    def __init__(self, gateway):
        self.gateway = gateway

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        items, searched, failures, seen = [], [], [], set()
        failed_pages = 0

        for slug, label in CATEGORIES:
            url = category_url(slug)
            try:
                page = await self.gateway.fetch_page(url, {'headers': HEADERS, 'render': 'never'})
            except Exception as error:
                failed_pages += 1
                failures.append({'url': url, 'productIds': all_ids,
                                 'message': f'利宝「{label}」目录读取失败：{error}'})
                continue
            searched.append(page['url'])
            for item in parse_page(page['html']):
                if item['url'] in seen:
                    continue
                seen.add(item['url'])
                items.append(dict(item, category=label, page=page['url']))

        if not items:
            return {
                'candidates': [], 'searchedPages': searched, 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': failures or [{'url': ENTRY, 'productIds': all_ids,
                                              'message': '利宝 15 个险类页都没解析出 PDF'}],
            }

        index = build_index(products)
        candidates, found, seen_candidate = [], set(), set()
        for item in items:
            matched = match_indexed(item['title'], index) if products else []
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
                'sourceText': f"{item['title']}（利宝保险，{item['category']}）",
                'snapshotKind': 'html_excerpt',
                'snapshotHtml': '<pre>' + json.dumps(
                    {'title': item['title'], 'category': item['category']},
                    ensure_ascii=False) + '</pre>',
            })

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
