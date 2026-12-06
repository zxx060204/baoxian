"""安盛天平财产保险有限公司官网资料目录适配器。

官网的「公开信息披露」挂在独立域 `aidp.axa.cn`（Cannon/WordPress 静态站），
其中 `基本信息` 页里有一条外链：

    https://chexian.axa.cn/template/about_us/productContentsAndInsuranceClause.html

这就是「经营的保险产品目录及条款」。页面本身是空表格，数据由前端脚本一次性拉取：

    GET https://chexian.axa.cn/getExclusionsCarClause.do
    -> {"data": {"statCode": "success",
                 "cubList":    [...1539 条 商业险...],
                 "healthList": [...140 条 健康险...],
                 "retailList": [...496 条 零售/附加险...],
                 ...}}

实测 2175 条产品、3891 个附件。响应是 5.97MB 的 GBK 页面、`Content-Type` 写成
`application/x-javascript`，但正文是 UTF-8 的 JSON（按 UTF-8 解码才是正确中文，
按 GBK 解码会得到「瀹夌洓澶╁钩」这样的乱码）。不需要 `X-Requested-With`。

单条记录里 `attachments[].attachmentInfo`：

    fileId        下载凭据（形如 `RFMn1VAS8Kve0zkfK%2BSCKidNefQXlT/EgdtG2bQ7VeU=`，
                  本身已经带 %2B 与 `/`、`=`，必须原样拼进查询串）
    attachmentType  pdf / docx / doc
    fileType      004 = 条款，006 = 费率表（前端还有 007 兜底，实测数据里没有）

坑一：列表里的 `productName` 一律带「…条款」后缀，不能拿名字判断类型，
      只能按 `fileType` 判。

坑二：下载必须走 `?type=download`：

    /fileViewAndDownload.do?type=preview&fileId=…  -> 302 到 apps.axa.cn 的
       在线预览页（18KB HTML，docx 还会被转成一串 jpg 图片），拿不到文件本体；
    /fileViewAndDownload.do?type=download&fileId=… -> 302 到
       apps.axa.cn/fileServer/api/v2/file/downloadFileByToken?fticket=…
       返回真正的 %PDF-。

      fticket 是每次请求现签的临时票据，所以候选里存的是 type=download 的
     fileId 地址，由下载器自己跟随 302 取新票据；不能把解出来的 token 地址存下来。

坑三：3891 个附件里只有 1162 个是 PDF（条款 907、费率 255），其余 2337 个 docx、
      392 个 doc 只能在线转图片预览，源站不提供 PDF 版本。这些照样收——下载器
      认出 docx/doc 后由入库侧转成 PDF（见 `doc_convert`），回执里会记转换后端。

坑四：目录没有销售状态列（`productStatus`/`validFlag` 全为空串），页面标题是
      「经营的保险产品目录」，即当前在售全量。按 bpic 的口径记 `在售/停售`。

适配器只做资料发现：不下载、不算哈希、不判重、不写库。
"""

import json

from .group_shared import BROWSER_HEADERS, build_index, match_indexed

BASE = 'https://chexian.axa.cn'
ENTRY = BASE + '/template/about_us/productContentsAndInsuranceClause.html'
API = BASE + '/getExclusionsCarClause.do'
DOWNLOAD = BASE + '/fileViewAndDownload.do?type=download&fileId='

HEADERS = dict(BROWSER_HEADERS, **{'referer': ENTRY})

# 三个区块 → 报告里的来源说明
LISTS = (('cubList', '商业险'), ('healthList', '健康险'), ('retailList', '零售产品'))

# fileType → (资料类型, 标题后缀)。004 条款、006 费率表。
FILE_KINDS = {'004': ('clause', '条款'), '006': ('rate_table', '费率表')}


