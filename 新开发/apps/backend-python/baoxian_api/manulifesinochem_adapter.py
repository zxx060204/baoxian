"""中宏人寿保险有限公司官网资料目录适配器。

「信息披露 - 基本信息 - 产品基本信息」是一整页静态长页（1.4MB）：

    https://www.manulife-sinochem.com/public-information/basic/product

页面按「主险 / 附加险 × 在售 / 停售 / 已停用历史版本」切成若干段，每段一个标题
`div.faq-subtitle[cms:tree=...]`，段内是一串 `div.item`：

    <div class="item">
      <div class="item-left">中宏宏嘉利终身寿险（万能型）{中宏人寿[2026]终身寿险042号}</div>
      <div class="item-right">
        <div class="preview-item"><a href="/html/zh/static/attach/1795048142908/KUL-2026-042-terms.pdf">条款</a></div>
        <div class="download-item"><a href="....zip">其他相关材料</a></div>
        <span>产品分类：P3</span>
      </div>
    </div>

产品名后面带着「{中宏人寿[2026]终身寿险042号}」这种备案号后缀，匹配前要剥掉。
资料位只有两个：条款（PDF，854 个）和「其他相关材料」（zip 打包，849 个）。
zip 不是 PDF，下载器只认 `%PDF-`，收进来就是一批必然失败的记录，所以只收条款。

页面没有分页，一次请求拿全；段标题决定在售 / 停售，历史版本按停售处理。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import re

from bs4 import BeautifulSoup

from .company_adapter import detect_type
from .group_shared import BROWSER_HEADERS, build_index, match_indexed

PAGE = 'https://www.manulife-sinochem.com/public-information/basic/product'
BASE = 'https://www.manulife-sinochem.com'
REGISTRY = re.compile(r'\{[^{}]*\}\s*$')
LABELS = {'clause': '条款', 'prospectus': '产品说明书',
          'rate_table': '费率表', 'cash_value_table': '现金价值表'}


def product_name(value):
    """去掉「{中宏人寿[2026]终身寿险042号}」备案号后缀。"""
    name = re.sub(r'\s+', ' ', value or '').strip()
    return REGISTRY.sub('', name).strip()


def parse_page(html):
    """返回 [{name, status, kind, url, label}]，一条一个文件，按 URL 去重。"""
    soup = BeautifulSoup(html or '', 'html.parser')
    rows, seen = [], set()
    for subtitle in soup.select('.faq-subtitle'):
        title = subtitle.get_text(' ', strip=True)
        content = subtitle.find_next_sibling('div', class_='faq-content')
        if content is None:
            continue
        # 「主险在售产品历史版本（已停用）」标题里同时有「在售」和「已停用」，
        # 按「已停用 / 历史版本」优先判停售：已停用的产品不能再卖。
        off = ('停售' in title) or ('历史版本' in title) or ('已停用' in title)
        status = '停售' if off else '在售'
        for item in content.select('.item'):
            left = item.select_one('.item-left')
            if left is None:
                continue
            name = product_name(left.get_text(' ', strip=True))
            if not name:
                continue
            for anchor in item.select('.preview-item a[href]'):
                label = anchor.get_text(' ', strip=True)
                kind = detect_type(label)
                if not kind:
                    continue
                href = (anchor.get('href') or '').strip()
                if not href.lower().endswith('.pdf'):
                    continue
                url = href if href.startswith('http') else BASE + href
                dedupe = (url, kind, name)
                if dedupe in seen:
                    continue
                seen.add(dedupe)
                rows.append({'name': name, 'status': status, 'kind': kind,
                             'label': LABELS.get(kind, label), 'url': url})
    return rows


class ManulifeSinochemAdapter:
    key = 'manulifesinochem'

    def __init__(self, gateway):
        self.gateway = gateway

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        try:
            page = await self.gateway.fetch_page(PAGE, {'headers': BROWSER_HEADERS,
                                                        'render': 'never'})
            rows = parse_page(page['html'])
        except Exception as error:
            return {
                'candidates': [], 'searchedPages': [], 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': [{'url': PAGE,
                                  'message': f'中宏人寿产品目录读取失败：{error}',
                                  'productIds': all_ids}],
            }
        if not rows:
            return {
                'candidates': [], 'searchedPages': [PAGE], 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': [{'url': PAGE, 'message': '中宏人寿目录页未解析出任何资料条目',
                                  'productIds': all_ids}],
            }

        index = build_index(products)
        candidates, found, seen = [], set(), set()
        for row in rows:
            matched = match_indexed(row['name'], index)
            if not matched:
                continue
            ids = [product['id'] for product in matched]
            found.update(ids)
            dedupe = (row['url'], row['kind'], tuple(ids))
            if dedupe in seen:
                continue
            seen.add(dedupe)
            candidates.append({
                'productIds': ids,
                'type': row['kind'],
                'title': f"{row['name']} {row['label']}".strip(),
                'downloadUrl': row['url'],
                'sourcePageUrl': PAGE,
                'sourceText': f"{row['name']}（中宏人寿，{row['status']}）",
                'snapshotKind': 'html_excerpt',
                'snapshotHtml': f'<p data-name="{row["name"]}" data-status="{row["status"]}">'
                                f'{row["label"]}</p>',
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
