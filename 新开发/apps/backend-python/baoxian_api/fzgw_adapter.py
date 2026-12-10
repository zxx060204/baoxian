"""富泽人寿 / 君康人寿官网「产品基本信息」目录适配器（共用解析核心，按主体登记域名）。

两家共用一个前端：``/views/baseInfoProduct/baseInfoProduct.js`` 字节一致
（SHA-256 ``b5c8dc94…``），页面用 avalon 渲染、laypage 分页，静态 HTML 里没有产品行。
数据由 ``POST /api/micro-serv-fzgw-web/gwTerms/list`` 提供，请求头里的签名由页面脚本
按 appid/appkey 现算，不带签名直接 POST 返回 ``resultCode=E0003``。

因此适配器不逆向签名，而是按仓库既有分层「浏览器渲染 + 读接口响应」实现：渲染产品页，
点一个标签、必要时点若干次「下一页」，再把捕获到的 ``gwTerms/list`` JSON 解析成目录行。
点标签和翻页都只能由页面脚本发起，静态 URL 表达不了，所以入口参数里带的是
「标签文字 + type 码」而不是查询串。

页面上的标签与 type 码（取自 ``a.rows`` 的 ``ms-on-click``）：

    1015 + status=1  经营产品条款（在售）
    1015 + status=0  停止销售产品（实测只有停售公告，一条）
    1012             人身保险产品说明
    1026             一年期以上人身保险产品现金价值表
    1027             保险产品费率表
    1029 / 1028      停止使用产品条款（富泽 1029、君康 1028，两家不同码）
    1019             其他产品基本信息（公告类，不是四类产品资料，不取）

条款页还会顺带请求一次 type=1003 的「产品目录」xlsx（全公司一个文件，不属于单个产品），
本适配器不把它挂到任何产品行上。适配器只做资料发现：不下载、不算哈希、不写库。
"""

from hashlib import sha256
from json import dumps, loads
import re
from urllib.parse import urljoin, urlsplit

from .company_gateway import CompanyHttpError
from .official_catalog import (Attachment, CatalogEntry, CatalogFailure, CatalogPage,
                               CatalogRow, CatalogSource, RowRef)

PAGE_PATH = '/views/baseInfoProduct/baseInfoProduct.html'
API_MARKER = 'gwTerms/list'
TAB_SELECTOR = 'a.rows'
NEXT_SELECTOR = '#lay_page .laypage_next'
TAB_WAIT_MS = 2500
# 单次渲染里最多点多少次「下一页」。超过这个量级的目录先按异常处理，避免一个标签
# 把整轮采集拖成几十分钟。
BULK_MAX_PAGES = 200
KINDS = {'1012': 'prospectus', '1015': 'clause', '1026': 'cash_value_table',
         '1027': 'rate_table', '1028': 'clause', '1029': 'clause'}
MARKER = re.compile(r'【[^】]*】')
TYPE_SUFFIXES = ('产品说明书', '产品说明', '现金价值表', '基本保险金额表', '费率表', '条款')
# 富泽与君康的「停止使用产品条款」标签用不同的 type 码，只能按站点取。
RETIRED_CODES = {'www.fzlife.com': '1029', 'www.jklife.com': '1028'}


def product_name(title):
    """从「产品名 + 资料类型 + 【在售】」的标题里剥出产品名。"""
    value = MARKER.sub('', title or '').strip()
    for suffix in TYPE_SUFFIXES:
        if value.endswith(suffix):
            return value[:-len(suffix)].strip(' -—')
    return value


