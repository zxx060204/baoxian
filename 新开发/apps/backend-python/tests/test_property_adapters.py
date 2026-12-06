import json
import unittest

from baoxian_api.company_registry import CompanyRegistry
from baoxian_api.dadi_property_adapter import (DadiPropertyAdapter, documents_of, parse_index,
                                               parse_items, title_of)
from baoxian_api.property_diagnostics import (AlltrustPropertyAdapter, AnbangPropertyAdapter,
                                              BocinsPropertyAdapter, ChinalifePropertyAdapter,
                                              CntaipingPropertyAdapter, PinganPropertyAdapter,
                                              SinosigPropertyAdapter, YaicPropertyAdapter)
from baoxian_api.shenergy_property_adapter import parse_page as parse_shenergy, real_target
from baoxian_api.sinosafe_property_adapter import (document_urls, parse_list,
                                                   title_of as sinosafe_title)
from baoxian_api.cathay_adapter import CathayPropertyAdapter
from baoxian_api.cathay_adapter import page_content as cathay_content
from baoxian_api.cathay_adapter import product_leaves as cathay_leaves
from baoxian_api.dinghe_adapter import DinghePropertyAdapter
from baoxian_api.dinghe_adapter import doc_kind as dinghe_kind
from baoxian_api.dinghe_adapter import parse_feed as dinghe_feed
from baoxian_api.dubon_adapter import CATEGORIES as DUBON_CATEGORIES
from baoxian_api.dubon_adapter import DubonPropertyAdapter
from baoxian_api.dubon_adapter import clean_name as dubon_clean
from baoxian_api.dubon_adapter import doc_kind as dubon_kind
from baoxian_api.dubon_adapter import parse_page as dubon_parse
from baoxian_api.hiins_adapter import HiInsChinaAdapter
from baoxian_api.hiins_adapter import parse_page as hiins_parse
from baoxian_api.liberty_adapter import CATEGORIES as LIBERTY_CATEGORIES
from baoxian_api.liberty_adapter import LibertyPropertyAdapter
from baoxian_api.liberty_adapter import doc_kind as liberty_kind
from baoxian_api.liberty_adapter import parse_page as liberty_parse
from baoxian_api.taishan_adapter import TaishanPropertyAdapter
from baoxian_api.taishan_adapter import doc_kind as taishan_kind
from baoxian_api.taishan_adapter import parse_page as taishan_parse
from baoxian_api.taishan_adapter import total_pages as taishan_pages
from baoxian_api.zsins_adapter import CATEGORIES as ZSINS_CATEGORIES
from baoxian_api.zsins_adapter import ZsinsPropertyAdapter
from baoxian_api.zsins_adapter import doc_kind as zsins_kind

CONTRACT = ('candidates', 'searchedPages', 'searchedProductIds', 'notFoundProductIds',
            'unsearchedProductIds', 'pageFailures')

INDEX_JSON = json.dumps({
    'statuses': ['在售中', '已停用'],
    'types': [{'name': '车辆险', 'file': 'products/vehicle.json', 'total': 2,
               'counts': {'在售中': 2, '已停用': 0}},
              {'name': '农业保险', 'file': 'products/agriculture.json', 'total': 0}],
}, ensure_ascii=False)

VEHICLE_JSON = json.dumps({
    'type': '车辆险',
    'items': [
        {'title': '中国大地财产保险股份有限公司机动车商业保险示范条款（2020版）',
         'category': 'P1', 'status': '在售中',
         'termUrl': '../t/43849.pdf', 'bookletUrl': '../s/67747.pdf'},
        {'title': '中国大地财产保险股份有限公司新能源汽车商业保险示范条款',
         'category': 'P1', 'status': '在售中', 'termUrl': '../t/67061.pdf'},
    ],
}, ensure_ascii=False)

SHENERGY_PAGE = '''
<html><body>
<div class="ess_content_sub" id="content_17536">
  <p><a class="ke-insertfile" href="/portalWebsite/pdf/web/viewer.html?file=/portalWebsite/2024-12-31/1735635054237.pdf">1.申能财产保险股份有限公司-安装工程一切险-条款</a></p>
  <p><a class="ke-insertfile" href="/portalWebsite/2026-10-20/1792477988742.pdf">2.申能财产保险股份有限公司采购合同预付款履约保证保险（2026版）</a></p>
  <p><a class="ke-insertfile" href="/portalWebsite/2026-08-18/1787045007374.pdf">7.客服电话、投诉渠道及投诉处理程序</a></p>
  <p><a class="ke-insertfile" href="/portalWebsite/2026-09-24/1790240053741.pdf">8.申能财产保险股份有限公司分支机构地址信息表</a></p>
  <p><a class="ke-insertfile" href="/portalWebsite/2024-10-17/1729144129004.pdf"></a></p>
  <p><a class="ke-insertfile" href="/portalWebsite/2025-01-01/rate.pdf">3.申能财产保险股份有限公司安装工程一切险-费率表</a></p>
</div></body></html>'''

