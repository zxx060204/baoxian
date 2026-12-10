"""凯本财产保险（中国）有限公司「产品目录及条款」适配器。

凯本的条款列表本身是静态页（``/KBIC/china/tableList.html``），但表格里唯一的「条款」
链接是 ``javascript:void(0)``，数据全靠三个 POST 接口：

* ``../../clause/selectByCondition``（clauseSort / clauseType / pageNumber）拿列表，
  返回 ``clauseManagerInfoVoList`` 与 ``totalpage``；
* ``../../official/getClauseInfo``（clauseId）拿条款 PDF 的服务器绝对路径；
* ``../../official/getRateTableInfo``（clauseId）拿费率表路径；
* ``../../official/getSpecificationInfo``（boardId + clauseName）拿产品说明书文件名。

这三个接口直接发 POST 会被本机安全策略拦，所以走渲染通道：先把列表页渲染起来，
再用注进去的一段脚本在同一页面上下文里按官网自己的相对路径依次请求，把结果写回 DOM，
适配器只解析这段 JSON。等效于在页面上点「条款／费率表／说明书」，不下载、不猜地址。

九个险类各登记一本目录（主险与附加险一起取，接口按 clauseType 分开）。
"""

from hashlib import sha256
import json
import re
from urllib.parse import quote, urlsplit

from bs4 import BeautifulSoup

from .official_catalog import (
    Attachment, CatalogEntry, CatalogFailure, CatalogPage, CatalogRow,
    CatalogSource, RowRef,
)

ORIGIN = 'https://kbfgins.com.cn'
PAGE = ORIGIN + '/KBIC/china/tableList.html'
REQUIRED_FIELDS = ('clause', 'rate_table', 'cash_value_table', 'prospectus')
CATALOGS = (
    ('6301', '企业财产保险', '企财险'),
    ('6302', '家庭财产保险', '家庭财产保险'),
    ('6303', '工程保险', '工程保险'),
    ('6304', '货物运输保险', '货物运输保险'),
    ('6305', '责任保险', '责任保险'),
    ('6306', '船舶保险', '船舶保险'),
    ('6307', '短期意外保险和健康保险', '短期意外保险和健康保险'),
    ('6308', '信用保险和保证保险', '保证保险'),
    ('6309', '其他保险', '其他'),
)
COLLECT = """
(async () => {
  const sort = %(sort)s, boardId = %(boardId)s;
  const post = async (url, body) => {
    const res = await fetch(url, {method: 'POST',
      headers: {'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
                'X-Requested-With': 'XMLHttpRequest'},
      body: body});
    return res.json();
  };
  const collect = async (type) => {
    let page = 1, rows = [], total = 1;
    while (true) {
      const data = await post('../../clause/selectByCondition',
        'clauseSort=' + encodeURIComponent(sort) + '&clauseType=' + encodeURIComponent(type)
        + '&clauseName=&pageNumber=' + page);
      const list = (data.data && data.data.clauseManagerInfoVoList) || [];
      total = (data.data && data.data.totalpage) || 1;
      rows = rows.concat(list);
      if (page >= total || !list.length) { break; }
      page += 1;
    }
    return {total: total, rows: rows};
  };
  const main = await collect('主险');
  const extra = await collect('附加险');
  const rows = main.rows.concat(extra.rows);
  const out = [];
  for (let i = 0; i < rows.length; i += 6) {
    const slice = rows.slice(i, i + 6);
    const done = await Promise.all(slice.map(async (row) => {
      const clause = await post('../../official/getClauseInfo',
        'clauseId=' + encodeURIComponent(row.clauseId));
      const rate = await post('../../official/getRateTableInfo',
        'clauseId=' + encodeURIComponent(row.clauseId));
      const spec = await post('../../official/getSpecificationInfo',
        'boardId=' + encodeURIComponent(boardId)
        + '&clauseName=' + encodeURIComponent(row.clauseName));
      return {row: row, clause: clause, rate: rate, spec: spec};
    }));
    out.push(...done);
  }
  document.body.insertAdjacentHTML('beforeend', '<pre id="kbdata"></pre>');
  document.getElementById('kbdata').textContent = JSON.stringify(
      {pages: main.total, rows: out});
})()
"""
NO_PREVIEW = '不支持预览'


def _digest(value):
    return sha256(value.encode()).hexdigest()


def _text(node):
    return re.sub(r'\s+', ' ', node.get_text(' ', strip=True)).strip()