def parse_payload(text):
    """返回 [(产品名, 区块名, 附件 dict)]，保持站点顺序。"""
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as error:
        raise ValueError(f'安盛天平产品接口不是合法 JSON：{error}') from error
    payload = (data or {}).get('data') if isinstance(data, dict) else None
    if not isinstance(payload, dict):
        raise ValueError('安盛天平产品接口缺少 data 字段')
    if payload.get('statCode') != 'success':
        raise ValueError(f"安盛天平产品接口返回失败：{payload.get('statCode')}")
    rows = []
    for field, label in LISTS:
        for row in payload.get(field) or []:
            if isinstance(row, dict):
                rows.append((row, label))
    return rows


ATTACHMENT_FORMATS = ('pdf', 'docx', 'doc')


def document_attachments(row):
    """取条款/费率附件（PDF 与 doc/docx），返回 [{kind, label, fileId, format}]。

    doc/docx 不再跳过：源站只提供 Word 原件，入库侧转 PDF。
    """
    documents, seen = [], set()
    for attachment in row.get('attachments') or []:
        info = (attachment or {}).get('attachmentInfo') or {}
        kind, label = FILE_KINDS.get(info.get('fileType'), ('', ''))
        file_id = (info.get('fileId') or '').strip()
        attachment_format = (info.get('attachmentType') or '').strip().lower()
        if not kind or not file_id or attachment_format not in ATTACHMENT_FORMATS:
            continue
        if (file_id, kind) in seen:
            continue
        seen.add((file_id, kind))
        documents.append({'kind': kind, 'label': label, 'fileId': file_id, 'format': attachment_format,
                          'fileName': (info.get('attachmentName') or '').strip()})
    return documents


class AxaTianpingPropertyAdapter:
    key = 'axatp'

    def __init__(self, gateway):
        self.gateway = gateway

    async def discover_documents(self, company, products):
        all_ids = [product['id'] for product in products]
        try:
            page = await self.gateway.fetch_page(API, {'headers': HEADERS, 'render': 'never'})
            rows = parse_payload(page['html'])
        except Exception as error:
            return {
                'candidates': [], 'searchedPages': [ENTRY], 'searchedSalesStatuses': [],
                'searchedProductIds': [], 'notFoundProductIds': [],
                'unsearchedProductIds': all_ids,
                'pageFailures': [{'url': API, 'productIds': all_ids,
                                  'message': f'安盛天平产品目录读取失败：{error}'}],
            }

        index = build_index(products)
        candidates, found, seen = [], set(), set()
        for row, section in rows:
            name = (row.get('productName') or '').strip()
            documents = document_attachments(row)
            if not documents:
                continue
            matched = match_indexed(name, index) if products else []
            if products and not matched:
                continue
            ids = [product['id'] for product in matched]
            found.update(ids)
            for document in documents:
                url = DOWNLOAD + document['fileId']
                dedupe = (url, document['kind'], tuple(ids))
                if dedupe in seen:
                    continue
                seen.add(dedupe)
                # 产品名普遍以「…条款」结尾，再拼一个「条款」就成了「条款条款」。
                title = name if document['label'] in name else name + document['label']
                candidates.append({
                    'productIds': ids,
                    'type': document['kind'],
                    'title': title,
                    'downloadUrl': url,
                    'sourcePageUrl': ENTRY,
                    'sourceText': f'{name}（安盛天平，{section}）',
                    'snapshotKind': 'api_response',
                    'snapshotHtml': '<pre>' + json.dumps(
                        {'productName': name, 'section': section, 'fileType': document['kind'],
                         'fileName': document['fileName'], 'format': document['format']},
                        ensure_ascii=False) + '</pre>',
                })

        failures = []
        if not rows:
            failures.append({'url': API, 'productIds': all_ids,
                             'message': '安盛天平产品目录解析出 0 条记录'})
        return {
            'candidates': candidates,
            'searchedPages': [ENTRY],
            'searchedSalesStatuses': ['在售', '停售'],
            'searchedProductIds': all_ids,
            'notFoundProductIds': [product['id'] for product in products
                                   if product['id'] not in found],
            'unsearchedProductIds': [],
            'pageFailures': failures,
        }
