"""富德生命人寿保险股份有限公司官网资料目录适配器。

「公开信息披露 - 基本信息 - 产品基本信息 - 在售/停售产品及变更信息」这一页
本身没有产品表格：

    https://www.sino-life.com/publicinfo/jbxx/cpjbxx/jycp/

表格由前端脚本 `$.ajax({url: '/global/ProductList.js', dataType: 'json'})` 一次性
灌进来，所以真正的目录是一个 JSON 文件：

    https://www.sino-life.com/global/ProductList.js

返回 692 条记录，每条一个产品，字段就是资料位：

    {"title": "富德生命附加意外住院每日补贴医疗保险",
     "tk": "/upload/clause/ylbx_2020039.pdf",      # 条款
     "cpsms": "/upload/clause/ylbx_2020039_cpsms.pdf",  # 产品说明书（另一套命名）
     "rate": "/upload/clause/ylbx_2020039_rate.pdf",    # 费率表
     "xjb": "/upload/clause/xjb/....pdf",               # 现金价值表
     "time": "2003/12", "status": "在售", "grade": "P1"}

实测字段出现次数：tk 689、rate 575、xjb 415、cpsms 376、cpsm 67、tk1/tk2 各 3
（tk1/tk2 是旧版条款）；在售 119、停售 573。说明书有两套字段名 cpsm / cpsms，
必须一起收，只认一个会漏掉六成说明书。

坑：`xjb`（现金价值全表）不是路径，而是 `1MjcyMzkxNjc1Njg2ODYz.rar` 这种裸文件名，
293 个 .rar + 122 个 .zip，既拼不出地址、也不是 PDF，直接跳过。所以这里只收「以 /
开头且以 .pdf 结尾」的值，其余字段值一律不认。

`Content-Type` 是 `application/javascript; charset=utf-8`，文件带 BOM，解析前要去掉。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import json
import re
from urllib.parse import urljoin

from .group_shared import BROWSER_HEADERS, build_index, match_indexed

BASE = 'https://www.sino-life.com'
LIST_URL = BASE + '/global/ProductList.js'
SOURCE_PAGE = BASE + '/publicinfo/jbxx/cpjbxx/jycp/'

# 字段 → 资料类型。tk1/tk2 是历史版本条款，一样按条款收。
# 只收 PDF 路径位；xjb 是裸 rar/zip 文件名，拼不出地址，见上文。
FIELDS = (('tk', 'clause'), ('tk1', 'clause'), ('tk2', 'clause'),
          ('cpsm', 'prospectus'), ('cpsms', 'prospectus'),
          ('rate', 'rate_table'))
LABELS = {'clause': '条款', 'prospectus': '产品说明书',
          'rate_table': '费率表', 'cash_value_table': '现金价值表'}


def parse_list(text):
    """返回 [{name, status, documents: [{kind, url, label}]}]。"""
    raw = (text or '').lstrip('\ufeff').strip()
    if not raw:
        raise ValueError('富德生命产品目录为空')
    data = json.loads(raw)
    if not isinstance(data, list):
        raise ValueError('富德生命产品目录格式不是数组')
    rows = []
    for item in data:
        if not isinstance(item, dict):
            continue
        name = re.sub(r'\s+', ' ', str(item.get('title') or '')).strip()
        if not name:
            continue
        documents, seen = [], set()
        for field, kind in FIELDS:
            value = item.get(field)
            if not isinstance(value, str):
                continue
            value = value.strip()
            if not value.startswith('/') or not value.lower().endswith('.pdf'):
                continue
            url = urljoin(BASE, value.strip())
            if url in seen:
                continue
            seen.add(url)
            documents.append({'kind': kind, 'url': url,
                              'label': LABELS[kind]})
        rows.append({'name': name,
                     'status': '在售' if item.get('status') == '在售' else '停售',
                     'documents': documents})
    return rows


class FundeLifeAdapter:
    key = 'fundelife'

    def __init__(self, gateway):
        self.gateway = gateway

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        try:
            page = await self.gateway.fetch_page(LIST_URL, {'headers': BROWSER_HEADERS,
                                                            'render': 'never'})
            rows = parse_list(page['html'])
        except Exception as error:
            return {
                'candidates': [], 'searchedPages': [], 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': [{'url': LIST_URL,
                                  'message': f'富德生命产品目录读取失败：{error}',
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
            for document in row['documents']:
                dedupe = (document['url'], document['kind'], tuple(ids))
                if dedupe in seen:
                    continue
                seen.add(dedupe)
                candidates.append({
                    'productIds': ids,
                    'type': document['kind'],
                    'title': f"{row['name']} {document['label']}".strip(),
                    'downloadUrl': document['url'],
                    'sourcePageUrl': SOURCE_PAGE,
                    'sourceText': f"{row['name']}（富德生命，{row['status']}）",
                    'snapshotKind': 'api_response',
                    'snapshotHtml': '<pre>' + json.dumps(
                        {'title': row['name'], 'status': row['status']},
                        ensure_ascii=False) + '</pre>',
                })

        not_found = [product['id'] for product in products if product['id'] not in found]
        return {
            'candidates': candidates,
            'searchedPages': [SOURCE_PAGE],
            'searchedSalesStatuses': ['在售', '停售'],
            'searchedProductIds': all_ids,
            'notFoundProductIds': not_found,
            'unsearchedProductIds': [],
            'pageFailures': [],
        }