SINOSAFE_PAYLOAD = {
    'errCode': 0, 'errMsg': 'succ',
    'data': {'pageCount': 396, 'proClauses': [
        {'clauseCode': 'ZQ12-9146', 'clauseName': '华安财产保险股份有限公司在线问诊医疗保险',
         'version': '1', 'status': '1', 'recordNo': 'C00002432512026112303533',
         'isView': '1', 'isRateFileView': '1', 'isInstructionsView': '1'},
        {'clauseCode': 'FQ04-0815', 'clauseName': '华安财产保险股份有限公司雇主责任保险条款',
         'version': '3', 'status': '2', 'isView': '1', 'isRateFileView': '0',
         'isInstructionsView': '0'},
    ]},
}


class FakeGateway:
    def __init__(self, pages=None):
        self.pages = pages or {}
        self.urls = []

    async def fetch_page(self, url, request=None):
        self.urls.append(url)
        for pattern, body in self.pages.items():
            if pattern in url:
                return {'url': url, 'html': body}
        raise RuntimeError(f'未配置的地址：{url}')


class DadiTests(unittest.TestCase):
    def test_index_lists_risk_types_with_declared_totals(self):
        rows = parse_index(INDEX_JSON)
        self.assertEqual([row['name'] for row in rows], ['车辆险', '农业保险'])
        self.assertEqual(rows[0]['total'], 2)

    def test_items_are_read_from_items_field(self):
        self.assertEqual(len(parse_items(VEHICLE_JSON)), 2)

    def test_document_urls_resolve_against_the_catalog_page(self):
        item = parse_items(VEHICLE_JSON)[0]
        documents = dict((kind, url) for kind, url, _ in documents_of(item))
        # 站方的 ../t/ 是相对目录页 /cpxx/p/ 写的，相对 JSON 会变成 /cpxx/data/t/ 的 404。
        self.assertEqual(documents['clause'], 'https://www.ccic-net.com.cn/cpxx/t/43849.pdf')
        self.assertEqual(documents['prospectus'], 'https://www.ccic-net.com.cn/cpxx/s/67747.pdf')

    def test_title_drops_company_prefix_and_trailing_word(self):
        self.assertEqual(title_of({'title': '中国大地财产保险股份有限公司机动车商业保险示范条款'}),
                         '机动车商业保险示范')
        self.assertEqual(title_of({'title': '中国大地财产保险股份有限公司机动车商业保险示范条款（2020版）'}),
                         '机动车商业保险示范（2020版）')
        self.assertEqual(title_of({'title': ''}), '')

    def test_index_failure_marks_everything_unsearched(self):
        import asyncio

        registry = CompanyRegistry(FakeGateway())
        result = asyncio.run(registry.discover_documents(
            {'name': '中国大地财产保险股份有限公司',
             'officialSiteUrl': 'https://www.ccic-net.com.cn/'},
            [{'id': 1, 'name': '机动车商业保险示范', 'salesStatus': 'on_sale'}]))
        self.assertEqual(result['unsearchedProductIds'], [1])
        self.assertTrue(result['pageFailures'])


class DadiContractTests(unittest.IsolatedAsyncioTestCase):
    async def test_whole_catalog_is_walked_and_matched(self):
        gateway = FakeGateway({'product-index.json': INDEX_JSON,
                               'vehicle.json': VEHICLE_JSON,
                               'agriculture.json': json.dumps({'items': []}, ensure_ascii=False)})
        result = await DadiPropertyAdapter(gateway).discover_documents(
            {'name': '大地'}, [{'id': 7, 'name': '机动车商业保险示范（2020版）', 'salesStatus': 'on_sale'},
                              {'id': 8, 'name': '官网没有的产品', 'salesStatus': 'on_sale'}])
        for field in CONTRACT:
            self.assertIn(field, result)
        self.assertEqual({7}, {product_id for candidate in result['candidates']
                               for product_id in candidate['productIds']})
        self.assertEqual(result['notFoundProductIds'], [8])
        self.assertEqual(result['pageFailures'], [])


