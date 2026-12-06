"""泰康人寿保险有限责任公司官网资料目录适配器。

「公开信息披露 - 基本信息 - 产品信息 - 产品基本信息」是一个 1.9MB 的静态长页：

    https://www.taikanglife.com/publicinfonew/basicnew/pubproduct/commonprodinfonew/list_542_1.html

整页没有分页，在售与停售是同一页里的两张表：

    <table id="tb_tab_1">  在售产品
    <table id="tb_tab_2">  停售产品（2010-06-12 以来的停售产品）

每行一个产品，资料放在该行的 <select> 里，每个文件是一个 <option>：

    <option name="2652" productName="泰康长乐金生（尊享C）年金保险（分红型）"
            fileType="clause" enabled="Y"
            value="https://www.taikanglife.com/uploader/pubProductFile/....pdf">产品条款</option>

fileType 四值：clause 条款、direction 产品说明书、rate 费率表、cashValue 现金价值全表。
实测 3281 个文件（条款 1078、费率 931、说明书 671、现金价值 601），覆盖 526 个产品。

按 option 解析而不是按表格列解析：产品名、资料类型、地址都在 option 属性上，比数格子稳。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import re

from .group_shared import BROWSER_HEADERS, build_index, match_indexed

PAGE = ('https://www.taikanglife.com/publicinfonew/basicnew/pubproduct/'
        'commonprodinfonew/list_542_1.html')
COMPANY_PREFIXES = ('泰康人寿保险有限责任公司', '泰康人寿', '泰康')
KIND_BY_FILETYPE = {'clause': 'clause', 'direction': 'prospectus',
                    'rate': 'rate_table', 'cashValue': 'cash_value_table'}
LABELS = {'clause': '产品条款', 'prospectus': '产品说明书',
          'rate_table': '产品费率表', 'cash_value_table': '产品现金价值全表'}

TABLE = re.compile(r'<table id="tb_tab_(\d)"[^>]*>(.*?)</table>', re.S)
OPTION = re.compile(r'<option\b([^>]*)>(.*?)</option>', re.S)
ATTR = re.compile(r'(\w[\w-]*)="([^"]*)"')


def product_name(value):
    name = re.sub(r'\s+', ' ', value or '').strip()
    for prefix in COMPANY_PREFIXES:
        if name.startswith(prefix):
            return name[len(prefix):].strip(' -—')
    return name


def parse_page(html):
    """返回 [{name, status, kind, url, label}]，一条 option 一行。"""
    rows = []
    for tab, body in TABLE.findall(html):
        status = '在售' if tab == '1' else '停售'
        for attributes, label in OPTION.findall(body):
            attr = dict(ATTR.findall(attributes))
            file_type = attr.get('fileType') or ''
            kind = KIND_BY_FILETYPE.get(file_type)
            url = (attr.get('value') or '').strip()
            if not kind or not url.lower().split('?')[0].endswith('.pdf'):
                continue
            name = product_name(attr.get('productName'))
            if not name:
                continue
            text = re.sub(r'<[^>]+>', '', label).strip() or LABELS[kind]
            rows.append({'name': name, 'status': status, 'kind': kind,
                         'url': url, 'label': text})
    return rows


class TaikangLifeAdapter:
    key = 'taikanglife'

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
                'pageFailures': [{'url': PAGE, 'message': f'泰康人寿产品目录读取失败：{error}',
                                  'productIds': all_ids}],
            }
        if not rows:
            return {
                'candidates': [], 'searchedPages': [PAGE], 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': [{'url': PAGE, 'message': '泰康人寿目录页未解析出任何资料条目',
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
                'sourceText': f"{row['name']}（泰康人寿，{row['status']}）",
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