def _number(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _official(host, url):
    try:
        parts = urlsplit(url)
        return (parts.scheme in ('https', 'http') and parts.hostname == host
                and parts.username is None and parts.port in (None, 80, 443))
    except ValueError:
        return False


def asset_url(assets, down_url):
    """接口给的 downUrl 是站内相对路径（`/upload/content/file/…`），真正能下的地址在
    站点的静态资源前缀下（富泽 `/fzgwimage/`、君康 `/jkgwimage/`），不能直接按站点
    根拼——那样拼出来是 404。"""
    if down_url.lower().startswith(('http://', 'https://')):
        return down_url
    return urljoin(assets if assets.endswith('/') else assets + '/', down_url.lstrip('/'))


def rows_from(entry, payload, source, assets, host):
    """把一页 gwTerms/list 的 t 段解析成 (CatalogRow 元组, 失败元组)。"""
    rows, failures = [], []
    kind = KINDS.get(entry.params['type'], 'other_material')
    for index, item in enumerate(payload.get('list') or []):
        title = str(item.get('title') or '').strip()
        name = product_name(title)
        down_url = str(item.get('downUrl') or '').strip()
        url = asset_url(assets, down_url) if down_url else None
        if not name or url is None or not _official(host, url):
            failures.append(CatalogFailure('invalid_row', '产品名称或附件地址不是本站文件',
                                           details={'rowIndex': index, 'title': title, 'downUrl': down_url}))
            continue
        status = '停售' if '停售' in title else ('在售' if '在售' in title else None)
        version = sha256(dumps([status, url], ensure_ascii=False).encode()).hexdigest()
        raw = {key: item.get(key) for key in ('id', 'title', 'type', 'typeName', 'pageUrl',
                                              'createTime', 'effectTime', 'endTime')}
        rows.append(CatalogRow(
            RowRef(entry.key, name, version), name, source,
            (Attachment(title or name, f'{sha256(url.encode()).hexdigest()}:1', kind, 'available',
                        down_url, url, item.get('typeName')),),
            'current' if status == '在售' else ('historical' if status == '停售' else 'unknown'),
            {'type': entry.params['type'], 'typeName': item.get('typeName'),
             'salesStatus': status, 'createdAt': item.get('createTime'),
             'effectiveFrom': item.get('effectTime'), 'disclosurePage': item.get('pageUrl')},
            None, index, raw, sales_status=status))
    return tuple(rows), tuple(failures)


class FzgwCatalogAdapter:
    key = 'fzgw'

    def __init__(self, gateway, origin, assets):
        self.gateway = gateway
        self.origin = origin.rstrip('/')
        self.host = urlsplit(self.origin).hostname
        self.assets = assets.rstrip('/') + '/'
        asset_host = urlsplit(self.assets).hostname
        if asset_host != self.host:
            raise ValueError(f'静态资源前缀必须与站点同域：{self.assets}')
        # 站的目录只能一点一点翻：请求第 k 页要先渲染页面再点 k-1 次「下一页」，
        # 按页取就会变成 O(页数²) 次点击（君康在售条款 49 页 ≈ 2300 次）。
        # 所以每个标签第一次读时把整本目录一次翻完缓存下来，之后按页命中缓存。
        self._catalogs: dict[str, dict[int, dict]] = {}

    def list_catalogs(self):
        url = self.origin + PAGE_PATH
        retired = RETIRED_CODES.get(self.host, '1029')
        tabs = (
            ('current_clause', '经营产品条款（在售）', '保险产品目录,产品条款', '1015', '1', '在售'),
            ('stopped_clause', '停止销售产品', '停止销售产品', '1015', '0', '停售'),
            ('retired_clause', '停止使用产品条款', '停止使用产品条款', retired, '', None),
            ('prospectus', '人身保险产品说明', '人身保险产品说明', '1012', '', None),
            ('cash_value_table', '一年期以上人身保险产品现金价值表',
             '一年期以上人身保险产品现金价值表', '1026', '', None),
            ('rate_table', '保险产品费率表', '保险产品费率表', '1027', '', None),
        )
        return tuple(CatalogEntry(key, label, url, first_cursor=1, sales_status=status,
                                  params={'tab': tab, 'type': code, 'status': state})
                     for key, label, tab, code, state, status in tabs)

    def _payload(self, responses, entry, cursor):
        """挑出这一页对应的接口返回：请求体 type/status 与标签一致、页码与游标一致。"""
        wanted_type = entry.params['type']
        wanted_status = entry.params['status']
        candidates = []
        for item in responses:
            body = item.get('json')
            if not isinstance(body, dict) or not isinstance(body.get('t'), dict):
                continue
            posted = item.get('postData')
            request = {}
            if posted:
                try:
                    request = loads(posted)
                except ValueError:
                    request = {}
            if request:
                if str(request.get('type')) != wanted_type:
                    continue
                # 只有「经营产品条款」用 status 区分在售/停售；其余标签页面发的是空串，
                # 不能拿它当过滤条件，否则会把正常返回误判成没捕到。
                if wanted_type == '1015' and wanted_status and str(request.get('status', '')) != wanted_status:
                    continue
            candidates.append(body['t'])
        for payload in candidates:
            if str(payload.get('page')) == str(cursor):
                return payload
        return candidates[-1] if candidates else None

    async def _render(self, entry, cursor):
        clicks = [{'css': TAB_SELECTOR, 'text': entry.params['tab'], 'wait_ms': TAB_WAIT_MS}]
        clicks += [{'css': NEXT_SELECTOR}] * (cursor - 1)
        return await self.gateway.fetch_page(entry.url, {
            'render': 'always',
            'renderOptions': {'clicks': clicks, 'capture': [API_MARKER]},
        })

    def _failure_page(self, entry, message, **details):
        return CatalogPage(CatalogSource(entry.url), requested_url=entry.url,
                           failures=(CatalogFailure('request_error', message, details=details),))

    async def _load_catalog(self, entry):
        """一次翻完整个标签并缓存所有页；返回 None 表示成功，否则返回失败页。"""
        try:
            first = await self._render(entry, 1)
        except Exception as error:  # noqa: BLE001 - 渲染/网络失败统一记成目录失败
            details = ({'httpStatus': error.status} if isinstance(error, CompanyHttpError)
                       else {'errorType': type(error).__name__})
            return self._failure_page(entry, str(error) or type(error).__name__, **details)
        payload = self._payload(first.get('responses') or [], entry, 1)
        if payload is None:
            click_failures = first.get('clickFailures') or []
            message = '未捕获到产品目录接口返回'
            if click_failures:
                message += f'；点击失败 {len(click_failures)} 步'
            return self._failure_page(entry, message, clickFailures=list(click_failures[:3]))

        pages = _number(payload.get('pageCount')) or 1
        collected = {1: payload}
        if pages > 1:
            if pages > BULK_MAX_PAGES:
                return self._failure_page(entry, f'目录共 {pages} 页，超过单次翻页上限 {BULK_MAX_PAGES}',
                                          reportedPages=pages)
            try:
                bulk = await self._render(entry, pages)
            except Exception as error:  # noqa: BLE001 - 同上
                details = ({'httpStatus': error.status} if isinstance(error, CompanyHttpError)
                           else {'errorType': type(error).__name__})
                return self._failure_page(entry, str(error) or type(error).__name__, **details)
            for page in range(2, pages + 1):
                found = self._payload(bulk.get('responses') or [], entry, page)
                if found is not None:
                    collected[page] = found
            missing = [page for page in range(1, pages + 1) if page not in collected]
            if missing:
                return self._failure_page(entry, '翻页未取全，缺少第 ' + '、'.join(map(str, missing)) + ' 页',
                                          missingPages=missing[:10],
                                          clickFailures=list((bulk.get('clickFailures') or [])[:3]))
        self._catalogs[entry.key] = collected
        return None

    async def read_page(self, query):
        entry = query.entry
        if entry not in self.list_catalogs() or query.parent is not None:
            raise ValueError('富泽/君康产品目录只支持六个平铺标签目录')
        cursor = query.cursor if query.cursor is not None else 1
        if not isinstance(cursor, int) or cursor < 1:
            raise ValueError('目录游标只接受从 1 开始的页码')
        if entry.key not in self._catalogs:
            failed = await self._load_catalog(entry)
            if failed is not None:
                return failed
        payload = self._catalogs[entry.key].get(cursor)
        if payload is None:
            return CatalogPage(CatalogSource(entry.url), requested_url=entry.url,
                               failures=(CatalogFailure('request_error', f'目录第 {cursor} 页未取到'),))

        source = CatalogSource(entry.url, dumps(payload, ensure_ascii=False), 'api_response')
        rows, failures = rows_from(entry, payload, source, self.assets, self.host)
        pages = _number(payload.get('pageCount'))
        return CatalogPage(source, rows, observed_count=len(payload.get('list') or []),
                           reported_total=_number(payload.get('count')), reported_pages=pages,
                           next_cursor=cursor + 1 if pages is not None and cursor < pages else None,
                           observed_cursor=_number(payload.get('page')),
                           failures=failures, requested_url=entry.url,
                           content_type='application/json', source_pages=(entry.url,))