class ShenergyTests(unittest.TestCase):
    def test_viewer_url_is_unwrapped_to_the_real_pdf(self):
        self.assertEqual(
            real_target('/portalWebsite/pdf/web/viewer.html?file=/portalWebsite/2024-12-31/1.pdf'),
            '/portalWebsite/2024-12-31/1.pdf')
        self.assertEqual(real_target('/portalWebsite/2026-10-20/2.pdf'), '/portalWebsite/2026-10-20/2.pdf')

    def test_non_pdf_targets_are_rejected(self):
        self.assertEqual(real_target('/portalWebsite/xx.doc'), '')
        self.assertEqual(real_target(''), '')

    def test_company_documents_are_not_mistaken_for_products(self):
        rows = parse_shenergy(SHENERGY_PAGE)
        names = [row['name'] for row in rows]
        self.assertEqual(names, ['安装工程一切险', '采购合同预付款履约保证保险（2026版）',
                                 '安装工程一切险'])
        self.assertEqual(rows[0]['href'], 'https://www.95505.com.cn/portalWebsite/2024-12-31/1735635054237.pdf')
        self.assertEqual([row['kind'] for row in rows],
                         ['clause', 'clause', 'rate_table'])

    async def _run(self):
        gateway = FakeGateway({'essential_information/744': SHENERGY_PAGE})
        from baoxian_api.shenergy_property_adapter import ShenergyPropertyAdapter
        return await ShenergyPropertyAdapter(gateway).discover_documents(
            {'name': '申能财险'}, [{'id': 3, 'name': '安装工程一切险', 'salesStatus': 'on_sale'}])

    def test_contract_holds_for_the_single_long_page(self):
        import asyncio

        result = asyncio.run(self._run())
        for field in CONTRACT:
            self.assertIn(field, result)
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertEqual(len(result['candidates']), 2)
        self.assertTrue(all(candidate['productIds'] == [3] for candidate in result['candidates']))


class SinosafeTests(unittest.TestCase):
    def test_page_count_is_pages_not_rows(self):
        page_count, rows = parse_list(SINOSAFE_PAYLOAD)
        self.assertEqual(page_count, 396)
        self.assertEqual(len(rows), 2)

    def test_error_code_is_surfaced(self):
        with self.assertRaises(ValueError):
            parse_list({'errCode': 500, 'errMsg': 'boom'})

    def test_documents_follow_the_visibility_flags(self):
        _, rows = parse_list(SINOSAFE_PAYLOAD)
        first = dict((kind, url) for kind, url, _ in document_urls(rows[0]))
        self.assertEqual(first['clause'],
                         'https://www.sinosafe.com.cn/pup/cmscenter/product/webGetClauseUrl'
                         '?clauseCode=ZQ12-9146&version=1')
        self.assertIn('webGetRateFileUrl', first['rate_table'])
        self.assertIn('webGetInstructionsFileUrl', first['prospectus'])
        # 第二行只公开了条款：没有速率表/说明书就不产出候选。
        second = [kind for kind, _, _ in document_urls(rows[1])]
        self.assertEqual(second, ['clause'])

    def test_title_drops_company_prefix_and_clause_suffix(self):
        self.assertEqual(sinosafe_title(SINOSAFE_PAYLOAD['data']['proClauses'][1]), '雇主责任保险')


class DiagnosticAdapterTests(unittest.IsolatedAsyncioTestCase):
    CASES = (
        (ChinalifePropertyAdapter, 'chinalifep_property'),
        (PinganPropertyAdapter, 'pingan_property'),
        (CntaipingPropertyAdapter, 'cntaiping_property'),
        (SinosigPropertyAdapter, 'sinosig_property'),
        (YaicPropertyAdapter, 'yaic_property'),
        (AlltrustPropertyAdapter, 'alltrust_property'),
        (BocinsPropertyAdapter, 'bocins_property'),
        (AnbangPropertyAdapter, 'anbang_property'),
    )

    async def test_each_diagnostic_adapter_explains_its_blocker(self):
        for adapter_type, key in self.CASES:
            with self.subTest(key=key):
                adapter = adapter_type(FakeGateway())
                result = await adapter.discover_documents(
                    {'name': '示例财险', 'officialSiteUrl': adapter.entry_url},
                    [{'id': 5, 'name': '示例保险', 'salesStatus': 'on_sale'}])
                self.assertEqual(adapter.key, key)
                for field in CONTRACT:
                    self.assertIn(field, result)
                self.assertEqual(result['candidates'], [])
                self.assertEqual(result['unsearchedProductIds'], [5])
                self.assertEqual(len(result['pageFailures']), 1)
                self.assertIn(adapter.site_name, result['pageFailures'][0]['message'])
                self.assertGreater(len(result['pageFailures'][0]['message']), 30)

    async def test_diagnostic_adapters_do_not_touch_the_network(self):
        gateway = FakeGateway({})
        for adapter_type, _ in self.CASES:
            with self.subTest(adapter=adapter_type.key):
                await adapter_type(gateway).discover_documents(
                    {'name': '示例财险'}, [{'id': 1, 'name': '示例保险', 'salesStatus': 'on_sale'}])
        self.assertEqual(gateway.urls, [])


