"""工银安盛人寿保险有限公司官网资料目录适配器。

「公开信息披露 - 基本信息 - 产品基本信息」是一个 773KB 的静态长页：

    https://www.icbc-axa.com/public/public_base/public_base_3/publicIndex.jsp

页面按「在售保险产品 / 停售保险产品」分成两个 .product-detail 区块，每块一张
table.salesOnlineTable，每行一个产品：

    <tr class="salesOnlineContent">
      <td>工银安盛人寿上海医保账户医疗保险</td>
      <td class="optionsManger">请选择
        <div class="chooseSalesOption">
          <p><a href="/attachmentDir/file/202305/231946049uq7.pdf">产品条款</a></p>
          <p><a href="/attachmentDir/file/202305/231946427yr6.pdf">产品费率表</a></p>
          <p><a href="/attachmentDir/file/202402/291008353v3q.pdf">产品说明/产品说明书</a></p>
        </div>
      </td>
      <td>历史版本（同样是下拉，条目更多）</td>
    </tr>

实测在售 144 行、停售 445 行，共 1660 个 PDF。资料标签有五种：产品条款、产品费率表、
产品现金价值表、产品说明书（含「产品说明/产品说明书」写法）、产品分类分级——最后一种
是分级说明，不是产品文件，跳过。历史版本下拉里的旧版条款一并收，按 URL 去重。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import re
from urllib.parse import urljoin

from .company_adapter import detect_type
from .group_shared import BROWSER_HEADERS, build_index, match_indexed

PAGE = 'https://www.icbc-axa.com/public/public_base/public_base_3/publicIndex.jsp'
BASE = 'https://www.icbc-axa.com'
COMPANY_PREFIXES = ('工银安盛人寿保险有限公司', '工银安盛人寿', '工银安盛')
# 只认这四类；「产品分类分级」不是产品文件。
SKIP_LABELS = ('分类', '分级')

# 用标题切段而不是按 .product-detail 切：第二段的 div class 与第一段不同，
# 按 class 切只会拿到「在售」那一段，停售产品会被静默漏掉。
TITLE = re.compile(r'<div class="product-detail-title">(.*?)</div>', re.S)
ROW = re.compile(r'<tr class="salesOnlineContent">(.*?)</tr>', re.S)
CELL = re.compile(r'<td[^>]*>(.*?)</td>', re.S)
ANCHOR = re.compile(r'<a\b[^>]*href="([^"]+\.pdf)"[^>]*>(.*?)</a>', re.I | re.S)


def product_name(value):
    name = re.sub(r'\s+', ' ', value or '').strip()
    for prefix in COMPANY_PREFIXES:
        if name.startswith(prefix):
            return name[len(prefix):].strip(' -—')
    return name


def parse_page(html):
    """返回 [{name, status, kind, url, label}]，一行一个文件。"""
    rows = []
    marks = [(match.start(), match.end(), re.sub(r'<[^>]+>', '', match.group(1)).strip())
             for match in TITLE.finditer(html)]
    for index, (_, end, title) in enumerate(marks):
        stop = marks[index + 1][0] if index + 1 < len(marks) else len(html)
        body = html[end:stop]
        status = '停售' if '停售' in title else '在售'
        for row in ROW.findall(body):
            cells = CELL.findall(row)
            if not cells:
                continue
            name = product_name(re.sub(r'<[^>]+>', '', cells[0]))
            if not name:
                continue
            for href, label in ANCHOR.findall(row):
                text = re.sub(r'<[^>]+>', '', label).strip()
                if not text or any(skip in text for skip in SKIP_LABELS):
                    continue
                kind = detect_type(text)
                if not kind:
                    continue
                rows.append({'name': name, 'status': status, 'kind': kind,
                             'url': urljoin(BASE, href), 'label': text})
    return rows


class IcbcAxaAdapter:
    key = 'icbcaxa'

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
                'pageFailures': [{'url': PAGE, 'message': f'工银安盛产品目录读取失败：{error}',
                                  'productIds': all_ids}],
            }
        if not rows:
            return {
                'candidates': [], 'searchedPages': [PAGE], 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': [{'url': PAGE, 'message': '工银安盛目录页未解析出任何资料条目',
                                  'productIds': all_ids}],
            }

        index = build_index(products)
        candidates, seen, found = [], set(), set()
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
                'sourceText': f"{row['name']}（工银安盛，{row['status']}）",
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
