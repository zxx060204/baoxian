"""渤海财产保险股份有限公司官网资料目录适配器。

「公开信息披露 - 基本信息」里的「公司产品目录及条款」条目，2023 年那版指向
`/Productinformation/49854.jhtml`，现在 302 到 `/vehicleInsurance/index.jhtml`——
也就是产品中心按险类拆成了一片静态栏目，每个栏目页挂几条到十几条条款 PDF：

    /vehicleInsurance/index.jhtml          车辆保险
    /liabilityInsurance/index.jhtml        责任保险
    /businessInsurance/index.jhtml         企业保险
    /acciAndHealthInsurance/index.jhtml    意外健康保险
    /contentsInsurance/index.jhtml         家庭财产保险
    /cargoInsurance/index.jhtml            货物运输保险
    /guaranteeInsurance/index.jhtml        保证保险
    /specialriskInsurance/index.jhtml      特殊风险保险

每个栏目页里的每个分组（`<ul lang="法定强制保险条款">`）后面跟一个「更多」，
指向更细的子栏目（`/compulsoryInsurance/`、`/vehicleBusinessInsurance/`…），
所以只抓 8 个主栏目会漏掉大半条款，必须按「`/<xxx>Insurance/index.jhtml`」这个
路径形状广度优先跟进去。实测收敛在 19 个页面、1110 个 PDF。

条目形如：

    <li><a href="/u/cms/bohai/202009/27173113s5b2.pdf">• 机动车交通事故强制责任保险</a></li>

锚文本前缀是「• 」（列表符号被写进了文本），尾部还有源站自己截断的「...」，
两者都要剥掉；没有分页、没有在售/停售标记。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import re
from urllib.parse import urljoin, urlsplit

from .company_adapter import detect_type
from .group_shared import BROWSER_HEADERS, build_index, match_indexed

BASE = 'https://www.bpic.com.cn'
SEEDS = (
    'vehicleInsurance', 'liabilityInsurance', 'businessInsurance',
    'acciAndHealthInsurance', 'contentsInsurance', 'cargoInsurance',
    'guaranteeInsurance', 'specialriskInsurance',
)
COLLECTION = re.compile(r'^/([a-zA-Z]+Insurance)/index\.jhtml$')
PDF_ANCHOR = re.compile(r'<a\b[^>]*href="([^"]+\.pdf)"[^>]*>(.*?)</a>', re.S | re.I)
TAG = re.compile(r'<[^>]+>')
BULLET = re.compile(r'^[•·∙\.\s]+')
ELLIPSIS = re.compile(r'[.．…]+$')
TITLE_SUFFIX = re.compile(r'(费率表|现金价值表|说明书)$')
MAX_PAGES = 60


def clean_name(text):
    name = re.sub(r'\s+', ' ', TAG.sub('', text)).strip()
    name = BULLET.sub('', name)
    return ELLIPSIS.sub('', name).strip()


def doc_kind(name):
    """条款页里绝大多数是条款，只有名字以副表类型结尾时才改判。"""
    return (detect_type(name) or 'clause') if TITLE_SUFFIX.search(name) else 'clause'


def parse_page(html, page_url):
    """返回 ({pdf 绝对地址: 名称}, [子栏目绝对地址])。"""
    documents = {}
    for href, label in PDF_ANCHOR.findall(html):
        name = clean_name(label)
        if name:
            documents[urljoin(page_url, href)] = name
    children = []
    for href in re.findall(r'href="([^"]+)"', html):
        path = urlsplit(urljoin(page_url, href)).path
        if COLLECTION.match(path):
            children.append(BASE + path)
    return documents, children


class BpicPropertyAdapter:
    key = 'bpic'

    def __init__(self, gateway):
        self.gateway = gateway

    async def _page(self, url):
        return await self.gateway.fetch_page(url, {'headers': BROWSER_HEADERS, 'render': 'never'})

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        queue = [f'{BASE}/{seed}/index.jhtml' for seed in SEEDS]
        visited, searched, failures = set(), [], []
        documents, order = {}, []

        while queue and len(visited) < MAX_PAGES:
            url = queue.pop(0)
            if url in visited:
                continue
            visited.add(url)
            try:
                page = await self._page(url)
            except Exception as error:
                failures.append({'url': url, 'productIds': all_ids,
                                 'message': f'渤海财险产品栏目读取失败：{error}'})
                continue
            searched.append(page['url'])
            found, children = parse_page(page['html'], page['url'])
            for pdf_url, name in found.items():
                if pdf_url in documents:
                    continue
                documents[pdf_url] = name
                order.append(pdf_url)
            for child in children:
                if child not in visited and child not in queue:
                    queue.append(child)

        if queue:
            failures.append({'url': BASE, 'productIds': all_ids,
                             'message': f'渤海财险子栏目还有 {len(queue)} 个未读'
                                        f'（已达单轮页数上限 {MAX_PAGES} 页）'})

        if not documents:
            return {
                'candidates': [], 'searchedPages': searched, 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': failures or [{'url': BASE, 'productIds': all_ids,
                                              'message': '渤海财险产品栏目未解析出任何 PDF'}],
            }

        index = build_index(products)
        candidates, found, titles = [], set(), set()
        for url in order:
            name = documents[url]
            matched = match_indexed(name, index) if products else []
            if products and not matched:
                continue
            ids = [product['id'] for product in matched]
            kind = doc_kind(name)
            signature = (name, kind)
            if signature in titles:
                found.update(ids)
                continue
            titles.add(signature)
            found.update(ids)
            candidates.append({
                'productIds': ids,
                'type': kind,
                'title': name,
                'downloadUrl': url,
                'sourcePageUrl': BASE,
                'sourceText': f'{name}（渤海财险）',
                'snapshotKind': 'html_excerpt',
                'snapshotHtml': f'<p data-name="{name}">{name}</p>',
            })

        # 有栏目没读到（或队列被上限截断）时，未命中的产品只能算 unsearched，
        # 不能当成「官网没有」。
        missing = [product['id'] for product in products if product['id'] not in found]
        unsearched = missing if failures else []
        return {
            'candidates': candidates,
            'searchedPages': searched,
            'searchedSalesStatuses': ['在售', '停售'],
            'searchedProductIds': [product['id'] for product in products
                                   if product['id'] in found] if failures else all_ids,
            'notFoundProductIds': [] if failures else missing,
            'unsearchedProductIds': unsearched,
            'pageFailures': failures,
        }