class PropertyRoutingTests(unittest.TestCase):
    CASES = (
        ('https://property.picc.com.cn/', 'piccproperty'),
        ('https://www.chinalife-p.com.cn/', 'chinalifep_property'),
        ('https://property.pingan.com/', 'pingan_property'),
        ('https://www.ccic-net.com.cn/', 'dadi_property'),
        ('https://www.sinosafe.com.cn/', 'sinosafe_property'),
        ('https://caixian.cntaiping.com/', 'cntaiping_property'),
        ('https://property.cic.cn/', 'cic_group'),
        ('https://www.sinosig.com/', 'sinosig_group'),
        ('https://property.sinosig.com/', 'sinosig_property'),
        ('https://pc.ehuatai.com/', 'ehuatai_group'),
        ('https://www.95505.com.cn/', 'shenergy_property'),
        ('https://www.yaic.com.cn/', 'yaic_property'),
        ('https://www.alltrust.com.cn/', 'alltrust_property'),
        ('https://www.bankofchina.com/bocins/', 'bocins_property'),
        ('http://www.ab-insurance.com/', 'anbang_property'),
    )

    def test_every_property_site_routes_to_its_own_adapter(self):
        registry = CompanyRegistry(FakeGateway())
        for site, expected in self.CASES:
            with self.subTest(site=site):
                self.assertEqual(registry.adapter_key({'officialSiteUrl': site}), expected)

    def test_property_subsidiary_on_the_group_domain_is_split_by_name(self):
        """阳光财险的官网就是集团站 www.sinosig.com，只能靠公司名分流。"""
        registry = CompanyRegistry(FakeGateway())
        self.assertEqual(registry.adapter_key(
            {'name': '阳光财产保险股份有限公司', 'officialSiteUrl': 'https://www.sinosig.com/'}),
            'sinosig_property')
        self.assertEqual(registry.adapter_key(
            {'name': '阳光保险集团股份有限公司', 'officialSiteUrl': 'https://www.sinosig.com/'}),
            'sinosig_group')

    def test_generic_hosts_still_fall_through(self):
        registry = CompanyRegistry(FakeGateway())
        self.assertIsNone(registry.adapter_key({'officialSiteUrl': 'https://www.example-insurance.com/'}))


# ---------------------------------------------------------------- 第四批（浙商 / 都邦 / 国泰 / 现代 / 利宝）


class BodyGateway:
    """按 (URL 子串, 请求体子串) 路由的假网关：适合 POST 表单接口。"""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    async def fetch_page(self, url, request=None):
        body = (request or {}).get('body') or b''
        if isinstance(body, bytes):
            body = body.decode('utf-8', 'ignore')
        self.calls.append((url, body))
        for url_part, body_part, value in self.routes:
            if url_part in url and body_part in body:
                if isinstance(value, Exception):
                    raise value
                return {'url': url, 'html': value}
        raise RuntimeError(f'未配置的地址：{url} {body}')


def zsins_payload(rows, pages=1):
    return json.dumps({'code': 0, 'msg': '操作成功',
                       'data': {'pages': pages, 'page': {'rows': rows}}}, ensure_ascii=False)


class ZsinsTests(unittest.TestCase):
    def test_doc_kind_reads_title_suffix(self):
        self.assertEqual(zsins_kind('浙商财产保险股份有限公司…保险条款'), 'clause')
        self.assertEqual(zsins_kind('浙商财产保险股份有限公司…保险费率'), 'rate_table')
        self.assertEqual(zsins_kind('…产品说明文件'), 'prospectus')
        # 分类分级清单不是产品资料。
        self.assertIsNone(zsins_kind('产品分类分级清单'))
        self.assertIsNone(zsins_kind('机动车辆保险目录'))


class ZsinsDiscoverTests(unittest.IsolatedAsyncioTestCase):
    async def test_walks_every_category_and_filters_non_pdf(self):
        rows = [
            {'fulltitle': '浙商财产保险股份有限公司企财险附加扩展条款', 'pdfpath': '/profile/upload/a.pdf'},
            {'fulltitle': '浙商财产保险股份有限公司企财险附加扩展费率', 'pdfpath': '/profile/upload/b.pdf'},
            {'fulltitle': '产品分类分级清单', 'pdfpath': '/profile/upload/c.pdf'},
            {'fulltitle': '机动车辆保险目录', 'pdfpath': '/profile/upload/d.xlsx'},
            {'fulltitle': '机动车辆保险条款', 'pdfpath': '/profile/upload/e.zip'},
        ]
        routes = [('/service/getList', f'dir={dir_}&', zsins_payload(rows))
                  for dir_, _ in ZSINS_CATEGORIES]
        gateway = BodyGateway(routes)
        result = await ZsinsPropertyAdapter(gateway).discover_documents(
            {'name': '浙商财险'}, [{'id': 1, 'name': '浙商财产保险股份有限公司企财险附加扩展条款'}])
        # 传了产品集时，匹配不上产品的费率表不产生候选（否则就是一批无法归属的下载）。
        self.assertEqual([(c['type'], c['productIds']) for c in result['candidates']],
                         [('clause', [1])])
        self.assertEqual(result['pageFailures'], [])
        self.assertEqual(len(result['searchedPages']), len(ZSINS_CATEGORIES))
        self.assertEqual(result['notFoundProductIds'], [])

    async def test_category_failure_keeps_everything_unsearched(self):
        gateway = BodyGateway([('/service/getList', 'dir=jkx&', RuntimeError('HTTP 502'))])
        result = await ZsinsPropertyAdapter(gateway).discover_documents(
            {'name': '浙商财险'}, [{'id': 9, 'name': '某产品'}])
        self.assertEqual(result['candidates'], [])
        self.assertEqual(result['unsearchedProductIds'], [9])
        self.assertTrue(any('健康险' in f['message'] for f in result['pageFailures']))

    async def test_page_cap_is_reported_instead_of_silently_trimmed(self):
        # 服务端说 999 页，适配器只扫 20 页：必须记失败 + 整批 unsearched，
        # 否则报告会把「没扫到」说成「官网没有」。
        rows = [{'fulltitle': '浙商财产保险股份有限公司企财险条款', 'pdfpath': '/profile/upload/a.pdf'}]
        routes = [('/service/getList', f'dir={dir_}&', zsins_payload(rows, pages=999))
                  for dir_, _ in ZSINS_CATEGORIES]
        result = await ZsinsPropertyAdapter(BodyGateway(routes)).discover_documents(
            {'name': '浙商财险'}, [{'id': 5, 'name': '浙商财产保险股份有限公司企财险条款'}])
        self.assertTrue(any('上限' in failure['message'] for failure in result['pageFailures']))
        self.assertEqual(result['unsearchedProductIds'], [5])
        self.assertEqual(result['notFoundProductIds'], [])


