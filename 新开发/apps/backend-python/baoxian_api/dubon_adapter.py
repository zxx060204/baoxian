"""都邦财产保险股份有限公司官网资料目录适配器。

官网是 CMS（`*.jhtml`）站点，站点的 TLS 配置很老——默认 OpenSSL 3 策略下直接
`SSLV3_ALERT_HANDSHAKE_FAILURE`，要走 `tls_compat` 的 legacy-ciphers 档才能握手
（网关已内置，适配器不用管）。

「产品中心 - 产品条款检索」`/cptkjs/index.jhtml` 本身只是九个险类入口，真正的清单在
每个险类页里，一页就是全量、无分页：

    /cptkccs/604.jhtml  企业财产保险    502 个 PDF
    /cptkccs/606.jhtml  货物运输保险     44
    /cptkccs/607.jhtml  船舶保险         10
    /cptkccs/609.jhtml  工程保险         80
    /cptkccs/610.jhtml  信用保证保险     38
    /cptkccs/611.jhtml  责任保险        460
    /cptkccs/612.jhtml  特殊风险保险      3
    /cptkccs/613.jhtml  其他保险         61
    /cptkccs/958.jhtml  家庭财产保险     50

实测 1248 个 `.pdf` 锚点，去重后约 1235 份条款。坑：

1. 锚文本是完整文件名（带 `.pdf` / `.doc` 后缀），href 反而是 URL 编码后的路径；
   少数行文本写 `.doc`、href 却是 `.pdf`（同一份文件转过格式），所以类型和标题都按
   href 判 PDF、按去掉后缀的文本取名。
2. 页面上同一个文件名可能出现两次（不同目录挂同一份条款），按 href 去重。
3. 文件名里会出现 `(1)`、`（2026版A款）` 这类尾巴，判断类型要先剥掉结尾的 `(n)`
   再比后缀，否则「…条款(1).pdf」会被漏掉。
4. 没有销售状态列，也没有费率表 / 说明书位——这一站只有条款。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import re
from urllib.parse import unquote, urljoin

from .document_links import is_document_link
from .group_shared import BROWSER_HEADERS, build_index, match_indexed

BASE = 'https://www.dbic.com.cn'
ENTRY = BASE + '/cptkjs/index.jhtml'

# 险类页 → 报告里的来源说明（与 /cptkjs/index.jhtml 上的入口文字一致）
CATEGORIES = (
    ('604', '企业财产保险'),
    ('606', '货物运输保险'),
    ('607', '船舶保险'),
    ('609', '工程保险'),
    ('610', '信用保证保险'),
    ('611', '责任保险'),
    ('612', '特殊风险保险'),
    ('613', '其他保险'),
    ('958', '家庭财产保险'),
)

HEADERS = dict(BROWSER_HEADERS, **{'referer': ENTRY})
TRAILING_INDEX = re.compile(r'[（(]\d+[)）]$')


def category_url(category):
    return f'{BASE}/cptkccs/{category}.jhtml'


def clean_name(text):
    """去掉扩展名与结尾的 (1) 这类重复标记，得到产品/资料名。"""
    value = re.sub(r'\.(?:pdf|docx?|xlsx?|zip|rar)$', '', (text or '').strip(), flags=re.I)
    return TRAILING_INDEX.sub('', value).strip()


def doc_kind(name):
    """费率表 / 说明书按字面判，其余一律按条款收。

    这一页本身就叫「产品条款检索」，实测 1215 个文件名里有 29 个（多为
    「都邦(备案)〔2009〕N44号-诊所医疗责任保险」这类老备案名）压根没写「条款」二字，
    按后缀严格判会把它们全丢掉，所以缺省值给 clause。
    """
    if '费率表' in name or name.endswith('费率'):
        return 'rate_table'
    if '说明书' in name or '说明文件' in name:
        return 'prospectus'
    return 'clause'


def parse_page(html):
    """返回 [{title, kind, url}]，按 PDF 地址去重，保持页面顺序。"""
    from bs4 import BeautifulSoup

    items, seen = [], set()
    soup = BeautifulSoup(html, 'html.parser')
    for anchor in soup.select('a[href]'):
        href = (anchor.get('href') or '').strip()
        if not is_document_link(href):
            continue
        title = clean_name(anchor.get_text(strip=True) or unquote(href.rsplit('/', 1)[-1]))
        if not title:
            continue
        kind = doc_kind(title)
        url = urljoin(BASE, href)
        if url in seen:
            continue
        seen.add(url)
        items.append({'title': title, 'kind': kind, 'url': url})
    return items


class DubonPropertyAdapter:
    key = 'dubon'

    def __init__(self, gateway):
        self.gateway = gateway

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        items, searched, failures, seen = [], [], [], set()
        failed_pages = 0

        for category, label in CATEGORIES:
            url = category_url(category)
            try:
                page = await self.gateway.fetch_page(url, {'headers': HEADERS, 'render': 'never'})
            except Exception as error:
                failed_pages += 1
                failures.append({'url': url, 'productIds': all_ids,
                                 'message': f'都邦财险「{label}」目录读取失败：{error}'})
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
                                              'message': '都邦财险九个险类页都没解析出 PDF'}],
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
                'sourceText': f"{item['title']}（都邦财险，{item['category']}）",
                'snapshotKind': 'html_excerpt',
                'snapshotHtml': f'<p data-name="{item["title"]}" '
                                f'data-category="{item["category"]}">{item["title"]}</p>',
            })

        # 有险类页没读到就可能漏产品，整批不宣称「官网没有」。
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
