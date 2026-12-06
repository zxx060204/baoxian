"""中信保诚人寿保险有限公司官网资料目录适配器。

「公开信息披露 - 基本信息 - 产品基本信息」下分在售、停售两个静态表格栏目：

    在售 https://www.citic-prudential.com.cn/productsonsale/list.html
    停售 https://www.citic-prudential.com.cn/discontinuedproduct/list.html

第 2 页起是 `list_page_N.html`（`list_page_1.html` 也存在，等同首页）。页脚写死了
总页数，实测在售 13 页 148 条、停售 35 页 414 条，每页 12 行。

每行 5 列：序号 / 产品名称 / 产品分类 / 产品材料 / 历史版本。产品材料列里最多四个
`<a>`，两种写法：

    <a onclick="downloadFile('//gwoss.citic-prudential.citic/uploadfiles%2F...pdf?5Lit...','产品名-产品条款')">产品条款</a>
    <a href="/build/generic/web/viewer.aspx?file=//gwoss.citic-prudential.citic/uploadfiles%2F...pdf?5Lit...">产品费率表</a>

条款、说明书走 `downloadFile(...)`，费率表、现金价值全表走 PDF 预览器，要取 `file`
参数里的真实地址。地址是协议相对的（`//gwoss...`），补 `https:`。地址里的 `?` 后面
是文件名的 base64，去掉会 404，必须原样保留。

产品名里普遍带「（费率可调）」，用整段标题判类型会同时命中「费率」和「条款」而
判不出类型，所以类型只看锚文本（产品条款 / 产品说明书 / 产品费率表 / 现金价值全表）。

「历史版本」列指向 `/productsonsale/index_id_<id>.html` 之类的单产品历史页，本适配器
不进去：一次目录已经能拿到当前四类资料，历史版本按需再补。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import re
from urllib.parse import parse_qs, urljoin, urlsplit

from .group_shared import BROWSER_HEADERS, build_index, clamp_pages, match_indexed

BASE = 'https://www.citic-prudential.com.cn'
COLUMNS = (
    ('在售', '/productsonsale/list.html', '/productsonsale/list_page_{page}.html'),
    ('停售', '/discontinuedproduct/list.html', '/discontinuedproduct/list_page_{page}.html'),
)
MAX_PAGES = 120

LABELS = {
    '产品条款': ('clause', '产品条款'),
    '产品说明书': ('prospectus', '产品说明书'),
    '产品费率表': ('rate_table', '产品费率表'),
    '现金价值全表': ('cash_value_table', '现金价值全表'),
    '现金价值表': ('cash_value_table', '现金价值表'),
}

ROW = re.compile(r'<tr[^>]*>(.*?)</tr>', re.S)
CELL = re.compile(r'<td[^>]*>(.*?)</td>', re.S)
ANCHOR = re.compile(r'<a\b([^>]*)>(.*?)</a>', re.I | re.S)
DOWNLOAD = re.compile(r"downloadFile\(\s*'([^']*)'")
VIEWER = re.compile(r"href=['\"]([^'\"]*viewer\.aspx[^'\"]*)['\"]", re.I)
PAGES = re.compile(r'共有\s*<b>\s*(\d+)\s*</b>\s*页')
TAG = re.compile(r'<[^>]+>')


def text_of(value):
    return re.sub(r'\s+', ' ', TAG.sub('', value or '')).strip()


def file_target(attributes):
    """从一个 <a> 的属性串里取出真实 PDF 地址；取不到返回空串。"""
    match = DOWNLOAD.search(attributes)
    if match and match.group(1).strip():
        return match.group(1).strip()
    match = VIEWER.search(attributes)
    if match:
        values = parse_qs(urlsplit(match.group(1)).query).get('file') or []
        if values:
            return values[0].strip()
    return ''


def absolute(url):
    if url.startswith('//'):
        return 'https:' + url
    if url.startswith('/'):
        return BASE + url
    return url


def total_pages(html):
    found = PAGES.search(html or '')
    return int(found.group(1)) if found else 1


def parse_page(html, status):
    """返回 [{name, status, kind, url, label}]，一行一个文件。

    表格本身没有状态列，状态由抓的是哪个栏目决定（在售 / 停售）。
    """
    rows = []
    for body in ROW.findall(html or ''):
        cells = CELL.findall(body)
        if len(cells) < 3:
            continue
        name = text_of(cells[1])
        if not name:
            continue
        # 在售表 5 列（产品分类 + 产品材料 + 历史版本），停售表 4 列（少产品分类），
        # 所以资料列不能写死下标，按「单元格里有没有 downloadFile / viewer」找。
        materials = ' '.join(cell for cell in cells[2:]
                             if 'downloadFile' in cell or 'viewer.aspx' in cell)
        for attributes, inner in ANCHOR.findall(materials):
            label = text_of(inner)
            kind = LABELS.get(label)
            if not kind:
                continue
            target = file_target(attributes)
            if not target:
                continue
            rows.append({'name': name, 'status': status, 'kind': kind[0],
                         'label': kind[1], 'url': absolute(target)})
    return rows


class CiticPrudentialAdapter:
    key = 'citicprudential'

    def __init__(self, gateway):
        self.gateway = gateway

    async def _get(self, url):
        return await self.gateway.fetch_page(url, {'headers': BROWSER_HEADERS,
                                                   'render': 'never'})

    async def _column(self, status, first_path, pattern, searched, failures, all_ids):
        rows = []
        first = BASE + first_path
        try:
            page = await self._get(first)
        except Exception as error:
            failures.append({'url': first,
                             'message': f'中信保诚{status}目录第 1 页读取失败：{error}',
                             'productIds': all_ids})
            return rows, False
        searched.append(page['url'])
        rows.extend(parse_page(page['html'], status))
        total, truncated = clamp_pages(total_pages(page['html']), MAX_PAGES)
        if truncated:
            failures.append({'url': first,
                             'message': f'中信保诚{status}目录超过适配器上限 {MAX_PAGES} 页，'
                                        '本次只扫到上限页',
                             'productIds': all_ids})
            return rows, False
        for number in range(2, total + 1):
            url = BASE + pattern.format(page=number)
            try:
                page = await self._get(url)
            except Exception as error:
                failures.append({'url': url,
                                 'message': f'中信保诚{status}目录第 {number} 页读取失败：{error}',
                                 'productIds': all_ids})
                break
            searched.append(page['url'])
            rows.extend(parse_page(page['html'], status))
        return rows, True

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        searched, failures, rows = [], [], []
        failed_columns = []
        for status, first_path, pattern in COLUMNS:
            got, ok = await self._column(status, first_path, pattern, searched, failures, all_ids)
            rows.extend(got)
            if not ok:
                failed_columns.append(status)

        if not rows:
            return {
                'candidates': [], 'searchedPages': searched, 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': failures or [{'url': BASE,
                                              'message': '中信保诚目录未解析出任何资料条目',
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
                'sourcePageUrl': BASE + '/productsonsale/list.html',
                'sourceText': f"{row['name']}（中信保诚，{row['status']}）",
                'snapshotKind': 'html_excerpt',
                'snapshotHtml': f'<p data-name="{row["name"]}" data-status="{row["status"]}">'
                                f'{row["label"]}</p>',
            })

        failed_ids = {product_id for failure in failures
                      for product_id in failure.get('productIds') or []}
        not_found = [product['id'] for product in products
                     if product['id'] not in found and product['id'] not in failed_ids]
        unsearched = all_ids if failed_columns else []
        return {
            'candidates': candidates,
            'searchedPages': searched,
            'searchedSalesStatuses': [status for status, _, _ in COLUMNS
                                      if status not in failed_columns],
            'searchedProductIds': [] if unsearched else all_ids,
            'notFoundProductIds': not_found,
            'unsearchedProductIds': unsearched,
            'pageFailures': failures,
        }