class DubonTests(unittest.TestCase):
    def test_clean_name_and_kind(self):
        self.assertEqual(dubon_clean('都邦财产保险股份有限公司抵押财产综合险（2026版）条款.pdf'),
                         '都邦财产保险股份有限公司抵押财产综合险（2026版）条款')
        self.assertEqual(dubon_clean('某条款(1).pdf'), '某条款')
        self.assertEqual(dubon_kind('…保险条款'), 'clause')
        self.assertEqual(dubon_kind('贵地都邦…责任保险费率表（贵州专用）'), 'rate_table')
        # 老备案名里没有「条款」二字，这一页只放条款，缺省也算条款。
        self.assertEqual(dubon_kind('都邦(备案)〔2009〕N44号-诊所医疗责任保险'), 'clause')

    def test_parse_page_keeps_word_hrefs_and_dedupes(self):
        html = """
        <ul>
          <li><a href="/u/userfiles/files/a.pdf">都邦财产保险股份有限公司甲保险条款.doc</a></li>
          <li><a href="/u/userfiles/files/a.pdf">都邦财产保险股份有限公司甲保险条款.doc</a></li>
          <li><a href="/u/userfiles/files/b.docx">都邦财产保险股份有限公司乙保险条款.docx</a></li>
        </ul>
        """
        items = dubon_parse(html)
        # .docx 不再跳过：源站只给 Word 原件，入库侧转 PDF；同 href 仍然去重。
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]['kind'], 'clause')
        self.assertTrue(items[0]['url'].endswith('/u/userfiles/files/a.pdf'))
        self.assertTrue(items[1]['url'].endswith('/u/userfiles/files/b.docx'))


class DubonDiscoverTests(unittest.IsolatedAsyncioTestCase):
    async def test_matches_products_and_reports_not_found(self):
        html = ('<ul><li><a href="/u/x/a.pdf">都邦财产保险股份有限公司甲保险条款</a></li>'
                '<li><a href="/u/x/b.pdf">都邦财产保险股份有限公司乙保险条款</a></li></ul>')
        routes = [(f'/{cat}.jhtml', '', html if cat == '604' else '<ul></ul>')
                  for cat, _ in DUBON_CATEGORIES]
        result = await DubonPropertyAdapter(BodyGateway(routes)).discover_documents(
            {'name': '都邦财险'}, [{'id': 1, 'name': '都邦财产保险股份有限公司甲保险'}])
        self.assertEqual([c['productIds'] for c in result['candidates']], [[1]])
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertEqual(len(result['searchedPages']), len(DUBON_CATEGORIES))


def next_page(payload):
    return ('<html><body><script id="__NEXT_DATA__" type="application/json">'
            + json.dumps(payload, ensure_ascii=False) + '</script></body></html>')


def cathay_list(rows, total=None):
    return next_page({'props': {'pageProps': {'content': {
        'list': rows,
        'page': {'totalRecords': str(total if total is not None else len(rows)),
                 'current': '1', 'pageSize': '10'}}}}})


CATHAY_SEED = next_page({'props': {'pageProps': {'sidebar': [
    {'id': '116', 'name': '基本信息', 'fileType': '1', 'son_array': [
        {'id': '160', 'name': '产品基本信息', 'fileType': '1', 'son_array': [
            {'id': '161', 'name': '企业财产险', 'fileType': '1', 'son_array': [
                {'id': '192', 'name': '在售主险', 'fileType': '4', 'son_array': []},
                {'id': '230', 'name': '停售', 'fileType': '4', 'son_array': []},
            ]},
        ]},
    ]},
    {'id': '119', 'name': '专项信息', 'fileType': '1', 'son_array': [
        {'id': '136', 'name': '交强险', 'fileType': '1', 'son_array': []}]},
]}}})


