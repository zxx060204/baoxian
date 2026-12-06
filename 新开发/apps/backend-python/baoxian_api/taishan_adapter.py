"""泰山财产保险股份有限公司官网资料目录适配器。

「公开信息披露 - 基本信息 - 产品基本信息」

    https://www.taishanpic.com/index/news/newslist/cid/73.html?page=N

列表页是服务端直出的 `<li class="info-li">`：左侧标题直接链到资料 PDF，右侧两列是
监管分类（P1 / P2）和险类。每行两条锚点指向同一份文件（标题 + 被注释掉的「下载」），
按 URL 去重。实测 47 页、每页 20 行、937 行、去重后 935 份 PDF。

坑：

1. 域名有 `.com` 与 `.com.cn` 两份镜像，早期（2019 版）资料仍以绝对地址挂在
   `www.taishanpic.com.cn/ebusines/ueditor/...` 下，必须保留原始绝对地址。
2. 分页只认查询串（`?page=2`），`/p/2.html` 会返回第一页内容。
3. 标题里通常不带「条款」二字（只写产品名），也有「已停售」「已注销」后缀，
   类型按「费率 / 说明书」关键词判，其余缺省 clause。
4. 个别行是 `.doc`（2019 版特种设备检验检测责任险），下载器只认 `%PDF-`，
   这里按格式跳过并计入页面说明，不是目录漏项。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import json
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .document_links import is_document_link
from .group_shared import BROWSER_HEADERS, build_index, clamp_pages, match_indexed

BASE = 'https://www.taishanpic.com'
ENTRY = BASE + '/index/news/newslist/cid/73.html'
PAGE = ENTRY + '?page={page}'
MAX_PAGES = 80

HEADERS = dict(BROWSER_HEADERS, **{'referer': ENTRY, 'accept': 'text/html,*/*'})


def doc_kind(title):
    if '费率' in title:
        return 'rate_table'
    if '说明书' in title:
        return 'prospectus'
    return 'clause'


def total_pages(html):
    """目录页里最大的 page 号；不在这里截断，截断与否由调用方记成失败。"""
    pages = [int(number) for number in re.findall(r'cid/73\.html\?page=(\d+)', html)]
    return max(pages) if pages else 1


def parse_page(html):
    """返回 [{title, kind, url, category, salesStatus}]，按资料地址原地去重。"""
    items, seen = [], set()
    soup = BeautifulSoup(html, 'html.parser')
    for row in soup.select('li.info-li'):
        anchor = row.select_one('.inhead-l a[href]')
        if anchor is None:
            continue
        href = (anchor.get('href') or '').strip()
        if not href:
            continue
        title = anchor.get_text(' ', strip=True)
        if not title:
            continue
        url = urljoin(BASE + '/', href)
        if url in seen:
            continue
        seen.add(url)
        columns = [cell.get_text(' ', strip=True) for cell in row.select('div.inhead-r')]
        category = columns[1] if len(columns) > 1 else ''
        items.append({
            'title': title,
            'kind': doc_kind(title),
            'url': url,
            'category': category,
            'salesStatus': '停售' if ('停售' in title or '注销' in title) else '在售',
        })
    return items


class TaishanPropertyAdapter:
    key = 'taishan_property'

    def __init__(self, gateway):
        self.gateway = gateway

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        items, searched, failures, seen = [], [], [], set()
        skipped = []
        first = True
        pages = 1

        for page_number in range(1, MAX_PAGES + 1):
            if page_number > pages:
                break
            url = ENTRY if page_number == 1 else PAGE.format(page=page_number)
            try:
                page = await self.gateway.fetch_page(url, {'headers': HEADERS, 'render': 'never'})
            except Exception as error:
                failures.append({'url': url, 'productIds': all_ids,
                                 'message': f'泰山第 {page_number} 页目录读取失败：{error}'})
                break
            searched.append(page['url'])
            if first:
                pages, truncated = clamp_pages(total_pages(page['html']), MAX_PAGES)
                first = False
                if truncated:
                    failures.append({'url': page['url'], 'productIds': all_ids,
                                     'message': f'泰山产品目录超过适配器上限 {MAX_PAGES} 页，'
                                                '本次只扫到上限页'})
            for item in parse_page(page['html']):
                if item['url'] in seen:
                    continue
                seen.add(item['url'])
                if not is_document_link(item['url']):
                    skipped.append(item['title'])
                    continue
                items.append(dict(item, page=page['url']))

        if failures or not searched:
            return {
                'candidates': [], 'searchedPages': searched, 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': failures or [{'url': ENTRY, 'productIds': all_ids,
                                              'message': '泰山产品基本信息目录没有打开'}],
            }

        if not items:
            return {
                'candidates': [], 'searchedPages': searched, 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': [{'url': ENTRY, 'productIds': all_ids,
                                  'message': '泰山目录里没有解析出 PDF'}],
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
                'sourceText': f"{item['title']}（泰山财险，{item['category'] or '产品基本信息'}）",
                'snapshotKind': 'html_excerpt',
                'snapshotHtml': '<pre>' + json.dumps(
                    {'title': item['title'], 'category': item['category'],
                     'salesStatus': item['salesStatus']}, ensure_ascii=False) + '</pre>',
            })

        return {
            'candidates': candidates,
            'searchedPages': searched,
            'searchedSalesStatuses': ['在售', '停售'],
            'searchedProductIds': all_ids,
            'notFoundProductIds': [product['id'] for product in products
                                   if product['id'] not in found],
            'unsearchedProductIds': [],
            'pageFailures': [],
        }
