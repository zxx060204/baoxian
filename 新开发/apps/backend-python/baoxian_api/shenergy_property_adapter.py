"""申能财产保险股份有限公司（原天安财产保险，95505）官网资料目录适配器。

天安财险 2024 年由申能系八家国企重组为「申能财产保险股份有限公司」，官网域名
仍是 www.95505.com.cn（品牌名已换成申能保险），所以按域名建一个适配器同时覆盖
「天安财产保险股份有限公司 / 天安财险」和「申能财产保险股份有限公司 / 申能财险」
两个主体名。

「公开信息披露」不是分栏页面，而是一整页灌到底：
    https://www.95505.com.cn/essential_information/744/index.html
    页面里的 tab 只是前端切换，全部条款都在这份 HTML 里（实测 595 个文件链接）。

结构：div.ess_content_sub#content_<id> 段落，段内
    <p><a class="ke-insertfile" href="/portalWebsite/2026-10-20/1792477988742.pdf">标题</a></p>
其中一部分链接是预览器地址：
    /portalWebsite/pdf/web/viewer.html?file=/portalWebsite/2024-12-31/1735635054237.pdf
要取 `file` 参数里的真实 PDF 地址，预览页本身不是文件。

同一段里还有空文字的锚点（站方留下的占位），直接跳过。标题形如
「1.申能财产保险股份有限公司-安装工程一切险-条款」，去掉序号与公司名前缀再匹配。
资料类型由标题判定（条款 / 费率表 / 产品说明书 / 现金价值表），判定不出来的按条款算。

适配器只做资料发现：不下载、不算哈希、不写库。
"""

import re
from urllib.parse import parse_qs, urljoin, urlsplit

from bs4 import BeautifulSoup

from .company_adapter import detect_type
from .group_shared import BROWSER_HEADERS, build_index, match_indexed

PAGE = 'https://www.95505.com.cn/essential_information/744/index.html'
COMPANY_PREFIXES = ('申能财产保险股份有限公司', '天安财产保险股份有限公司', '申能财险', '天安财险')
SERIAL = re.compile(r'^\s*\d+\s*[.、．]\s*')
# 披露页上除了条款还挂着公司资料（客服电话、分支机构地址、部门设置图……）。
# 这些标题里同样有「保险」二字（公司名），只能按关键词排掉，不能靠「保险」过滤。
NOT_PRODUCT = ('地址', '电话', '投诉', '章程', '股东', '董事', '监事', '示意', '部门设置',
               '许可证', '营业执照', '偿付能力', '股权', '治理', '概况', '组织架构')
LABELS = {'clause': '条款', 'rate_table': '费率表', 'prospectus': '产品说明书',
          'cash_value_table': '现金价值表'}
# 站方把资料类型写在标题末尾，用「-」隔开：安装工程一切险-条款。
SUFFIX = re.compile(r'[-—－]\s*(?:条款|费率表|产品说明书|现金价值表)\s*$')


def product_name(title):
    """去掉末尾「-条款 / -费率表」，得到用于匹配的产品名。"""
    return SUFFIX.sub('', title).strip() or title


def _strip_company(name):
    value = SERIAL.sub('', (name or '').strip())
    for prefix in COMPANY_PREFIXES:
        if value.startswith(prefix):
            value = value[len(prefix):]
            break
    return value.strip().strip('-—－ ').strip()


def real_target(href):
    """预览器地址取 file 参数，其余原样返回；非 PDF 返回空串。"""
    href = (href or '').strip()
    if not href:
        return ''
    parts = urlsplit(href)
    if parts.path.endswith('/pdf/web/viewer.html'):
        values = parse_qs(parts.query).get('file') or []
        if not values:
            return ''
        href = values[0]
        parts = urlsplit(href)
    if not parts.path.lower().endswith('.pdf'):
        return ''
    return href


def parse_page(html, page_url=PAGE):
    """解析披露页，返回 [{name, title, href, kind}]；同一 URL 只保留第一条。"""
    soup = BeautifulSoup(html, 'html.parser')
    rows, seen = [], set()
    for link in soup.select('a.ke-insertfile[href]'):
        name = re.sub(r'\s+', ' ', link.get_text(' ', strip=True)).strip()
        if not name or '保险' not in name:
            # 公司概况、分支机构地址表一类不是产品资料；空文字锚点是站方占位。
            continue
        target = real_target(link.get('href'))
        if not target:
            continue
        title = _strip_company(name)
        if not title or any(word in title for word in NOT_PRODUCT):
            continue
        url = urljoin(page_url, target)
        if url in seen:
            continue
        seen.add(url)
        kind = detect_type(name) or detect_type(title) or 'clause'
        rows.append({'name': product_name(title), 'title': title, 'href': url, 'kind': kind})
    return rows


class ShenergyPropertyAdapter:
    key = 'shenergy_property'

    def __init__(self, gateway):
        self.gateway = gateway

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        try:
            page = await self.gateway.fetch_page(PAGE, {'headers': BROWSER_HEADERS})
            rows = parse_page(page['html'], page['url'])
        except Exception as error:
            return {
                'candidates': [], 'searchedPages': [], 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': [{'url': PAGE, 'message': f'申能（原天安）财险披露页读取失败：{error}',
                                  'productIds': all_ids}],
            }

        failures = []
        if not rows:
            failures.append({'url': page['url'], 'message': '申能（原天安）财险披露页未解析出任何产品条款',
                             'productIds': all_ids})
            return {
                'candidates': [], 'searchedPages': [page['url']], 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids, 'pageFailures': failures,
            }

        index = build_index(products)
        candidates, found, seen = [], set(), set()
        for row in rows:
            matched = match_indexed(row['name'], index)
            if not matched:
                continue
            ids = [product['id'] for product in matched]
            found.update(ids)
            dedupe = (row['href'], row['kind'], tuple(ids))
            if dedupe in seen:
                continue
            seen.add(dedupe)
            candidates.append({
                'productIds': ids,
                'type': row['kind'],
                'title': f"{row['name']} {LABELS.get(row['kind'], '')}".strip(),
                'downloadUrl': row['href'],
                'sourcePageUrl': page['url'],
                'sourceText': f'{row["title"]}（申能财险·原天安财险公开信息披露）',
                'snapshotHtml': page['html'],
            })

        return {
            'candidates': candidates,
            'searchedPages': [page['url']],
            'searchedSalesStatuses': [],
            'searchedProductIds': all_ids,
            'notFoundProductIds': [product['id'] for product in products if product['id'] not in found],
            'unsearchedProductIds': [],
            'pageFailures': failures,
        }