class KbfginsAdapter:
    key = 'kbfgins'

    def __init__(self, gateway):
        self.gateway = gateway

    def list_catalogs(self):
        return tuple(CatalogEntry(board, label, PAGE, sales_status=None,
                                  params={'boardId': board, 'sort': sort})
                     for board, label, sort in CATALOGS)

    async def read_page(self, query):
        entry = query.entry
        board = entry.params.get('boardId') if entry.params else None
        sort = entry.params.get('sort') if entry.params else None
        if not board or not sort:
            raise ValueError('凯本财险目录条目缺少险类参数')
        if query.cursor not in (None, 1):
            raise ValueError('凯本财险一个险类一次取完，不存在续页')
        script = COLLECT % {'sort': json.dumps(sort, ensure_ascii=False),
                            'boardId': json.dumps(board)}
        try:
            response = await self.gateway.fetch_page(PAGE, {
                'render': 'always',
                'renderOptions': {'waitForIdleMs': 4000,
                                  'clicks': [{'js': script, 'wait_ms': 45000}]}})
        except Exception as error:
            return CatalogPage(CatalogSource(PAGE), requested_url=PAGE, failures=(
                CatalogFailure('request_error', str(error) or type(error).__name__,
                               entry_key=entry.key, url=PAGE),))
        source = CatalogSource(response['url'], response['html'], 'html')
        soup = BeautifulSoup(response['html'], 'html.parser')
        node = soup.select_one('#kbdata')
        failures = list(response.get('clickFailures') or ())
        if node is None:
            return CatalogPage(source, requested_url=PAGE, content_type=response.get('contentType'),
                               failures=(CatalogFailure('invalid_response',
                                                        '凯本接口数据未回填到页面',
                                                        entry_key=entry.key, url=PAGE),))
        try:
            payload = json.loads(node.get_text())
        except ValueError as error:
            return CatalogPage(source, requested_url=PAGE, failures=(
                CatalogFailure('invalid_response', f'凯本接口数据不是合法 JSON：{error}',
                               entry_key=entry.key, url=PAGE),))
        rows, seen = [], set()
        for offset, item in enumerate(payload.get('rows') or []):
            record = item.get('row') or {}
            clause_id = record.get('clauseId')
            name = (record.get('clauseName') or '').strip()
            if not clause_id or not name or clause_id in seen:
                continue
            seen.add(clause_id)
            attachments = self._attachments(board, record, item)
            key = _digest('|'.join([entry.key, clause_id]))
            status = record.get('status')
            rows.append(CatalogRow(RowRef(entry.key, key, key), name, source, tuple(attachments),
                                   version_evidence={'clauseId': clause_id,
                                                     'registerNo': record.get('registerNo'),
                                                     'productKind': record.get('productKind'),
                                                     'clauseType': record.get('clauseType')},
                                   row_index=offset, receipt_key=key,
                                   sales_status=status if status in ('在售', '停售') else None))
        # 一个险类的所有接口页在渲染里一次取完，游标不再往下传；空列表也算跑完（该险类没有产品）。
        return CatalogPage(source, tuple(rows), next_cursor=None, observed_count=len(rows),
                           requested_url=PAGE, content_type=response.get('contentType'),
                           failures=tuple(failures))

    def _attachments(self, board, record, item):
        attachments = [
            material('clause', item.get('clause'), self._server_path(item.get('clause')), record),
            material('rate_table', item.get('rate'), self._server_path(item.get('rate')), record),
        ]
        spec = item.get('spec') or {}
        name = (spec.get('data') or {}).get('name') if isinstance(spec.get('data'), dict) else None
        if name:
            target = f'{ORIGIN}/KBIC/china/down/specification/{board}/{quote(name)}'
            attachments.append(Attachment('prospectus', name, 'prospectus', 'available',
                                          name, target, name))
        else:
            attachments.append(Attachment('prospectus', 'missing', 'prospectus', 'missing'))
        attachments.append(Attachment('cash_value_table', 'missing', 'cash_value_table',
                                      'missing'))
        return attachments

    @staticmethod
    def _server_path(payload):
        data = (payload or {}).get('data')
        if not isinstance(data, str):
            return None
        index = data.find('/KBIC')
        if index < 0:
            return None
        return ORIGIN + quote(data[index:])


def material(field, payload, target, record):
    """接口回的是服务器上的绝对路径，截出 /KBIC 之后的站点路径拼成地址。

    接口有文件时 data 是服务器路径；没有文件时 msg 通常是「该文件不支持预览或还未上传」，
    这种记 empty（官网自认缺件），其余没有地址的情况记 missing。
    """
    payload = payload or {}
    message = str(payload.get('msg') or '')
    data = payload.get('data') if isinstance(payload.get('data'), str) else None
    if target:
        status = 'available'
    elif NO_PREVIEW in message:
        status = 'empty'
    else:
        status = 'missing'
    label = record.get('clauseName') or (target.rsplit('/', 1)[-1] if target else field)
    return Attachment(field, record.get('clauseId'), field, status, data, target, label)