class CathayTests(unittest.TestCase):
    def test_product_leaves_only_takes_filetype_four(self):
        sidebar = json.loads(CATHAY_SEED.split('type="application/json">')[1].split('</script>')[0])
        leaves = cathay_leaves(sidebar['props']['pageProps']['sidebar'])
        self.assertEqual(leaves, [('192', '企业财产险', '在售'), ('230', '企业财产险', '停售')])

    def test_page_content_reads_totals(self):
        total, rows = cathay_content(cathay_list([{'title': '甲', 'file_path': 'https://x/a.pdf'}], total=16))
        self.assertEqual(total, 16)
        self.assertEqual(rows[0]['title'], '甲')


class CathayDiscoverTests(unittest.IsolatedAsyncioTestCase):
    async def test_pages_through_each_leaf(self):
        routes = [
            ('id=192&page=1', '', cathay_list([{'title': '国泰甲保险（2026版）',
                                                'file_path': 'https://oss/a.pdf'}], total=16)),
            ('id=192&page=2', '', cathay_list([{'title': '国泰乙保险（2026版）',
                                                'file_path': 'https://oss/b.pdf'}], total=16)),
            ('id=230&page=1', '', cathay_list([{'title': '国泰停售保险', 'file_path': 'https://oss/c.pdf'}])),
            ('/information', '', CATHAY_SEED),
        ]
        gateway = BodyGateway(routes)
        result = await CathayPropertyAdapter(gateway).discover_documents(
            {'name': '国泰产险'}, [{'id': 1, 'name': '国泰甲保险（2026版）'}])
        self.assertEqual([c['type'] for c in result['candidates']], ['clause'])
        self.assertEqual(result['candidates'][0]['productIds'], [1])
        self.assertEqual(result['searchedSalesStatuses'], ['在售', '停售'])
        self.assertEqual(result['pageFailures'], [])

    async def test_seed_failure_means_nothing_searched(self):
        result = await CathayPropertyAdapter(BodyGateway([('/information', '', RuntimeError('连接重置'))])
                                             ).discover_documents({'name': '国泰产险'},
                                                                  [{'id': 1, 'name': '甲'}, {'id': 2, 'name': '乙'}])
        self.assertEqual(result['unsearchedProductIds'], [1, 2])
        self.assertEqual(result['notFoundProductIds'], [])


class HiInsTests(unittest.TestCase):
    def test_parse_page_uses_body_paging_fields(self):
        pages, total, rows = hiins_parse(json.dumps({'status': 200, 'data': {'body': {
            'pages': 11, 'total': 1017, 'resultList': [{'title': '甲条款', 'url': 'https://cos/a.pdf'}]}}},
            ensure_ascii=False))
        self.assertEqual((pages, total), (11, 1017))
        self.assertEqual(rows[0]['title'], '甲条款')

    def test_parse_page_rejects_business_error(self):
        with self.assertRaises(ValueError):
            hiins_parse(json.dumps({'status': 500, 'msg': '栏目不存在: productInfo'}, ensure_ascii=False))


class HiInsDiscoverTests(unittest.IsolatedAsyncioTestCase):
    async def test_walks_pages_in_hundreds(self):
        page1 = json.dumps({'status': 200, 'data': {'body': {
            'pages': 2, 'total': 150,
            'resultList': [{'title': '现代甲条款', 'url': 'https://cos/a.pdf'}]}}}, ensure_ascii=False)
        page2 = json.dumps({'status': 200, 'data': {'body': {
            'pages': 2, 'total': 150,
            'resultList': [{'title': '现代乙条款', 'url': 'https://cos/b.pdf'}]}}}, ensure_ascii=False)
        gateway = BodyGateway([('pageNum=1&', '', page1), ('pageNum=2&', '', page2)])
        result = await HiInsChinaAdapter(gateway).discover_documents(
            {'name': '现代财险'}, [{'id': 1, 'name': '现代乙条款'}])
        self.assertEqual([c['productIds'] for c in result['candidates']], [[1]])
        self.assertEqual(len(gateway.calls), 2)


class LibertyTests(unittest.TestCase):
    def test_parse_page_prefers_anchor_text_and_falls_back_to_filename(self):
        html = """
        <div class="post-content"><p>
          <a href="https://www.libertymutual.com.cn/upload/pdf/A.pdf">C0000603-展览会责任保险条款</a>
          <a href="https://www.libertymutual.com.cn/upload/pdf/%E5%88%A9%E5%AE%9D%E7%94%B2%E4%BF%9D%E9%99%A9%E6%9D%A1%E6%AC%BE.pdf"></a>
          <a href="https://www.libertymutual.com.cn/upload/pdf/A.pdf">C0000603-展览会责任保险条款</a>
        </p></div>
        """
        items = liberty_parse(html)
        self.assertEqual([item['title'] for item in items],
                         ['C0000603-展览会责任保险条款', '利宝甲保险条款'])
        self.assertEqual(items[0]['kind'], 'clause')

    def test_doc_kind_marks_prospectus(self):
        self.assertEqual(liberty_kind('某产品说明书'), 'prospectus')
        self.assertEqual(liberty_kind('某保险条款'), 'clause')


class LibertyDiscoverTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_page_per_category(self):
        html = ('<a href="https://www.libertymutual.com.cn/upload/pdf/a.pdf">利宝甲保险条款</a>')
        routes = [(f'/archives/{slug}.html', '', html if slug == 'shang-ye-bao-xian-ze-ren-xian' else '<p></p>')
                  for slug, _ in LIBERTY_CATEGORIES]
        result = await LibertyPropertyAdapter(BodyGateway(routes)).discover_documents(
            {'name': '利宝保险'}, [{'id': 3, 'name': '利宝甲保险条款'}])
        self.assertEqual([c['productIds'] for c in result['candidates']], [[3]])
        self.assertEqual(len(result['searchedPages']), len(LIBERTY_CATEGORIES))


class Batch4RoutingTests(unittest.TestCase):
    def test_routes(self):
        registry = CompanyRegistry(None)
        cases = {'https://www.zsins.com/': 'zsins',
                 'https://www.dbic.com.cn/': 'dubon',
                 'https://www.cathay-ins.com.cn/': 'cathay',
                 'https://www.hi-ins.com.cn/': 'hiins',
                 'https://www.libertymutual.com.cn/': 'liberty'}
        for url, key in cases.items():
            self.assertEqual(registry.adapter_key({'officialSiteUrl': url}), key)


class TaishanTests(unittest.TestCase):
    def test_parse_page_reads_title_link_and_category(self):
        html = """
        <ul>
          <li class="info-li">
            <div class="inhead-l"><a href="/upload/admin/20251231/a.pdf">泰山财险现金保险（2025版）</a></div>
            <div class="inhead-r fenlei-item">P1</div>
            <div class="inhead-r">企财险</div>
            <!--<div class="inhead-r"><a href="/upload/admin/20251231/a.pdf">下载</a></div>-->
          </li>
          <li class="info-li">
            <div class="inhead-l"><a href="https://www.taishanpic.com.cn/ebusines/x/1.doc">安装工程一切险</a></div>
            <div class="inhead-r fenlei-item">P1</div>
            <div class="inhead-r">工程险</div>
          </li>
        </ul>
        """
        items = taishan_parse(html)
        self.assertEqual([item['title'] for item in items],
                         ['泰山财险现金保险（2025版）', '安装工程一切险'])
        self.assertEqual(items[0]['url'], 'https://www.taishanpic.com/upload/admin/20251231/a.pdf')
        self.assertEqual(items[0]['category'], '企财险')
        self.assertEqual(items[1]['url'],
                         'https://www.taishanpic.com.cn/ebusines/x/1.doc')

    def test_doc_kind_and_sales_status(self):
        self.assertEqual(taishan_kind('某产品费率表'), 'rate_table')
        self.assertEqual(taishan_kind('补充产品说明书（一）'), 'prospectus')
        html = ('<li class="info-li"><div class="inhead-l">'
                '<a href="/upload/a.pdf">泰山财险企财险附加保险（2020版）-已停售</a></div>'
                '<div class="inhead-r fenlei-item">P1</div>'
                '<div class="inhead-r">企财险</div></li>')
        self.assertEqual(taishan_parse(html)[0]['salesStatus'], '停售')

    def test_total_pages_reads_query_string_pager(self):
        html = ('<li class="page-item"><a class="page-link" href="/index/news/newslist/cid/73.html?page=2">2</a></li>'
                '<li class="page-item"><a class="page-link" href="/index/news/newslist/cid/73.html?page=47">47</a></li>')
        self.assertEqual(taishan_pages(html), 47)


class TaishanDiscoverTests(unittest.IsolatedAsyncioTestCase):
    async def test_walks_pages_and_keeps_word_originals(self):
        first = """
        <ul>
          <li class="info-li"><div class="inhead-l"><a href="/upload/a.pdf">泰山财险甲保险</a></div>
            <div class="inhead-r fenlei-item">P1</div><div class="inhead-r">企财险</div></li>
          <li class="info-li"><div class="inhead-l"><a href="/upload/b.doc">泰山财险乙保险</a></div>
            <div class="inhead-r fenlei-item">P1</div><div class="inhead-r">企财险</div></li>
        </ul>
        <li class="page-item"><a class="page-link" href="/index/news/newslist/cid/73.html?page=2">2</a></li>
        """
        second = """
        <ul>
          <li class="info-li"><div class="inhead-l"><a href="/upload/c.pdf">泰山财险丙保险</a></div>
            <div class="inhead-r fenlei-item">P1</div><div class="inhead-r">责任保险</div></li>
        </ul>
        """
        gateway = BodyGateway([('/newslist/cid/73.html?page=2', '', second),
                              ('/newslist/cid/73.html', '', first)])
        result = await TaishanPropertyAdapter(gateway).discover_documents(
            {'name': '泰山财产保险'},
            [{'id': 1, 'name': '泰山财险甲保险'}, {'id': 2, 'name': '泰山财险乙保险'},
             {'id': 3, 'name': '泰山财险丙保险'}])
        self.assertEqual([c['productIds'] for c in result['candidates']], [[1], [2], [3]])
        self.assertEqual(len(result['searchedPages']), 2)
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertEqual(result['unsearchedProductIds'], [])

    async def test_first_page_failure_marks_everything_unsearched(self):
        gateway = BodyGateway([('/newslist/cid/73.html', '', RuntimeError('HTTP 503'))])
        result = await TaishanPropertyAdapter(gateway).discover_documents(
            {'name': '泰山财产保险'}, [{'id': 1, 'name': '泰山财险甲保险'}])
        self.assertEqual(result['unsearchedProductIds'], [1])
        self.assertEqual(result['pageFailures'][0]['productIds'], [1])


