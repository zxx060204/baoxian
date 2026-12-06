"""建信人寿保险股份有限公司官网资料目录适配器。

「公开信息披露 - 产品基本信息」是一个一次性渲染完的静态长页：

    https://www.ccb-life.com.cn/html/6182/3131/index.html

整页 1.4 MB，469 个产品（在售 101、停售 368），1273 个 PDF 全写在 HTML 里，不需要
分页、不需要接口、不需要浏览器。每个产品是一个 <p>，资料用 data-* 承载：

    <p data-type="在售" data-cl="意外伤害险" data-sj="2026-11-10"
       data-name="建信人寿指定场所团体意外伤害保险">
        <a href="/html/6182/static/attach/....pdf">产品条款</a>
        <a href="/html/6182/static/attach/....pdf">产品说明</a>
        <a href="/html/6182/static/attach/....pdf">费率表</a>
        <a href="/html/6182/static/attach/....pdf">现金价值表</a>
    </p>

四个资料位正好覆盖条款 / 产品说明书 / 费率表 / 现金价值表，是全清单里资料最全的一家。
页内还有被注释掉的模板 <a>（th:href 占位），解析前先剥注释，避免把模板串当真链接。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import re
from urllib.parse import urljoin

from .company_adapter import detect_type
from .group_shared import BROWSER_HEADERS, build_index, match_indexed

PAGE = 'https://www.ccb-life.com.cn/html/6182/3131/index.html'
COMPANY_PREFIXES = ('建信人寿保险股份有限公司', '建信人寿')
LABELS = {'clause': '产品条款', 'prospectus': '产品说明',
          'rate_table': '费率表', 'cash_value_table': '现金价值表'}

COMMENT = re.compile(r'<!--.*?-->', re.S)
BLOCK = re.compile(r'<p\b([^>]*\bdata-name="[^"]*"[^>]*)>(.*?)</p>', re.S)
ATTR = re.compile(r'data-(type|cl|sj|name)="([^"]*)"')
DOC = re.compile(r'<a\b[^>]*href="([^"]+\.pdf)"[^>]*>(.*?)</a>', re.I | re.S)


def product_name(value):
    name = re.sub(r'\s+', ' ', value or '').strip()
    for prefix in COMPANY_PREFIXES:
        if name.startswith(prefix):
            return name[len(prefix):].strip(' -—')
    return name


def parse_page(html):
    """把整页拆成 [{name, type, category, date, documents}]。"""
    rows = []
    for attributes, inner in BLOCK.findall(COMMENT.sub('', html)):
        attr = dict(ATTR.findall(attributes))
        name = product_name(attr.get('name') or '')
        if not name:
            continue
        documents = []
        for href, label in DOC.findall(inner):
            text = re.sub(r'<[^>]+>', '', label).strip()
            kind = detect_type(text)
            if not kind:
                continue
            documents.append({'kind': kind, 'url': urljoin(PAGE, href), 'label': text})
        rows.append({'name': name,
                     'status': (attr.get('type') or '').strip(),
                     'category': (attr.get('cl') or '').strip(),
                     'date': (attr.get('sj') or '').strip(),
                     'documents': documents})
    return rows


class CcbLifeAdapter:
    key = 'ccblife'

    def __init__(self, gateway):
        self.gateway = gateway

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        try:
            page = await self.gateway.fetch_page(PAGE, {'headers': BROWSER_HEADERS, 'render': 'never'})
            rows = parse_page(page['html'])
        except Exception as error:
            return {
                'candidates': [], 'searchedPages': [], 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': [{'url': PAGE, 'message': f'建信人寿产品目录读取失败：{error}',
                                  'productIds': all_ids}],
            }
        if not rows:
            return {
                'candidates': [], 'searchedPages': [PAGE], 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': [{'url': PAGE, 'message': '建信人寿目录页未解析出任何产品条目',
                                  'productIds': all_ids}],
            }

        index = build_index(products)
        candidates, seen, found = [], set(), set()
        for row in rows:
            matched = match_indexed(row['name'], index)
            if not matched:
                continue
            ids = [product['id'] for product in matched]
            documents = row['documents']
            if not documents:
                continue
            found.update(ids)
            source = '，'.join(part for part in (row['category'], row['status']) if part)
            for document in documents:
                dedupe = (document['url'], document['kind'], tuple(ids))
                if dedupe in seen:
                    continue
                seen.add(dedupe)
                candidates.append({
                    'productIds': ids,
                    'type': document['kind'],
                    'title': f"{row['name']} {document['label']}".strip(),
                    'downloadUrl': document['url'],
                    'sourcePageUrl': PAGE,
                    'sourceText': f"{row['name']}（建信人寿，{source}）",
                    'snapshotKind': 'html_excerpt',
                    'snapshotHtml': f'<p data-type="{row["status"]}" data-cl="{row["category"]}" '
                                    f'data-sj="{row["date"]}">{row["name"]}</p>',
                })

        not_found = [product['id'] for product in products if product['id'] not in found]
        return {
            'candidates': candidates,
            'searchedPages': [PAGE],
            'searchedSalesStatuses': ['在售', '停售'],
            'searchedProductIds': all_ids,
            'notFoundProductIds': not_found,
            'unsearchedProductIds': [],
            'pageFailures': [],
        }
