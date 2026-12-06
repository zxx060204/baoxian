"""渲染型目录适配器：给「必须浏览器渲染才能看到列表」的站点用的通用实现。

华泰、太保、中华这类站点的目录是静态 HTML，用 CompanyAdapter 顺着链接爬即可；
但集团站里还有一批是前端渲染（Nuxt/Vue/Vite）：纯 HTTP 拿到的是空壳，产品与披露
栏目要浏览器执行脚本后才出现。这类站点一次性写死解析逻辑不划算——它们的共同点
只是「页面渲染出来之后，条款/费率/说明书就是几个 <a href=...pdf>」。

所以这里把共性抽出来：给定若干入口页（+ 每页的渲染等待条件），渲染 → 抽文件链接
→ 按文件名判类型 → 与在库产品对齐。站点差异只在 `pages` 这张表里。
"""

from urllib.parse import unquote, urljoin

import re

from bs4 import BeautifulSoup

from .company_adapter import detect_type
from .group_shared import match_products, text_of

FILE_HINTS = ('.pdf',)
# 列表里的链接文字常常只是「下载」，真正的产品名在文件名里。
GENERIC_TEXTS = ('下载', '点击下载', '查看', '详情', '附件', '预览', 'pdf', 'PDF')


def _looks_like_file(url):
    lowered = unquote(url).lower()
    return any(hint in lowered for hint in FILE_HINTS)


def _filename(url):
    unquoted = unquote(url)
    name = unquoted.split('?')[0].rstrip('/').rsplit('/', 1)[-1]
    if not name.lower().endswith('.pdf'):
        # 下载脚本形态：downfile.jsp?classid=0&showname=xxx条款.pdf，真名在查询串里。
        found = re.search(r'([^/=&]+\.pdf)', unquoted, re.I)
        if found:
            name = found.group(1)
    return name or url


def _readable_title(text, url):
    value = (text or '').strip()
    if not value or value in GENERIC_TEXTS:
        return _filename(url)
    return value


def extract_documents(html, base_url):
    """从渲染后的 HTML 里抽出「可能是条款/费率/说明书/现金价值」的文件链接。"""
    soup = BeautifulSoup(html, 'html.parser')
    documents, seen = [], set()
    for anchor in soup.find_all('a', href=True):
        href = (anchor.get('href') or '').strip()
        if not href or href.startswith(('javascript:', '#')):
            continue
        url = urljoin(base_url, href)
        if not _looks_like_file(url) or url in seen:
            continue
        text = text_of(anchor)
        row = anchor.find_parent('tr')
        context = text or (text_of(row) if row is not None else '')
        title = _readable_title(context, url)
        kind = detect_type(context) or detect_type(title)
        if not kind:
            continue
        seen.add(url)
        documents.append({'url': url, 'title': title, 'kind': kind})
    return documents


class RenderedCatalogAdapter:
    """站点差异只在 pages：入口页、渲染等待条件、可选的翻页。

    pages 每项支持：
      url     入口页
      label   报告里用的栏目名
      options 传给 gateway 的 renderOptions（waitForSelector / waitForResponse /
              waitForIdleMs / scrollToBottom / capture）
    """

    key = ''
    site_name = ''
    pages = ()
    render_options = {}

    def __init__(self, gateway):
        self.gateway = gateway

    def seeds(self, company):
        # 只认运营显式配置的「资料入口」；officialSiteUrl 对这类站点是门户首页，
        # 渲染它只会得到一堆导航链接，所以不让它覆盖适配器里已核实的栏目地址。
        url = (company or {}).get('documentEntryUrl')
        if url:
            return [{'url': url, 'label': '公司配置入口'}]
        return [dict(page) for page in self.pages]

    async def discover_documents(self, company, products):
        candidates, searched, failures = [], [], []
        matched_ids, seen = set(), set()
        unmatched = []
        for seed in self.seeds(company):
            url = seed['url']
            label = seed.get('label') or url
            options = {**self.render_options, **(seed.get('options') or {}),
                       'capture': (seed.get('options') or {}).get('capture')
                       or (self.render_options.get('capture') or [])}
            try:
                page = await self.gateway.fetch_page(
                    url, {'render': 'always', 'renderOptions': options})
            except Exception as error:
                failures.append({'url': url, 'message': f'{self.site_name}{label}：浏览器渲染失败：{error}'})
                continue
            searched.append(page['url'])
            documents = extract_documents(page['html'], page['url'])
            if not documents:
                failures.append({'url': page['url'],
                                 'message': f'{self.site_name}{label}：页面已渲染，'
                                            f'但没有找到条款 / 费率表 / 说明书 / 现金价值文件链接'})
                continue
            for document in documents:
                matches = match_products(document['title'], products)
                if not matches:
                    if document['title'] not in unmatched:
                        unmatched.append(document['title'])
                    continue
                ids = [product['id'] for product in matches]
                dedupe = (document['url'], document['kind'], tuple(ids))
                if dedupe in seen:
                    continue
                seen.add(dedupe)
                matched_ids.update(ids)
                candidates.append({
                    'productIds': ids,
                    'type': document['kind'],
                    'title': document['title'],
                    'downloadUrl': document['url'],
                    'sourcePageUrl': page['url'],
                    'sourceText': document['title'],
                    'snapshotHtml': page['html'],
                })
        if not candidates and searched and unmatched:
            failures.append({'url': searched[0],
                             'message': f'{self.site_name}：已渲染 {len(searched)} 页，'
                                        f'找到 {len(unmatched)} 份条款类文件但均未匹配在库产品，'
                                        f'例如：{"、".join(unmatched[:3])}'})
        product_ids = [product['id'] for product in products]
        not_found = [product_id for product_id in product_ids if product_id not in matched_ids]
        return {
            'candidates': candidates,
            'searchedPages': searched,
            'searchedSalesStatuses': [],
            'searchedProductIds': [product_id for product_id in product_ids if product_id in matched_ids],
            # 一页都没渲染成功时不能把产品标成「没找到」——那是「没查到」，责任在站点不在数据。
            'notFoundProductIds': [] if not searched else not_found,
            'unsearchedProductIds': [] if searched else product_ids,
            'pageFailures': failures,
        }