class Batch5RoutingTests(unittest.TestCase):
    def test_routes(self):
        registry = CompanyRegistry(None)
        for url in ('https://www.taishanpic.com/', 'https://www.taishanpic.com.cn/'):
            self.assertEqual(registry.adapter_key({'officialSiteUrl': url}), 'taishan_property')


DINGHE_FEED = json.dumps([
    {'productName': '鼎和私家车保险', 'list': [
        {'recordName': '鼎和财产保险股份有限公司机动车商业保险示范条款（2020版）',
         'recordNumber': '(鼎和财险)(备-机动车辆保险)[2026](主)001号',
         'productKindLink': 'https://www.edhic.com/shop/terms/car/a.pdf'},
        {'recordName': '鼎和财产保险股份有限公司机动车商业保险示范条款（2020版）',
         'productKindLink': 'https://www.edhic.com/shop/terms/car/a.pdf'},
        {'recordName': '鼎和财险某附加条款（互联网专属）',
         'productKindLink': 'https://www.edhic.com/SunTRM/servlet/GetImage?UhF+OU/NO='},
        {'recordName': '空地址行', 'productKindLink': ''},
    ]},
    {'productName': '燃气安全险', 'list': [
        {'recordName': '鼎和财产保险股份有限公司燃气用户综合保险（2025版）费率表',
         'productKindLink': 'https://www.edhic.com/shop/terms/gas/b.pdf'},
    ]},
], ensure_ascii=False)


class DingheTests(unittest.TestCase):
    def test_parse_feed_dedupes_and_keeps_dynamic_links(self):
        items = dinghe_feed(DINGHE_FEED)
        self.assertEqual([item['title'] for item in items], [
            '鼎和财产保险股份有限公司机动车商业保险示范条款（2020版）',
            '鼎和财险某附加条款（互联网专属）',
            '鼎和财产保险股份有限公司燃气用户综合保险（2025版）费率表'])
        self.assertEqual(items[1]['url'],
                         'https://www.edhic.com/SunTRM/servlet/GetImage?UhF+OU/NO=')
        self.assertEqual(items[0]['kind'], 'clause')
        self.assertEqual(items[2]['kind'], 'rate_table')

    def test_doc_kind_marks_prospectus_and_cash_value(self):
        self.assertEqual(dinghe_kind('某产品产品说明书'), 'prospectus')
        self.assertEqual(dinghe_kind('某产品现金价值表'), 'cash_value_table')


class DingheDiscoverTests(unittest.IsolatedAsyncioTestCase):
    async def test_matches_products_from_single_feed(self):
        gateway = BodyGateway([('/ProductDisclosureJson.json', '', DINGHE_FEED)])
        result = await DinghePropertyAdapter(gateway).discover_documents(
            {'name': '鼎和财产保险'},
            [{'id': 1, 'name': '鼎和财产保险股份有限公司机动车商业保险示范条款（2020版）'},
             {'id': 2, 'name': '不存在的产品'}])
        self.assertEqual([c['productIds'] for c in result['candidates']], [[1]])
        self.assertEqual(result['notFoundProductIds'], [2])
        self.assertTrue(result['searchedPages'][0].endswith('ProductDisclosureJson.json'))
        self.assertEqual(result['candidates'][0]['sourcePageUrl'],
                         'https://www.edhic.com/shop/xxpl/cpxxpl')

    async def test_feed_failure_marks_everything_unsearched(self):
        gateway = BodyGateway([('/ProductDisclosureJson.json', '', RuntimeError('HTTP 502'))])
        result = await DinghePropertyAdapter(gateway).discover_documents(
            {'name': '鼎和财产保险'}, [{'id': 9, 'name': '任意产品'}])
        self.assertEqual(result['unsearchedProductIds'], [9])
        self.assertEqual(result['pageFailures'][0]['productIds'], [9])


class Batch6RoutingTests(unittest.TestCase):
    def test_routes(self):
        registry = CompanyRegistry(None)
        self.assertEqual(registry.adapter_key({'officialSiteUrl': 'https://www.edhic.com/'}),
                         'dinghe_property')
