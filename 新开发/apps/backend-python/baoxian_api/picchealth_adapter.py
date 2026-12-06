"""中国人民健康保险股份有限公司（人保健康）官网资料目录适配器。

人保健康的产品材料在「公开信息披露 - 保险产品基本信息」栏目，按在售 / 停售两个
分类发布。两张页面本身只是壳，数据由同一套 JSON 接口一次性返回全部记录
（前端按每页 10 条自行分页），所以适配器直接读接口，不解析页面 DOM：

    GET /picchealth/json/contentList.json?categoryId=83&pageSize=1000&pageIndex=1
    categoryId 83 = 在售保险产品，84 = 停售保险产品

记录的五个资料字段直接对应四类材料，附件路径是站内相对路径：

    productPayment      产品条款      -> clause
    productInstructions 产品说明书    -> prospectus
    productDesc         产品说明      -> prospectus
    schedule            费率表        -> rate_table
    cash                现金价值表    -> cash_value_table

`isflag=true` 表示官网对这份现金价值表同时提供在线查询，但 `cash` 字段本身仍是
PDF 路径，按 PDF 收集即可，不因此丢弃；来源文字里会标注「另有在线查询」。

与同集团的人保寿险（picclife.com）目录结构完全不同，因此单独成模块，不共用
站点配置，也不共用解析逻辑。适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import html
import json
from urllib.parse import urlencode

from .company_adapter import normalize_text

ENDPOINT = 'https://www.picchealth.com/picchealth/json/contentList.json'
ASSET_PREFIX = 'https://www.picchealth.com/picchealth/webfile/'
CATEGORIES = (
    ('在售', '83', {'on_sale'}),
    ('停售', '84', {'stopped', 'off_sale', 'disabled'}),
)
DOCUMENTS = (
    ('productPayment', 'clause', '产品条款'),
    ('productInstructions', 'prospectus', '产品说明书'),
    ('productDesc', 'prospectus', '产品说明'),
    ('schedule', 'rate_table', '费率表'),
    ('cash', 'cash_value_table', '现金价值表'),
)
PAGE_SIZE = 1000


def _asset_url(path):
    return ASSET_PREFIX + path.strip().lstrip('/')


def _is_online_cash_value(row):
    return str(row.get('isflag')).lower() == 'true'


class PiccHealthAdapter:
    key = 'picchealth'

    def __init__(self, gateway):
        self.gateway = gateway

    async def discover_documents(self, company, products):
        candidates, searched, failures = [], [], []
        searched_statuses, searched_ids, found = [], set(), set()
        seen = set()
        searchable_statuses = {status for _, _, statuses in CATEGORIES for status in statuses}
        for title, category_id, accepted in CATEGORIES:
            status_products = [product for product in products if product.get('salesStatus') in accepted]
            if not status_products:
                continue
            status_ids = [product['id'] for product in status_products]
            url = ENDPOINT + '?' + urlencode({'categoryId': category_id, 'title': '',
                                              'pageSize': PAGE_SIZE, 'pageIndex': 1})
            try:
                page = await self.gateway.fetch_page(url)
                rows = json.loads(page['html'])
                if not isinstance(rows, list):
                    raise ValueError('目录响应不是列表')
            except Exception as error:
                failures.append({'url': url, 'message': f'人保健康{title}目录读取失败：{error}',
                                 'productIds': status_ids})
                continue
            searched.append(page['url'])
            if title not in searched_statuses:
                searched_statuses.append(title)
            searched_ids.update(status_ids)
            if len(rows) >= PAGE_SIZE:
                failures.append({'url': url, 'message': f'人保健康{title}目录返回 {len(rows)} 条，可能被单次上限截断',
                                 'productIds': status_ids})
            for row in rows:
                if not isinstance(row, dict) or not isinstance(row.get('title'), str):
                    continue
                matched = [product for product in status_products
                           if normalize_text(product['name']) == normalize_text(row['title'])]
                if not matched:
                    continue
                ids = [product['id'] for product in matched]
                found.update(ids)
                context = f"{row['title']}（人保健康{title}"
                if row.get('stopDate'):
                    context += f"，停售时间 {row['stopDate']}"
                context += '）'
                for field, kind, label in DOCUMENTS:
                    raw = row.get(field)
                    if not isinstance(raw, str) or not raw.strip():
                        continue
                    target = _asset_url(raw)
                    dedupe = (target, kind, tuple(ids))
                    if dedupe in seen:
                        continue
                    seen.add(dedupe)
                    source_text = f'{context}：{field}'
                    if field == 'cash' and _is_online_cash_value(row):
                        source_text += '（另有在线查询）'
                    candidates.append({
                        'productIds': ids,
                        'type': kind,
                        'title': f"{row['title']} {label}",
                        'downloadUrl': target,
                        'sourcePageUrl': page['url'],
                        'snapshotKind': 'api_response',
                        'sourceText': source_text,
                        'snapshotHtml': '<pre>' + html.escape(page['html'], quote=False) + '</pre>',
                    })
        unsearched = [product['id'] for product in products
                      if product.get('salesStatus') not in searchable_statuses]
        return {
            'candidates': candidates,
            'searchedPages': searched,
            'searchedSalesStatuses': searched_statuses,
            'searchedProductIds': [product['id'] for product in products if product['id'] in searched_ids],
            'notFoundProductIds': [product['id'] for product in products
                                   if product['id'] in searched_ids
                                   and product['id'] not in found
                                   and all(product['id'] not in failure.get('productIds', []) for failure in failures)],
            'unsearchedProductIds': unsearched,
            'pageFailures': failures,
        }
