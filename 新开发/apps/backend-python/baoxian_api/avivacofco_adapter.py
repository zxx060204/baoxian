"""中英人寿保险有限公司官网资料目录适配器。

「公开信息披露 - 基本信息 - 产品信息」下四个栏目，全部是静态分页列表：

    /website/xxzx/gkxxpl/gsjbxx/grbxcpxx/zscpxx/list-N.shtml    个人·在售
    /website/xxzx/gkxxpl/gsjbxx/grbxcpxx/tscpxx/list-N.shtml    个人·停售
    /website/xxzx/gkxxpl/gsjbxx/ttbxtk/tx_zscpxx/list-N.shtml   团体·在售
    /website/xxzx/gkxxpl/gsjbxx/ttbxtk/tx_tscpxx/list-N.shtml   团体·停售

每页一张表，表格行的第一格是产品名，第四格的下拉里是四个 `getPDF3(...)` 调用：

    <a onclick="getPDF3('L_864029_TK','中英人寿鑫福长盈两全保险（分红型）','','条款','')">条款</a>

`getPDF3` 的实现就在页面内联脚本里，规则很简单：

    /static/pdf/product/{产品名}_{资料类型}.pdf
    有多版本时再加 _{生效日期}.pdf

所以不需要点开菜单，也不需要浏览器，按产品名 + 类型直接拼地址即可（中文文件名要
percent-encode）。四类文件的文件名分别是 条款 / 产品说明书 / 费率表 / 现金价值表。

分页没有「尾页」标记，超出末页直接 404，所以逐页抓到 404 为止。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import re
from urllib.parse import quote

from .company_adapter import detect_type
from .group_shared import BROWSER_HEADERS, build_index, match_indexed

HOST = 'https://www.aviva-cofco.com.cn'
FILE_BASE = HOST + '/static/pdf/product/'
COLUMNS = (
    (HOST + '/website/xxzx/gkxxpl/gsjbxx/grbxcpxx/zscpxx/list-{page}.shtml', '个人', '在售'),
    (HOST + '/website/xxzx/gkxxpl/gsjbxx/grbxcpxx/tscpxx/list-{page}.shtml', '个人', '停售'),
    (HOST + '/website/xxzx/gkxxpl/gsjbxx/ttbxtk/tx_zscpxx/list-{page}.shtml', '团体', '在售'),
    (HOST + '/website/xxzx/gkxxpl/gsjbxx/ttbxtk/tx_tscpxx/list-{page}.shtml', '团体', '停售'),
)
COMPANY_PREFIXES = ('中英人寿保险有限公司', '中英人寿')
MAX_PAGES = 40
LABELS = {'clause': '条款', 'prospectus': '产品说明书',
          'rate_table': '费率表', 'cash_value_table': '现金价值表'}

ROW = re.compile(r'<tr[^>]*>(.*?)</tr>', re.S | re.I)
CELL = re.compile(r'<td[^>]*>(.*?)</td>', re.S | re.I)
CALL = re.compile(r"getPDF3\('([^']*)','([^']*)','([^']*)','([^']*)','([^']*)'\)")


def product_name(value):
    name = re.sub(r'\s+', ' ', value or '').strip()
    for prefix in COMPANY_PREFIXES:
        if name.startswith(prefix):
            return name[len(prefix):].strip(' -—')
    return name


def file_url(name, label, date_id=''):
    suffix = f'_{date_id}' if date_id else ''
    return FILE_BASE + quote(f'{name}_{label}{suffix}.pdf', safe='')


def parse_page(html):
    """返回 [{name, kind, label, url}]；表头与说明行自然被过滤掉。"""
    rows = []
    for row in ROW.findall(html):
        cells = CELL.findall(row)
        if len(cells) < 2:
            continue
        name = product_name(re.sub(r'<[^>]+>', '', cells[0]))
        if not name or '产品名称' in name or '说明' in name:
            continue
        for _, sel, sub, label, date_id in CALL.findall(row):
            # 文件名里的产品名是带「中英人寿」前缀的全名，去掉前缀会 404；
            # 匹配用的是去掉前缀的短名，两者分开保存。
            raw = re.sub(r'\s+', ' ', sel).strip() or name
            kind = detect_type(label)
            if not kind:
                continue
            # sub 非空表示这一行挂了多个版本，真正的文件名仍由 raw/date_id 决定。
            rows.append({'name': product_name(raw), 'kind': kind, 'label': label,
                         'url': file_url(raw, label, date_id)})
    return rows


class AvivaCofcoAdapter:
    key = 'avivacofco'

    def __init__(self, gateway):
        self.gateway = gateway

    async def _fetch(self, url):
        return await self.gateway.fetch_page(url, {'headers': BROWSER_HEADERS, 'render': 'never'})

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        index = build_index(products)
        candidates, seen, found = [], set(), set()
        searched, failures, statuses = [], [], set()
        broken = False

        for pattern, group, status in COLUMNS:
            statuses.add(status)
            page_number = 1
            column_rows = []
            while page_number <= MAX_PAGES:
                url = pattern.format(page=page_number)
                try:
                    page = await self._fetch(url)
                except Exception as error:
                    status_code = getattr(error, 'status', None)
                    # 超出末页是 404，属于正常终止；其它错误才算这一栏没读全。
                    if status_code == 404:
                        break
                    failures.append({'url': url, 'productIds': all_ids,
                                     'message': f'中英人寿{group}{status}第 {page_number} 页读取失败：{error}'})
                    broken = True
                    break
                searched.append(page['url'])
                rows = parse_page(page['html'])
                if not rows:
                    break
                column_rows.extend(rows)
                page_number += 1
            if page_number > MAX_PAGES:
                failures.append({'url': pattern.format(page=1), 'productIds': all_ids,
                                 'message': f'中英人寿{group}{status}超过 {MAX_PAGES} 页，已截断'})
                broken = True

            for row in column_rows:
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
                    'title': f"{row['name']} {row['label']}",
                    'downloadUrl': row['url'],
                    'sourcePageUrl': pattern.format(page=1),
                    'sourceText': f"{row['name']}（中英人寿，{group}{status}）",
                    'snapshotKind': 'html_excerpt',
                    'snapshotHtml': f'<p data-name="{row["name"]}" data-group="{group}" '
                                    f'data-status="{status}">{row["label"]}</p>',
                })

        if broken:
            unsearched, not_found = all_ids, []
        else:
            unsearched = []
            not_found = [product['id'] for product in products if product['id'] not in found]
        return {
            'candidates': candidates,
            'searchedPages': searched,
            'searchedSalesStatuses': sorted(statuses),
            'searchedProductIds': [] if broken else all_ids,
            'notFoundProductIds': not_found,
            'unsearchedProductIds': unsearched,
            'pageFailures': failures,
        }
