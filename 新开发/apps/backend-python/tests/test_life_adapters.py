import json
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from baoxian_api.abchinalife_adapter import AbcLifeAdapter
from baoxian_api.abchinalife_adapter import page_url as abc_page_url
from baoxian_api.abchinalife_adapter import parse_rows as parse_abc
from baoxian_api import bpic_adapter
from baoxian_api.bpic_adapter import BpicPropertyAdapter
from baoxian_api.bpic_adapter import clean_name as bpic_clean
from baoxian_api.bpic_adapter import doc_kind as bpic_kind
from baoxian_api.bpic_adapter import parse_page as bpic_parse
from baoxian_api.guorenpcic_adapter import GuorenPropertyAdapter
from baoxian_api.guorenpcic_adapter import format_info as guoren_format_info
from baoxian_api.guorenpcic_adapter import parse_page as guoren_parse
from baoxian_api.guorenpcic_adapter import row_documents as guoren_documents
from baoxian_api.tkcn_adapter import TkCnAdapter
from baoxian_api.tkcn_adapter import clause_kind as tk_clause_kind
from baoxian_api.tkcn_adapter import description_rows as tk_description_rows
from baoxian_api.tkcn_adapter import parse_page as tk_parse
from baoxian_api.msins_adapter import MsInsChinaAdapter
from baoxian_api.msins_adapter import catalogue_url as msins_catalogue_url
from baoxian_api.msins_adapter import is_error_page as msins_is_error
from baoxian_api.msins_adapter import parse_items as msins_parse
from baoxian_api.zhongan_adapter import ZhonganOnlineAdapter
from baoxian_api.zhongan_adapter import doc_kind as zhongan_kind
from baoxian_api.zhongan_adapter import parse_page as zhongan_parse
from baoxian_api.zhongan_adapter import product_title as zhongan_title
from baoxian_api.zhufengic_adapter import ZhufengPropertyAdapter
from baoxian_api.zhufengic_adapter import parse_rows as zhufeng_parse
from baoxian_api.bocommlife_adapter import BocommLifeAdapter
from baoxian_api.bocommlife_adapter import page_count as bocom_page_count
from baoxian_api.bocommlife_adapter import page_url as bocom_page_url
from baoxian_api.bocommlife_adapter import parse_detail as bocom_parse_detail
from baoxian_api.bocommlife_adapter import parse_list as bocom_parse_list
from baoxian_api.ccblife_adapter import CcbLifeAdapter, parse_page, product_name
from baoxian_api.avivacofco_adapter import AvivaCofcoAdapter, parse_page as parse_aviva
from baoxian_api.axatp_adapter import AxaTianpingPropertyAdapter
from baoxian_api.axatp_adapter import parse_payload as axa_parse
from baoxian_api.axatp_adapter import document_attachments as axa_attachments
from baoxian_api.chinalife_adapter import ChinaLifeAdapter
from baoxian_api.chinapostlife_adapter import (ChinapostLifeAdapter,
                                               page_count as post_page_count)
from baoxian_api.citicprudential_adapter import CiticPrudentialAdapter
from baoxian_api.citicprudential_adapter import file_target as citic_file_target
from baoxian_api.citicprudential_adapter import parse_page as citic_parse_page
from baoxian_api.citicprudential_adapter import total_pages as citic_total_pages
from baoxian_api.fundelife_adapter import FundeLifeAdapter
from baoxian_api.fundelife_adapter import parse_list as parse_funde
from baoxian_api.manulifesinochem_adapter import ManulifeSinochemAdapter
from baoxian_api.manulifesinochem_adapter import parse_page as parse_manulife
from baoxian_api.newchinalife_adapter import NewChinaLifeAdapter
from baoxian_api.newchinalife_adapter import parse_detail as xh_detail
from baoxian_api.newchinalife_adapter import parse_page as parse_xh
from baoxian_api.chinapostlife_adapter import parse_detail as post_parse_detail
from baoxian_api.chinapostlife_adapter import parse_list as post_parse_list
from baoxian_api.generalichina_adapter import GeneraliChinaAdapter
from baoxian_api.generalichina_adapter import parse_detail as gl_parse_detail
from baoxian_api.generalichina_adapter import parse_list as gl_parse_list
from baoxian_api.generalichina_adapter import product_name as gl_product_name
from baoxian_api.cinacmb_adapter import CinacmbAdapter, clause_url, parse_page as parse_cmb
from baoxian_api.company_registry import CompanyRegistry
from baoxian_api.icbcaxa_adapter import IcbcAxaAdapter, parse_page as parse_icbc
from baoxian_api.pinganlife_adapter import (PinganLifeAdapter, attachments_of,
                                            parse_list)
from baoxian_api.sinosiglife_adapter import SinosigLifeAdapter
from baoxian_api.taikanglife_adapter import TaikangLifeAdapter
from baoxian_api.taikanglife_adapter import parse_page as parse_taikang


class LifeAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def test_chinalife_paginates_and_matches_exact_product_name(self):
        class Gateway:
            def __init__(self): self.pages = []
            async def fetch_page(self, url):
                page = int(parse_qs(urlsplit(url).query)['page'][0]); self.pages.append(page)
                rows = [{'productname': '示例年金保险', 'clause': '/a.pdf', 'productdescription': '/b.pdf', 'ratestable': '/c.pdf', 'cashvalue': '/d.pdf'}] if page == 2 else [{'productname': '其他'}]
                return {'url': url, 'html': json.dumps({'count': 16, 'list': rows}, ensure_ascii=False)}
        gateway = Gateway()
        result = await ChinaLifeAdapter(gateway).discover_documents({'id': 1, 'name': '中国人寿'}, [{'id': 10, 'name': '示例年金保险'}, {'id': 11, 'name': '示例年金保险B款'}])
        self.assertEqual(gateway.pages, [1, 2])
        self.assertEqual({item['type'] for item in result['candidates']}, {'clause', 'prospectus', 'rate_table', 'cash_value_table'})
        self.assertTrue(all(item['productIds'] == [10] and item['snapshotKind'] == 'api_response' for item in result['candidates']))


CCB_PAGE = """
<div id="data">
  <p data-type="在售" data-cl="寿险" data-sj="2026-10-30"
     data-name="建信人寿龙耀瑞家（臻享版）终身寿险（分红型）">
    <span>建信人寿龙耀瑞家（臻享版）终身寿险（分红型）</span>
    <span>
      <!--a th:if="${imgState1.first}" th:href="${img1.url}">产品条款</a-->
      <a target="_cp" href="/html/6182/static/attach/20261030193226481-HF3N63Hi.pdf">产品条款</a>
      <a target="_cp" href="/html/6182/static/attach/20261030193249953-kr7u78Dt.pdf">费率表</a>
      <a target="_cp" href="/html/6182/static/attach/20261030193303661-k7lQngkK.pdf">现金价值表</a>
      <a target="_cp" href="/html/6182/static/attach/20261030193312873-AAAA.pdf">产品说明</a>
    </span>
  </p>
  <p data-type="停售" data-cl="健康险" data-sj="2019-01-01"
     data-name="建信人寿附加住院医疗保险">
    <a href="/html/6182/static/attach/old.pdf">产品条款</a>
  </p>
  <p data-type="在售" data-cl="年金险" data-sj="2021-01-01"
     data-name="建信人寿暂无资料年金保险"></p>
</div>
"""


class CcbLifeParseTest(unittest.TestCase):
    def test_parses_every_product_block(self):
        rows = parse_page(CCB_PAGE)
        self.assertEqual([row['name'] for row in rows],
                         ['龙耀瑞家（臻享版）终身寿险（分红型）',
                          '附加住院医疗保险', '暂无资料年金保险'])
        self.assertEqual([row['status'] for row in rows], ['在售', '停售', '在售'])
        self.assertEqual(rows[0]['category'], '寿险')
        self.assertEqual(rows[0]['date'], '2026-10-30')

    def test_four_document_types_are_recognised(self):
        rows = parse_page(CCB_PAGE)
        kinds = [document['kind'] for document in rows[0]['documents']]
        self.assertEqual(kinds, ['clause', 'rate_table', 'cash_value_table', 'prospectus'])

    def test_commented_out_template_link_is_not_collected(self):
        rows = parse_page(CCB_PAGE)
        urls = [document['url'] for document in rows[0]['documents']]
        self.assertFalse(any('img1.url' in url for url in urls))
        self.assertEqual(len(urls), 4)

    def test_relative_pdf_paths_are_absolute(self):
        rows = parse_page(CCB_PAGE)
        self.assertTrue(rows[0]['documents'][0]['url'].startswith(
            'https://www.ccb-life.com.cn/html/6182/static/attach/'))

    def test_product_without_documents_is_kept_but_empty(self):
        rows = parse_page(CCB_PAGE)
        self.assertEqual(rows[2]['documents'], [])

    def test_company_prefix_is_stripped(self):
        self.assertEqual(product_name('建信人寿龙耀金生终身寿险'), '龙耀金生终身寿险')
        self.assertEqual(product_name('建信人寿保险股份有限公司某某保险'), '某某保险')
        self.assertEqual(product_name('  '), '')


class FakeGateway:
    def __init__(self, html):
        self.html = html

    async def fetch_page(self, url, options=None):
        if isinstance(self.html, Exception):
            raise self.html
        return {'url': url, 'html': self.html}


class CcbLifeDiscoverTest(unittest.IsolatedAsyncioTestCase):
    def products(self):
        return [{'id': 1, 'name': '龙耀瑞家（臻享版）终身寿险（分红型）'},
                {'id': 2, 'name': '附加住院医疗保险'},
                {'id': 3, 'name': '官网没有的产品'}]

    async def test_candidates_carry_product_ids_and_source(self):
        adapter = CcbLifeAdapter(FakeGateway(CCB_PAGE))
        result = await adapter.discover_documents({'name': '建信人寿'}, self.products())
        self.assertEqual(len(result['candidates']), 5)
        self.assertEqual(result['searchedProductIds'], [1, 2, 3])
        self.assertEqual(result['notFoundProductIds'], [3])
        self.assertEqual(result['unsearchedProductIds'], [])
        self.assertEqual(result['searchedSalesStatuses'], ['在售', '停售'])
        first = result['candidates'][0]
        self.assertEqual(first['productIds'], [1])
        self.assertEqual(first['type'], 'clause')
        self.assertEqual(first['snapshotKind'], 'html_excerpt')
        self.assertEqual(first['sourcePageUrl'],
                         'https://www.ccb-life.com.cn/html/6182/3131/index.html')
        self.assertIn('建信人寿', first['sourceText'])

    async def test_empty_page_is_reported_as_failure_not_not_found(self):
        adapter = CcbLifeAdapter(FakeGateway('<div id="data"></div>'))
        result = await adapter.discover_documents({'name': '建信人寿'}, self.products())
        self.assertEqual(result['candidates'], [])
        self.assertEqual(result['unsearchedProductIds'], [1, 2, 3])
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertEqual(len(result['pageFailures']), 1)

    async def test_network_error_is_reported_as_failure(self):
        adapter = CcbLifeAdapter(FakeGateway(RuntimeError('boom')))
        result = await adapter.discover_documents({'name': '建信人寿'}, self.products())
        self.assertEqual(result['unsearchedProductIds'], [1, 2, 3])
        self.assertIn('建信人寿', result['pageFailures'][0]['message'])


class CcbLifeRoutingTest(unittest.TestCase):
    def test_ccb_life_route(self):
        registry = CompanyRegistry(None)
        self.assertEqual(registry.adapter_key({'officialSiteUrl': 'https://www.ccb-life.com.cn/'}),
                         'ccblife')
        self.assertEqual(registry.adapter_key({'officialSiteUrl': 'https://elife.ccb-life.com.cn/'}),
                         'ccblife')


CMB_RESPONSE = json.dumps({
    'code': 200, 'message': 'success',
    'data': {'total': 5, 'currentPage': 1, 'list': [
        {'lname': '招商信诺和瑞长盈终身寿险A款（分红型）', 'lid': 2756,
         'tkInfo': '2026-11-24 00:00:00|/sc/doc/tiaokuan/herui.pdf'},
        {'lname': '招商信诺百万医疗保险B款（互联网专属）', 'lid': 2753,
         'tkInfo': '2026-11-10 00:00:00|/sc/doc/tiaokuan/baiwan.pdf'},
        {'lname': '没有文件的记录', 'lid': 1, 'tkInfo': ''},
    ]},
}, ensure_ascii=False)


class CinacmbParseTest(unittest.TestCase):
    def test_total_is_page_count_and_rows_are_parsed(self):
        total, rows = parse_cmb(CMB_RESPONSE)
        self.assertEqual(total, 5)
        self.assertEqual([row['name'] for row in rows],
                         ['和瑞长盈终身寿险A款（分红型）', '百万医疗保险B款（互联网专属）'])
        self.assertEqual(rows[0]['date'], '2026-11-24')
        self.assertTrue(rows[0]['url'].startswith('https://www.cignacmb.com/sc/doc/tiaokuan/'))

    def test_tkinfo_without_pipe_still_works(self):
        self.assertEqual(clause_url('/sc/doc/a.pdf'), 'https://www.cignacmb.com/sc/doc/a.pdf')
        self.assertEqual(clause_url(''), '')

    def test_error_code_raises(self):
        with self.assertRaises(ValueError):
            parse_cmb(json.dumps({'code': 500, 'message': '忙'}))


class CinacmbDiscoverTest(unittest.IsolatedAsyncioTestCase):
    async def test_paginates_all_pages_and_stops_at_total(self):
        calls = []

        class Gateway:
            async def fetch_page(self, url, request=None):
                body = request['body'].decode()
                type_code = body.split('&')[0].split('=')[1]
                page_number = int(body.split('&')[1].split('=')[1])
                calls.append((type_code, page_number))
                rows = [{'lname': '示例终身寿险', 'lid': 1,
                         'tkInfo': f'2026-01-0{min(page_number, 9)}'
                                   f'|/sc/doc/{type_code}-{page_number}.pdf'}]
                return {'url': url, 'html': json.dumps(
                    {'code': 200, 'data': {'total': 2, 'list': rows}}, ensure_ascii=False)}

        result = await CinacmbAdapter(Gateway()).discover_documents(
            {'name': '招商信诺'}, [{'id': 7, 'name': '示例终身寿险'}])
        self.assertEqual(calls, [('1', 1), ('1', 2), ('2', 1), ('2', 2)])
        self.assertEqual(len(result['candidates']), 4)
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertEqual(result['unsearchedProductIds'], [])


TAIKANG_PAGE = """
<table id="tb_tab_1" style="display:table;">
  <tr>
    <td><a href="javascript:void(0)">泰康长乐金生（尊享C）年金保险（分红型）</a></td>
    <td><select name="saleFile">
      <option selected="selected" value="">请选择</option>
      <option name="2652" productName="泰康长乐金生（尊享C）年金保险（分红型）"
              fileType="clause" enabled="Y" value="https://x.test/a.pdf">产品条款</option>
      <option name="2652" productName="泰康长乐金生（尊享C）年金保险（分红型）"
              fileType="rate" enabled="Y" value="https://x.test/b.pdf">产品费率表</option>
    </select></td>
  </tr>
</table>
<table id="tb_tab_2" style="display:none;">
  <tr>
    <td><select name="saleFile">
      <option name="1" productName="泰康老产品两全保险" fileType="cashValue" enabled="Y"
              value="https://x.test/c.pdf">产品现金价值全表</option>
      <option name="1" productName="泰康老产品两全保险" fileType="unknown" enabled="Y"
              value="https://x.test/d.pdf">说明文件</option>
      <option name="1" productName="泰康老产品两全保险" fileType="direction" enabled="Y"
              value="">产品说明书</option>
    </select></td>
  </tr>
</table>
"""


class TaikangLifeParseTest(unittest.TestCase):
    def test_two_tables_map_to_sale_status(self):
        rows = parse_taikang(TAIKANG_PAGE)
        self.assertEqual([row['status'] for row in rows], ['在售', '在售', '停售'])
        self.assertEqual([row['kind'] for row in rows], ['clause', 'rate_table', 'cash_value_table'])

    def test_unknown_file_type_and_empty_value_are_dropped(self):
        kinds = [row['kind'] for row in parse_taikang(TAIKANG_PAGE)]
        self.assertNotIn('unknown', kinds)
        self.assertEqual(len(kinds), 3)

    def test_product_name_prefix_is_stripped(self):
        rows = parse_taikang(TAIKANG_PAGE)
        self.assertEqual(rows[0]['name'], '长乐金生（尊享C）年金保险（分红型）')


class TaikangLifeDiscoverTest(unittest.IsolatedAsyncioTestCase):
    async def test_candidates_and_not_found(self):
        adapter = TaikangLifeAdapter(FakeGateway(TAIKANG_PAGE))
        result = await adapter.discover_documents(
            {'name': '泰康人寿'},
            [{'id': 1, 'name': '长乐金生（尊享C）年金保险（分红型）'},
             {'id': 2, 'name': '老产品两全保险'},
             {'id': 3, 'name': '官网没有'}])
        self.assertEqual(len(result['candidates']), 3)
        self.assertEqual(result['notFoundProductIds'], [3])
        self.assertEqual(result['searchedSalesStatuses'], ['在售', '停售'])
        self.assertEqual(result['searchedProductIds'], [1, 2, 3])


class PinganLifeTest(unittest.TestCase):
    def test_list_requires_success_code(self):
        rows = parse_list(json.dumps({'CODE': '00', 'MSG': '成功', 'DATA': [
            {'planCode': '4052', 'versionNo': '4052-1', 'clauseName': '平安长安盈终身寿险（互联网）',
             'clauseContent': '1', 'premAttachment': '1', 'productInstruction': '1',
             'existResvAttachment': '1'}]}))
        self.assertEqual(len(rows), 1)
        with self.assertRaises(ValueError):
            parse_list(json.dumps({'CODE': '500', 'MSG': '服务器现在有点忙'}))

    def test_only_fields_marked_present_produce_urls(self):
        documents = attachments_of({'planCode': '4052', 'versionNo': '4052-1',
                                    'clauseContent': '1', 'premAttachment': None,
                                    'productInstruction': '1'})
        self.assertEqual([document['kind'] for document in documents],
                         ['clause', 'prospectus'])
        self.assertIn('attachmentType=1', documents[0]['url'])
        self.assertIn('attachmentType=7', documents[1]['url'])
        self.assertIn('planCode=4052', documents[0]['url'])
        self.assertIn('versionNo=4052-1', documents[0]['url'])

    def test_cash_value_xlsx_is_never_collected(self):
        documents = attachments_of({'planCode': '1', 'versionNo': '1-1',
                                    'clauseContent': '1', 'existResvAttachment': '1'})
        self.assertEqual([document['kind'] for document in documents], ['clause'])
        self.assertFalse(any('attachmentType=12' in document['url'] for document in documents))

    def test_missing_plan_or_version_yields_nothing(self):
        self.assertEqual(attachments_of({'clauseContent': '1'}), [])


class PinganLifeDiscoverTest(unittest.IsolatedAsyncioTestCase):
    async def test_both_sale_statuses_are_queried(self):
        bodies = []

        class Gateway:
            async def fetch_page(self, url, request=None):
                payload = json.loads(request['body'].decode())
                bodies.append(payload['isOrNotSale'])
                flag = payload['isOrNotSale']
                rows = [{'planCode': f'code-{flag}', 'versionNo': f'{flag}-1',
                         'clauseName': '平安示例终身寿险',
                         'planSalesStatus': '在售' if flag == 'Y' else '停售',
                         'clauseContent': '1'}]
                return {'url': url, 'html': json.dumps(
                    {'CODE': '00', 'DATA': rows}, ensure_ascii=False)}

        result = await PinganLifeAdapter(Gateway()).discover_documents(
            {'name': '平安人寿'}, [{'id': 1, 'name': '平安示例终身寿险'}])
        self.assertEqual(bodies, ['Y', 'N'])
        self.assertEqual(len(result['candidates']), 2)
        self.assertEqual(result['searchedSalesStatuses'], ['在售', '停售'])
        self.assertEqual(result['candidates'][1]['sourceText'],
                         '平安示例终身寿险（平安人寿，停售，code-N）')


class LifeRoutingTest(unittest.TestCase):
    def test_new_life_routes(self):
        registry = CompanyRegistry(None)
        cases = {'https://life.pingan.com/': 'pinganlife',
                 'https://www.pingan.com/': 'pingan_group',
                 'https://www.taikanglife.com/': 'taikanglife',
                 'https://www.taikang.com/': 'taikang_group',
                 'https://www.cignacmb.com/': 'cinacmb',
                 'https://www.ccb-life.com.cn/': 'ccblife'}
        for site, expected in cases.items():
            with self.subTest(site=site):
                self.assertEqual(registry.adapter_key({'officialSiteUrl': site}), expected)


ICBC_PAGE = """
<div class="product-detail">
  <div class="product-detail-title">在售保险产品</div>
  <table class="salesOnlineTable"><tbody>
    <tr class="salesOnlineContent">
      <td>工银安盛人寿上海医保账户医疗保险</td>
      <td class="optionsManger">请选择
        <div class="chooseSalesOption">
          <p><a href="/attachmentDir/file/a.pdf">产品条款</a></p>
          <p><a href="/attachmentDir/file/b.pdf">产品费率表</a></p>
          <p><a href="/attachmentDir/file/c.pdf">产品说明/产品说明书</a></p>
          <p><a href="/attachmentDir/file/d.pdf">产品分类分级</a></p>
        </div>
      </td>
      <td>历史版本</td>
    </tr>
  </tbody></table>
</div>
<div class="product-detail other">
  <div class="product-detail-title">停售及变更产品</div>
  <table class="salesOnlineTable"><tbody>
    <tr class="salesOnlineContent">
      <td>工银安盛人寿老款两全保险</td>
      <td class="optionsManger">
        <div class="chooseSalesOption">
          <p><a href="/attachmentDir/file/e.pdf">产品条款</a></p>
          <p><a href="/attachmentDir/file/f.pdf">产品现金价值表</a></p>
        </div>
      </td>
    </tr>
  </tbody></table>
</div>
"""


class IcbcAxaParseTest(unittest.TestCase):
    def test_both_blocks_are_parsed_with_correct_status(self):
        rows = parse_icbc(ICBC_PAGE)
        self.assertEqual(len(rows), 5)
        self.assertEqual([row['status'] for row in rows],
                         ['在售', '在售', '在售', '停售', '停售'])

    def test_classification_label_is_skipped(self):
        labels = [row['label'] for row in parse_icbc(ICBC_PAGE)]
        self.assertNotIn('产品分类分级', labels)
        self.assertEqual([row['kind'] for row in parse_icbc(ICBC_PAGE)],
                         ['clause', 'rate_table', 'prospectus', 'clause', 'cash_value_table'])

    def test_company_prefix_is_stripped_and_urls_absolute(self):
        rows = parse_icbc(ICBC_PAGE)
        self.assertEqual(rows[0]['name'], '上海医保账户医疗保险')
        self.assertEqual(rows[0]['url'], 'https://www.icbc-axa.com/attachmentDir/file/a.pdf')


class IcbcAxaDiscoverTest(unittest.IsolatedAsyncioTestCase):
    async def test_candidates_carry_status_and_ids(self):
        adapter = IcbcAxaAdapter(FakeGateway(ICBC_PAGE))
        result = await adapter.discover_documents(
            {'name': '工银安盛'}, [{'id': 1, 'name': '上海医保账户医疗保险'},
                                   {'id': 2, 'name': '老款两全保险'},
                                   {'id': 3, 'name': '官网没有'}])
        self.assertEqual(len(result['candidates']), 5)
        self.assertEqual(result['notFoundProductIds'], [3])
        self.assertEqual(result['searchedSalesStatuses'], ['在售', '停售'])
        self.assertIn('停售', result['candidates'][3]['sourceText'])


AVIVA_ROW = """<tr><td>中英人寿鑫福长盈两全保险（分红型）</td><td>人寿保险</td><td>P3</td>
<td><div onmousedown="checkDiv('U_1')"><u>请选择</u></div>
<ul id="U_1">
<li><a href="#" onclick="getPDF3('L_1_TK','中英人寿鑫福长盈两全保险（分红型）','','条款','')">条款</a></li>
<li><a href="#" onclick="getPDF3('L_1_CP','中英人寿鑫福长盈两全保险（分红型）','','产品说明书','')">产品说明书</a></li>
<li><a href="#" onclick="getPDF3('L_1_FL','中英人寿鑫福长盈两全保险（分红型）','','费率表','')">费率表</a></li>
<li><a href="#" onclick="getPDF3('L_1_XJ','中英人寿鑫福长盈两全保险（分红型）','','现金价值表','')">现金价值表</a></li>
</ul></td></tr>"""
AVIVA_PAGE = '<table><tr><td colspan="4">说明：下述产品条款为最新版条款</td></tr>' \
             '<tr><td>产品名称</td><td>险种分类</td><td>分类分级</td><td>产品信息</td></tr>' \
             + AVIVA_ROW + '</table>'


class AvivaParseTest(unittest.TestCase):
    def test_header_and_note_rows_are_skipped(self):
        rows = parse_aviva(AVIVA_PAGE)
        self.assertEqual(len(rows), 4)
        self.assertEqual({row['name'] for row in rows}, {'鑫福长盈两全保险（分红型）'})

    def test_file_name_keeps_company_prefix(self):
        rows = parse_aviva(AVIVA_PAGE)
        url = rows[0]['url']
        self.assertIn('%E4%B8%AD%E8%8B%B1%E4%BA%BA%E5%AF%BF', url)  # 中英人寿
        self.assertTrue(url.startswith(
            'https://www.aviva-cofco.com.cn/static/pdf/product/'))

    def test_kind_mapping(self):
        self.assertEqual([row['kind'] for row in parse_aviva(AVIVA_PAGE)],
                         ['clause', 'prospectus', 'rate_table', 'cash_value_table'])


class AvivaDiscoverTest(unittest.IsolatedAsyncioTestCase):
    async def test_404_ends_a_column_without_failure(self):
        class Gateway:
            def __init__(self): self.calls = []

            async def fetch_page(self, url, request=None):
                self.calls.append(url)
                if url.endswith('list-3.shtml'):
                    raise type('E', (Exception,), {'status': 404})('404')
                if 'zscpxx' not in url:
                    raise type('E', (Exception,), {'status': 404})('404')
                if url.endswith('list-2.shtml'):
                    return {'url': url, 'html': '<table></table>'}
                return {'url': url, 'html': AVIVA_PAGE}

        gateway = Gateway()
        result = await AvivaCofcoAdapter(gateway).discover_documents(
            {'name': '中英人寿'}, [{'id': 1, 'name': '鑫福长盈两全保险（分红型）'}])
        self.assertEqual(result['pageFailures'], [])
        self.assertEqual(len(result['candidates']), 4)
        self.assertEqual(result['notFoundProductIds'], [])

    async def test_non_404_error_marks_batch_unsearched(self):
        class Gateway:
            async def fetch_page(self, url, request=None):
                raise type('E', (Exception,), {'status': 500})('500')

        result = await AvivaCofcoAdapter(Gateway()).discover_documents(
            {'name': '中英人寿'}, [{'id': 1, 'name': '任意产品'}])
        self.assertEqual(result['unsearchedProductIds'], [1])
        self.assertEqual(len(result['pageFailures']), 4)


class NewLifeRoutingTest(unittest.TestCase):
    def test_routes(self):
        registry = CompanyRegistry(None)
        self.assertEqual(registry.adapter_key({'officialSiteUrl': 'https://www.icbc-axa.com/'}),
                         'icbcaxa')
        self.assertEqual(
            registry.adapter_key({'officialSiteUrl': 'https://www.aviva-cofco.com.cn/website/sy/'}),
            'avivacofco')


class RoutedGateway:
    """按 URL 子串路由的假网关：routes 有序，先命中先用，都没命中就 404。"""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    async def fetch_page(self, url, options=None):
        self.calls.append(url)
        for pattern, value in self.routes:
            if pattern in url:
                if isinstance(value, Exception):
                    raise value
                return {'url': url, 'html': value}
        raise type('NotFound', (Exception,), {'status': 404})('404')


POST_LIST = """
<div class="list"><ul>
  <li><a href="./202611/t20261112_1.html" target="_blank"><h3>中邮示例终身寿险</h3><p></p></a></li>
  <li><a href="./202611/t20261112_2.html" target="_blank"><h3>中邮示例年金保险</h3><p></p></a></li>
</ul></div>
<div class="list"><ul>
  <li><a href="../info/info5/202602/t20260203_9.html"><h3>中邮某分公司公告</h3></a></li>
</ul></div>
<script>createPageHTML(2, 0, "index", "html","")</script>
"""

POST_LIST_PAGE2 = """
<div class="list"><ul>
  <li><a href="./202610/t20261030_3.html"><h3>中邮示例两全保险</h3></a></li>
</ul></div>
<script>createPageHTML(2, 1, "index", "html","")</script>
"""

POST_DETAIL = """
<div>
  <a href="./P0202611121.pdf">中邮示例终身寿险条款.pdf</a>
  <a href="./P0202611122.pdf">中邮示例终身寿险费率表.pdf</a>
  <a href="./P0202611123.pdf">中邮示例终身寿险产品说明书.pdf</a>
  <a href="./P0202611124.pdf">中邮示例终身寿险现金价值表.pdf</a>
</div>
"""

# 停售栏目：只有一条，且不在被测产品集里，用来验证栏目会被翻到但不产生额外请求。
POST_SOLD = """
<div class="list"><ul>
  <li><a href="./201906/t20190601_1.html"><h3>中邮停售示例保险</h3></a></li>
</ul></div>
<script>createPageHTML(1, 0, "index", "html","")</script>
"""

POST_DETAIL_SPARSE = """
<div><a href="./P0202611125.pdf">中邮示例两全保险 基本保险金额表.pdf</a>
<a href="./P0202611126.pdf">中邮示例两全保险条款.pdf</a></div>
"""


class ChinapostLifeParseTest(unittest.TestCase):
    def test_page_count_takes_max_and_defaults_to_one(self):
        self.assertEqual(post_page_count(POST_LIST), 2)
        self.assertEqual(post_page_count('<p>没有脚本</p>'), 1)

    def test_list_skips_news_links(self):
        rows = post_parse_list(POST_LIST)
        self.assertEqual([name for name, _ in rows], ['中邮示例终身寿险', '中邮示例年金保险'])

    def test_detail_drops_pdf_suffix_and_skips_unknown_kind(self):
        rows = post_parse_detail(POST_DETAIL_SPARSE,
                                 'https://www.chinapost-life.com/publish/publish1/publish1_3/publish1_3_1/202610/t3.html')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['kind'], 'clause')
        self.assertEqual(rows[0]['label'], '中邮示例两全保险条款')

    def test_detail_urls_are_absolute(self):
        rows = post_parse_detail(POST_DETAIL,
                                 'https://www.chinapost-life.com/publish/publish1/publish1_3/publish1_3_1/202611/t1.html')
        self.assertEqual([row['kind'] for row in rows],
                         ['clause', 'rate_table', 'prospectus', 'cash_value_table'])
        self.assertTrue(rows[0]['url'].startswith(
            'https://www.chinapost-life.com/publish/publish1/publish1_3/publish1_3_1/'))


class ChinapostLifeDiscoverTest(unittest.IsolatedAsyncioTestCase):
    def gateway(self):
        return RoutedGateway([
            ('publish1_3_1/index_1.html', POST_LIST_PAGE2),
            ('publish1_3_1/index.html', POST_LIST),
            ('publish1_3_1/202611/t20261112_1.html', POST_DETAIL),
            ('publish1_3_1/202610/t20261030_3.html', POST_DETAIL_SPARSE),
            ('publish1_3_2/index.html', POST_SOLD),
        ])

    async def test_walks_pages_and_detail_pages(self):
        gateway = self.gateway()
        result = await ChinapostLifeAdapter(gateway).discover_documents(
            {'name': '中邮人寿'},
            [{'id': 1, 'name': '示例终身寿险'},
             {'id': 2, 'name': '示例两全保险'},
             {'id': 3, 'name': '官网没有'}])
        self.assertEqual(len(result['candidates']), 5)
        self.assertEqual([row['type'] for row in result['candidates']],
                         ['clause', 'rate_table', 'prospectus', 'cash_value_table', 'clause'])
        self.assertEqual(result['notFoundProductIds'], [3])
        self.assertEqual(result['searchedSalesStatuses'], ['在售', '停售'])
        self.assertEqual(result['pageFailures'], [])
        self.assertEqual(result['searchedProductIds'], [1, 2, 3])
        self.assertEqual(len(result['searchedPages']), 3)  # 在售 2 页 + 停售 1 页
        # 未匹配的产品不发详情页请求
        self.assertFalse(any('t20261112_2.html' in url for url in gateway.calls))

    async def test_first_list_page_failure_marks_products_unsearched(self):
        gateway = RoutedGateway([
            ('publish1_3_1/index.html', RuntimeError('连接被重置')),
            ('publish1_3_2/index.html', POST_SOLD),
        ])
        result = await ChinapostLifeAdapter(gateway).discover_documents(
            {'name': '中邮人寿'}, [{'id': 1, 'name': '示例终身寿险'}])
        self.assertEqual(result['candidates'], [])
        self.assertEqual(result['unsearchedProductIds'], [1])
        self.assertEqual(len(result['pageFailures']), 1)
        self.assertIn('在售', result['pageFailures'][0]['message'])

    async def test_detail_failure_is_reported_without_faking_not_found(self):
        gateway = RoutedGateway([
            ('publish1_3_1/index.html', '<div class="list"><ul>'
                                       '<li><a href="./202611/t1.html"><h3>中邮示例终身寿险</h3></a></li>'
                                       '</ul></div><script>createPageHTML(1, 0, "index", "html","")</script>'),
            ('publish1_3_1/202611/t1.html', RuntimeError('502')),
            ('publish1_3_2/index.html', POST_SOLD),
        ])
        result = await ChinapostLifeAdapter(gateway).discover_documents(
            {'name': '中邮人寿'}, [{'id': 1, 'name': '示例终身寿险'}])
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertEqual(len(result['pageFailures']), 1)
        self.assertEqual(result['pageFailures'][0]['productIds'], [1])


GL_LIST = """
<ul class="min_height">
  <li class="list_main_content disclosure_list">
    <a href="/gexianzaishou/20261125/1.html" class="main_content_title">中意示例终身寿险</a>
    <a href="/gexianzaishou/20261125/1.html" class="visible-md visible-lg"><i></i></a>
  </li>
  <li class="list_main_content disclosure_list">
    <a href="/gexianzaishou/20261120/2.html" class="main_content_title">中意示例年金保险</a>
    <a href="/gexianzaishou/20261120/2.html" class="visible-md visible-lg"><i></i></a>
  </li>
</ul>
"""

GL_DETAIL = """
<div>
  <a href="/u/cms/www/202611/a.pdf">中意示例终身寿险 - 条款</a>
  <a href="/u/cms/www/202611/b.pdf">中意示例终身寿险 - 产品说明书</a>
  <a href="/u/cms/www/202611/c.pdf">中意示例终身寿险 - 基本保险金额表</a>
</div>
"""


class GeneraliChinaParseTest(unittest.TestCase):
    def test_each_row_yields_one_record(self):
        rows = gl_parse_list(GL_LIST)
        self.assertEqual([name for name, _ in rows], ['中意示例终身寿险', '中意示例年金保险'])
        self.assertEqual(rows[0][1], 'https://www.generalichina.com/gexianzaishou/20261125/1.html')

    def test_detail_keeps_two_known_kinds(self):
        rows = gl_parse_detail(GL_DETAIL,
                               'https://www.generalichina.com/gexianzaishou/20261125/1.html')
        self.assertEqual([row['kind'] for row in rows], ['clause', 'prospectus'])

    def test_product_name_strips_kind_suffix(self):
        self.assertEqual(gl_product_name('中意示例终身寿险 - 条款'), '中意示例终身寿险')
        self.assertEqual(gl_product_name('中意示例终身寿险—现金价值表'), '中意示例终身寿险')


class GeneraliChinaDiscoverTest(unittest.IsolatedAsyncioTestCase):
    async def test_404_ends_column_without_failure(self):
        gateway = RoutedGateway([
            ('/gexianzaishou/index.html', GL_LIST),
            ('/gexianzaishou/20261125/1.html', GL_DETAIL),
            ('/gexiantingshou/index.html', '<ul></ul>'),
        ])
        result = await GeneraliChinaAdapter(gateway).discover_documents(
            {'name': '中意人寿'}, [{'id': 1, 'name': '示例终身寿险'},
                                   {'id': 2, 'name': '官网没有'}])
        self.assertEqual(len(result['candidates']), 2)
        self.assertEqual(result['notFoundProductIds'], [2])
        self.assertEqual(result['pageFailures'], [])
        self.assertEqual(result['searchedPages'],
                         ['https://www.generalichina.com/gexianzaishou/index.html',
                          'https://www.generalichina.com/gexiantingshou/index.html'])

    async def test_second_page_is_index_2_not_index_1(self):
        class Gateway:
            def __init__(self):
                self.urls = []

            async def fetch_page(self, url, options=None):
                self.urls.append(url)
                if url.endswith('/gexianzaishou/index.html'):
                    return {'url': url, 'html': GL_LIST}
                if url.endswith('/gexianzaishou/index_2.html'):
                    return {'url': url, 'html': GL_LIST}
                if 'gexianzaishou' in url:
                    raise type('NotFound', (Exception,), {'status': 404})('404')
                return {'url': url, 'html': '<ul></ul>'}

        gateway = Gateway()
        await GeneraliChinaAdapter(gateway).discover_documents({'name': '中意人寿'}, [])
        self.assertIn('https://www.generalichina.com/gexianzaishou/index_2.html', gateway.urls)
        self.assertNotIn('https://www.generalichina.com/gexianzaishou/index_1.html', gateway.urls)

    async def test_server_error_is_reported(self):
        gateway = RoutedGateway([
            ('/gexianzaishou/index.html', RuntimeError('500')),
            ('/gexiantingshou/index.html', '<ul></ul>'),
        ])
        result = await GeneraliChinaAdapter(gateway).discover_documents(
            {'name': '中意人寿'}, [{'id': 1, 'name': '示例终身寿险'}])
        self.assertEqual(len(result['pageFailures']), 1)
        self.assertEqual(result['pageFailures'][0]['productIds'], [1])


class NewLifeRoutingTest2(unittest.TestCase):
    def test_routes(self):
        registry = CompanyRegistry(None)
        self.assertEqual(
            registry.adapter_key({'officialSiteUrl': 'https://www.chinapost-life.com/'}),
            'chinapostlife')
        self.assertEqual(
            registry.adapter_key({'officialSiteUrl': 'https://www.generalichina.com/'}),
            'generalichina')


FUNDE_JSON = '\ufeff' + json.dumps([
    {'title': '富德生命示例终身寿险', 'tk': '/upload/clause/a.pdf',
     'cpsms': '/upload/clause/a_cpsms.pdf', 'cpsm': '/upload/clause/a_cpsm.pdf',
     'rate': '/upload/clause/a_rate.pdf', 'xjb': '1Mjcy.rar', 'status': '在售'},
    {'title': '富德生命示例两全保险', 'tk': '/upload/clause/b.pdf', 'tk1': '/upload/clause/b_old.pdf',
     'xjb': 'yNjg4.zip', 'status': '停售'},
], ensure_ascii=False)


class FundeLifeParseTest(unittest.TestCase):
    def test_bom_and_both_prospectus_fields(self):
        rows = parse_funde(FUNDE_JSON)
        self.assertEqual([row['name'] for row in rows], ['富德生命示例终身寿险', '富德生命示例两全保险'])
        kinds = [document['kind'] for document in rows[0]['documents']]
        self.assertEqual(kinds.count('prospectus'), 2)

    def test_bare_archive_names_are_skipped(self):
        rows = parse_funde(FUNDE_JSON)
        urls = [document['url'] for row in rows for document in row['documents']]
        self.assertFalse(any(url.endswith(('.rar', '.zip')) for url in urls))
        self.assertTrue(all(url.endswith('.pdf') for url in urls))

    def test_status_and_historical_clause(self):
        rows = parse_funde(FUNDE_JSON)
        self.assertEqual([row['status'] for row in rows], ['在售', '停售'])
        self.assertEqual(len(rows[1]['documents']), 2)

    def test_invalid_payload_raises(self):
        with self.assertRaises(ValueError):
            parse_funde('{"not": "a list"}')
        with self.assertRaises(ValueError):
            parse_funde('')


class FundeLifeDiscoverTest(unittest.IsolatedAsyncioTestCase):
    async def test_matches_and_reports_not_found(self):
        result = await FundeLifeAdapter(FakeGateway(FUNDE_JSON)).discover_documents(
            {'name': '富德生命'}, [{'id': 1, 'name': '示例终身寿险'},
                                   {'id': 2, 'name': '官网没有'}])
        self.assertEqual(len(result['candidates']), 4)
        self.assertEqual(result['notFoundProductIds'], [2])
        self.assertEqual(result['pageFailures'], [])
        self.assertEqual(result['searchedSalesStatuses'], ['在售', '停售'])
        self.assertEqual(result['candidates'][0]['snapshotKind'], 'api_response')

    async def test_read_failure_marks_everything_unsearched(self):
        result = await FundeLifeAdapter(FakeGateway(RuntimeError('超时'))).discover_documents(
            {'name': '富德生命'}, [{'id': 1, 'name': '示例终身寿险'}])
        self.assertEqual(result['unsearchedProductIds'], [1])
        self.assertEqual(len(result['pageFailures']), 1)


MANULIFE_PAGE = """
<div class="faq-container">
  <div class="faq-container-list">
    <div class="faq-subtitle" cms:tree="zxzscp"><p>主险在售产品</p></div>
    <div class="faq-content">
      <div class="item">
        <div class="item-left">中宏示例终身寿险（万能型）{中宏人寿[2026]终身寿险042号}</div>
        <div class="item-right">
          <div class="preview-item"><a href="/html/zh/static/attach/1/terms.pdf">条款</a></div>
          <div class="download-item"><a href="/html/zh/static/attach/1/pack.zip">其他相关材料</a></div>
        </div>
      </div>
    </div>
  </div>
  <div class="faq-container-list">
    <div class="faq-subtitle" cms:tree="zxzscpty"><p>主险在售产品历史版本（已停用）</p></div>
    <div class="faq-content">
      <div class="item">
        <div class="item-left">中宏示例两全保险{中宏人寿[2024]两全保险011号}</div>
        <div class="item-right">
          <div class="preview-item"><a href="/html/zh/static/attach/2/terms.pdf">条款</a></div>
        </div>
      </div>
    </div>
  </div>
</div>
"""


class ManulifeParseTest(unittest.TestCase):
    def test_registry_suffix_is_stripped(self):
        rows = parse_manulife(MANULIFE_PAGE)
        self.assertEqual([row['name'] for row in rows], ['中宏示例终身寿险（万能型）', '中宏示例两全保险'])

    def test_history_section_counts_as_off_sale(self):
        self.assertEqual([row['status'] for row in parse_manulife(MANULIFE_PAGE)], ['在售', '停售'])

    def test_zip_package_is_skipped(self):
        rows = parse_manulife(MANULIFE_PAGE)
        urls = [row['url'] for row in rows]
        self.assertEqual(len(urls), 2)
        self.assertTrue(all(url.endswith('.pdf') for url in urls))
        self.assertEqual([row['kind'] for row in rows], ['clause', 'clause'])


class ManulifeDiscoverTest(unittest.IsolatedAsyncioTestCase):
    async def test_matching(self):
        result = await ManulifeSinochemAdapter(FakeGateway(MANULIFE_PAGE)).discover_documents(
            {'name': '中宏人寿'}, [{'id': 1, 'name': '示例终身寿险（万能型）'},
                                   {'id': 2, 'name': '官网没有'}])
        self.assertEqual(len(result['candidates']), 1)
        self.assertEqual(result['notFoundProductIds'], [2])
        self.assertIn('在售', result['candidates'][0]['sourceText'])


CITIC_ROW_ON_SALE = (
    '<tr><td>1</td><td>中信保诚示例终身寿险（费率可调）</td><td>P1</td><td>'
    '<dl><dd>'
    '<a href="javascript:void(0)" onclick="downloadFile(\'//gwoss.test/a.pdf?5Lit\',\'中信保诚示例终身寿险（费率可调）-产品条款\')">产品条款</a>'
    '<a href="/build/generic/web/viewer.aspx?file=//gwoss.test/b.pdf?5Lit" target="_blank">产品费率表</a>'
    '<a href="/build/generic/web/viewer.aspx?file=//gwoss.test/c.pdf?5Lit" target="_blank">现金价值全表</a>'
    '</dd></dl></td><td>历史版本</td></tr>'
)
CITIC_ROW_OFF_SALE = (
    '<tr><td>1</td><td>中信保诚示例两全保险</td><td>'
    '<a href="javascript:void(0)" onclick="downloadFile(\'//gwoss.test/d.pdf?5Lit\',\'中信保诚示例两全保险-产品条款\')">产品条款</a>'
    '<a href="javascript:void(0)" onclick="downloadFile(\'\',\'中信保诚示例两全保险-产品说明书\')">产品说明书</a>'
    '</td><td>历史版本</td></tr>'
)


class CiticPrudentialParseTest(unittest.TestCase):
    def test_download_and_viewer_targets(self):
        self.assertEqual(citic_file_target("onclick=\"downloadFile('//a.test/x.pdf?q','n-产品条款')\""),
                         '//a.test/x.pdf?q')
        self.assertEqual(citic_file_target('href="/build/generic/web/viewer.aspx?file=//a.test/y.pdf?q"'),
                         '//a.test/y.pdf?q')
        self.assertEqual(citic_file_target("onclick=\"downloadFile('','n-产品条款')\""), '')

    def test_on_sale_row_has_three_files(self):
        rows = citic_parse_page('<table>' + CITIC_ROW_ON_SALE + '</table>', '在售')
        self.assertEqual([row['kind'] for row in rows],
                         ['clause', 'rate_table', 'cash_value_table'])
        self.assertTrue(all(row['url'].startswith('https://gwoss.test/') for row in rows))

    def test_off_sale_row_has_four_cells_and_empty_link_is_dropped(self):
        rows = citic_parse_page('<table>' + CITIC_ROW_OFF_SALE + '</table>', '停售')
        self.assertEqual([row['kind'] for row in rows], ['clause'])
        self.assertEqual(rows[0]['status'], '停售')

    def test_page_count(self):
        self.assertEqual(citic_total_pages('共有 <b>13</b> 页'), 13)
        self.assertEqual(citic_total_pages('no pager'), 1)


class CiticPrudentialDiscoverTest(unittest.IsolatedAsyncioTestCase):
    async def test_paginates_both_columns(self):
        gateway = RoutedGateway([
            ('/productsonsale/list_page_2.html', '<table></table>'),
            ('/productsonsale/list.html', '<table>' + CITIC_ROW_ON_SALE + '</table>'
                                          '<span>共有<b>2</b>页</span>'),
            ('/discontinuedproduct/list.html', '<table>' + CITIC_ROW_OFF_SALE + '</table>'
                                               '<span>共有<b>1</b>页</span>'),
        ])
        result = await CiticPrudentialAdapter(gateway).discover_documents(
            {'name': '中信保诚'}, [{'id': 1, 'name': '示例终身寿险（费率可调）'},
                                   {'id': 2, 'name': '示例两全保险'},
                                   {'id': 3, 'name': '官网没有'}])
        self.assertEqual(len(result['candidates']), 4)
        self.assertEqual(result['notFoundProductIds'], [3])
        self.assertEqual(result['searchedSalesStatuses'], ['在售', '停售'])
        self.assertEqual(len(result['searchedPages']), 3)

    async def test_column_failure_marks_unsearched(self):
        gateway = RoutedGateway([
            ('/productsonsale/list.html', RuntimeError('连接重置')),
            ('/discontinuedproduct/list.html', '<table>' + CITIC_ROW_OFF_SALE + '</table>'
                                               '<span>共有<b>1</b>页</span>'),
        ])
        result = await CiticPrudentialAdapter(gateway).discover_documents(
            {'name': '中信保诚'}, [{'id': 1, 'name': '示例两全保险'}])
        self.assertEqual(result['unsearchedProductIds'], [1])
        self.assertEqual(result['searchedSalesStatuses'], ['停售'])


XH_ROW = (
    '<tr><td>1</td><td>新华人寿保险股份有限公司示例终身寿险（分红型）</td><td>人寿险</td>'
    '<td>在售</td><td><div class="dropdown-menu">'
    '<a href="/node/670?riskCode=00S5&amp;status=1" class="dropdown-item">条款</a>'
    '<a href="https://static-cdn.test/ncl/pdf/1/rate.pdf" class="dropdown-item">费率表</a>'
    '<a href="https://static-cdn.test/ncl/pdf/1/cash.pdf" class="dropdown-item">现金价值表</a>'
    '<a href="/node/2430?riskCode=00S5&amp;status=1" class="dropdown-item">产品说明书</a>'
    '</div></td><td>P3</td></tr>'
)
XH_DETAIL = (
    '<div><a href="https://static-cdn.test/ncl/pdf/20261029/nav.pdf">近三年通知及材料</a>'
    '<a href="https://static-cdn.test/ncl/pdf/20261124/new.pdf">新华人寿保险股份有限公司示例终身寿险（分红型）</a>'
    '<a href="https://static-cdn.test/ncl/pdf/20260904/old.pdf">新华人寿保险股份有限公司示例终身寿险（分红型）</a>'
    '</div>'
)


class NewChinaLifeParseTest(unittest.TestCase):
    def test_company_prefix_stripped_and_kinds_kept(self):
        rows = parse_xh('<table>' + XH_ROW + '</table>')
        self.assertEqual(rows[0]['name'], '示例终身寿险（分红型）')
        self.assertEqual([row['kind'] for row in rows],
                         ['clause', 'rate_table', 'cash_value_table', 'prospectus'])

    def test_detail_filters_navigation_pdf(self):
        urls = xh_detail(XH_DETAIL, '新华人寿保险股份有限公司示例终身寿险（分红型）')
        self.assertEqual(len(urls), 2)
        self.assertFalse(any(url.endswith('nav.pdf') for url in urls))


class NewChinaLifeDiscoverTest(unittest.IsolatedAsyncioTestCase):
    async def test_follows_detail_page_for_clause(self):
        gateway = RoutedGateway([
            ('/node/372_2', '<table></table>'),
            ('/node/372', '<table>' + XH_ROW + '</table><span>共 2 页，11 条</span>'),
            ('/node/670', XH_DETAIL),
            ('/node/2430', XH_DETAIL),
        ])
        result = await NewChinaLifeAdapter(gateway).discover_documents(
            {'name': '新华保险'}, [{'id': 1, 'name': '示例终身寿险（分红型）'},
                                   {'id': 2, 'name': '官网没有'}])
        self.assertEqual(len(result['candidates']), 6)  # 条款 2 + 费率 1 + 现金价值 1 + 说明书 2
        self.assertEqual(result['notFoundProductIds'], [2])
        self.assertEqual(result['pageFailures'], [])
        self.assertTrue(any('/node/670' in url for url in gateway.calls))

    async def test_detail_page_failure_is_not_reported_as_not_found(self):
        gateway = RoutedGateway([
            ('/node/372', '<table>' + XH_ROW + '</table><span>共 1 页，1 条</span>'),
            ('/node/670', RuntimeError('502')),
            ('/node/2430', XH_DETAIL),
        ])
        result = await NewChinaLifeAdapter(gateway).discover_documents(
            {'name': '新华保险'}, [{'id': 1, 'name': '示例终身寿险（分红型）'}])
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertEqual(len(result['pageFailures']), 1)
        self.assertEqual(result['pageFailures'][0]['productIds'], [1])


class LifeRoutingTest3(unittest.TestCase):
    def test_routes(self):
        registry = CompanyRegistry(None)
        cases = {'https://www.sino-life.com/': 'fundelife',
                 'https://www.manulife-sinochem.com/': 'manulifesinochem',
                 'https://www.citic-prudential.com.cn/': 'citicprudential',
                 'https://www.newchinalife.com/': 'newchinalife'}
        for site, expected in cases.items():
            with self.subTest(site=site):
                self.assertEqual(registry.adapter_key({'officialSiteUrl': site}), expected)


ABC_ROW = (
    '<tr><td>农银人寿示例终身寿险（分红型）</td><td>'
    '<div class="select-box"><a>请选择<i></i></a><ul class="select-view">'
    '<li><a href="/images/xxpl/jbxx/bxcpxxpl/zsbxcpml/2026/11/23/A1.pdf" target="_blank">产品条款-20261016</a></li>'
    '<li><a href="/images/xxpl/jbxx/bxcpxxpl/zsbxcpml/2026/11/23/A2.pdf" target="_blank">费率表</a></li>'
    '<li><a href="/images/xxpl/jbxx/bxcpxxpl/zsbxcpml/2026/11/23/A3.pdf" target="_blank">现金价值表</a></li>'
    '<li><a href="/images/xxpl/jbxx/bxcpxxpl/zsbxcpml/2026/11/23/A4.pdf" target="_blank">产品说明书-20261016</a></li>'
    '</ul></div></td><td>2026-10-16</td></tr>'
)
ABC_TABLE_FIRST = (
    '<table class="cp-table"><thead><tr><th>产品名称</th><th>资料</th><th>更新时间</th></tr></thead>'
    '<tbody>' + ABC_ROW + '</tbody></table>'
    '<div class="page"><a class="pagehover">首页</a><a>上一页</a>'
    '<a href="/xxpl/jbxx/bxcpxxpl/zsbxcpml/index_2.shtml">下一页</a>'
    '<a href="/xxpl/jbxx/bxcpxxpl/zsbxcpml/index_2.shtml">尾页</a></div>'
)
ABC_TABLE_SECOND = (
    '<table class="cp-table"><tbody><tr><td>农银人寿示例年金保险</td><td>'
    '<div class="select-box"><ul class="select-view">'
    '<li><a href="/images/xxpl/jbxx/bxcpxxpl/zsbxcpml/2026/09/01/B1.pdf">产品条款-20260901</a></li>'
    '</ul></div></td><td>2026-09-01</td></tr>'
    # 行长但没挂 PDF 的（例如只有一句「暂无资料」）不应该产生候选
    '<tr><td>农银人寿某停办产品</td><td>暂无资料</td><td>2019-01-01</td></tr>'
    '</tbody></table>'
    '<div class="page"><a href="/xxpl/jbxx/bxcpxxpl/zsbxcpml/index_2.shtml">上一页</a>'
    '<a href="/xxpl/jbxx/bxcpxxpl/zsbxcpml/index_2.shtml">尾页</a></div>'
)
ABC_SOLD = (
    '<table class="cp-table"><tbody><tr><td>农银人寿已停售示例保险</td><td>'
    '<div class="select-box"><ul class="select-view">'
    '<li><a href="/images/xxpl/jbxx/bxcpxxpl/tsbxcpml/2019/05/01/C1.pdf">产品条款-20190501</a></li>'
    '</ul></div></td><td>2019-05-01</td></tr></tbody></table>'
)


class AbcLifeParseTest(unittest.TestCase):
    def test_rows_keep_name_and_strip_date_suffix_from_label(self):
        rows = parse_abc(ABC_TABLE_FIRST)
        self.assertEqual(len(rows), 1)
        name, documents = rows[0]
        self.assertEqual(name, '农银人寿示例终身寿险（分红型）')
        self.assertEqual([document['kind'] for document in documents],
                         ['clause', 'rate_table', 'cash_value_table', 'prospectus'])
        self.assertEqual(documents[0]['label'], '产品条款')
        self.assertEqual(documents[3]['label'], '产品说明书')

    def test_rows_without_pdf_are_dropped(self):
        rows = parse_abc(ABC_TABLE_SECOND)
        self.assertEqual([name for name, _ in rows], ['农银人寿示例年金保险'])

    def test_page_url_skips_index_1(self):
        self.assertTrue(abc_page_url('/xxpl/jbxx/bxcpxxpl/zsbxcpml/', 1).endswith('index.shtml'))
        self.assertTrue(abc_page_url('/xxpl/jbxx/bxcpxxpl/zsbxcpml/', 2).endswith('index_2.shtml'))


class AbcLifeDiscoverTest(unittest.IsolatedAsyncioTestCase):
    async def test_walks_both_catalogues_and_matches_products(self):
        gateway = RoutedGateway([
            ('/zsbxcpml/index_2.shtml', ABC_TABLE_SECOND),
            ('/zsbxcpml/index.shtml', ABC_TABLE_FIRST),
            ('/tsbxcpml/index.shtml', ABC_SOLD),
        ])
        result = await AbcLifeAdapter(gateway).discover_documents(
            {'name': '农银人寿'},
            [{'id': 1, 'name': '示例终身寿险（分红型）'},
             {'id': 2, 'name': '示例年金保险'},
             {'id': 3, 'name': '官网没有的产品'}])
        self.assertEqual(len(result['candidates']), 5)
        self.assertEqual(result['searchedSalesStatuses'], ['在售', '停售'])
        self.assertEqual(len(result['searchedPages']), 3)
        self.assertEqual(result['notFoundProductIds'], [3])
        self.assertEqual(result['unsearchedProductIds'], [])
        self.assertEqual(result['pageFailures'], [])
        first = result['candidates'][0]
        self.assertEqual((first['productIds'], first['type']), ([1], 'clause'))
        self.assertTrue(first['downloadUrl'].startswith('https://www.abchinalife.com/images/'))
        self.assertEqual(first['snapshotKind'], 'html_excerpt')

    async def test_catalogue_failure_marks_products_unsearched(self):
        gateway = RoutedGateway([
            ('/zsbxcpml/index_2.shtml', ABC_TABLE_SECOND),
            ('/zsbxcpml/index.shtml', ABC_TABLE_FIRST),
            ('/tsbxcpml/', RuntimeError('handshake timeout')),
        ])
        result = await AbcLifeAdapter(gateway).discover_documents(
            {'name': '农银人寿'}, [{'id': 1, 'name': '示例终身寿险（分红型）'}])
        self.assertEqual(result['searchedSalesStatuses'], ['在售'])
        self.assertEqual(result['unsearchedProductIds'], [1])
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertEqual(len(result['pageFailures']), 1)

    async def test_sinosig_life_reports_reason_instead_of_silent_empty(self):
        result = await SinosigLifeAdapter(None).discover_documents(
            {'officialSiteUrl': 'https://life.sinosig.com/'}, [{'id': 7, 'name': '示例'}])
        self.assertEqual(result['unsearchedProductIds'], [7])
        self.assertIn('Vue', result['pageFailures'][0]['message'])


class LifeRoutingTest4(unittest.TestCase):
    def test_routes(self):
        registry = CompanyRegistry(None)
        cases = {'https://www.abchinalife.com/': 'abchinalife',
                 'https://life.sinosig.com/': 'sinosiglife',
                 'https://property.sinosig.com/': 'sinosig_property'}
        for site, expected in cases.items():
            with self.subTest(site=site):
                self.assertEqual(registry.adapter_key({'officialSiteUrl': site}), expected)



BOCOM_LIST = """
<div class="xwzx-right"><ul>
  <a href="/110425/detail113971.html" target="_blank"><li><span>惠享无忧医疗保险</span></li></a>
  <a href="/110425/detail113949.html" target="_blank"><li><span>安行无忧两全保险</span></li></a>
</ul></div>
<div class="xwzx-fenye clear pagination"><a class="xwzx-fenye-jilu">
  <b>总共<i>76</i>条</b><b>共<span>2</span>页</b></a></div>
"""
BOCOM_LIST_PAGE2 = """
<div class="xwzx-right"><ul>
  <a href="/110425/detail111470.html" target="_blank"><li><span>团体定期寿险</span></li></a>
</ul></div>
<div class="xwzx-fenye clear pagination"><a class="xwzx-fenye-jilu">
  <b>总共<i>76</i>条</b><b>共<span>2</span>页</b></a></div>
"""
BOCOM_DETAIL = """
<table class="Table"><tbody>
  <tr><th colspan="2"><p>产品材料</p></th><th><p>开始使用时间</p></th></tr>
  <tr><td>产品条款</td><td><a href="/static/attach/202610300943090115.pdf">点击查看</a></td><td>2026年10月30日</td></tr>
  <tr><td>产品说明</td><td><a href="/static/attach/202610300943230919.pdf">点击查看</a></td><td>2026年10月30日</td></tr>
  <tr><td>产品费率表</td><td><a href="/static/attach/202610300943390239.pdf">点击查看</a></td><td>2026年10月30日</td></tr>
  <tr><td>产品现金价值表</td><td><a href="/static/attach/202610300943450001.pdf">点击查看</a></td><td>2026年10月30日</td></tr>
  <tr><td>产品分类</td><td>P1</td><td>-</td></tr>
</tbody></table>
"""
BOCOM_SOLD_LIST = """
<div class="xwzx-right"><ul>
  <a href="/110431/detail113700.html" target="_blank"><li><span>已停售示例年金保险</span></li></a>
</ul></div>
"""


class BocommLifeParseTest(unittest.TestCase):
    def test_detail_type_comes_from_first_cell_not_anchor_text(self):
        documents = bocom_parse_detail(BOCOM_DETAIL)
        self.assertEqual([document['kind'] for document in documents],
                         ['clause', 'prospectus', 'rate_table', 'cash_value_table'])
        self.assertEqual(documents[0]['url'], '/static/attach/202610300943090115.pdf')

    def test_list_items_and_page_count(self):
        self.assertEqual(len(bocom_parse_list(BOCOM_LIST)), 2)
        self.assertEqual(bocom_page_count(BOCOM_LIST), 2)
        self.assertTrue(bocom_page_url('/110425/', 1).endswith('index.html'))
        self.assertTrue(bocom_page_url('/110425/', 2).endswith('index1.html'))


class BocommLifeDiscoverTest(unittest.IsolatedAsyncioTestCase):
    async def test_walks_pages_and_detail_pages(self):
        gateway = RoutedGateway([
            ('/110425/index1.html', BOCOM_LIST_PAGE2),
            ('/110425/index.html', BOCOM_LIST),
            ('/110431/index.html', BOCOM_SOLD_LIST),
            ('/110425/detail113971.html', BOCOM_DETAIL),
            ('/110425/detail111470.html', BOCOM_DETAIL),
        ])
        result = await BocommLifeAdapter(gateway).discover_documents(
            {'name': '交银人寿'},
            [{'id': 1, 'name': '惠享无忧医疗保险'}, {'id': 2, 'name': '团体定期寿险'},
             {'id': 3, 'name': '官网没有的产品'}])
        self.assertEqual(len(result['candidates']), 8)
        self.assertEqual(result['searchedSalesStatuses'], ['在售', '停售'])
        self.assertEqual(len(result['searchedPages']), 3)
        self.assertEqual(result['notFoundProductIds'], [3])
        self.assertEqual(result['pageFailures'], [])
        self.assertTrue(all(c['downloadUrl'].startswith('https://www.bocommlife.com/static/')
                            for c in result['candidates']))

    async def test_detail_failure_is_reported_as_page_failure(self):
        gateway = RoutedGateway([
            ('/110425/index1.html', BOCOM_LIST_PAGE2),
            ('/110425/index.html', BOCOM_LIST),
            ('/110431/index.html', BOCOM_SOLD_LIST),
            ('/110425/detail113971.html', RuntimeError('HTTP 500')),
        ])
        result = await BocommLifeAdapter(gateway).discover_documents(
            {'name': '交银人寿'}, [{'id': 1, 'name': '惠享无忧医疗保险'}])
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertEqual(len(result['pageFailures']), 1)
        self.assertEqual(result['pageFailures'][0]['productIds'], [1])


class LifeRoutingTest5(unittest.TestCase):
    def test_routes(self):
        registry = CompanyRegistry(None)
        self.assertEqual(registry.adapter_key({'officialSiteUrl': 'https://www.bocommlife.com/'}),
                         'bocommlife')


ZHUfeng_ROW = (
    '<tr><td class="td_1" rowspan="2">工程险</td>'
    '<td><a href="https://www.zhufengic.com/insur/engineering_insur/附加绿化植物保险标的扩展保险条款.pdf">'
    '珠峰财产保险股份有限公司附加绿化植物保险标的扩展保险条款</a></td>'
    '<td><a href="https://www.zhufengic.com/insur/engineering_insur/附加绿化植物保险标的扩展保险条款.pdf">附加险</a></td>'
    '<td>P1</td><td><span>在售</span></td></tr>'
)
ZHUfeng_SOLD_ROW = (
    '<tr><td>责任险</td>'
    '<td><a href="https://www.zhufengic.com/insur/liability/停售示例责任保险条款.pdf">停售示例责任保险条款</a></td>'
    '<td><a href="https://www.zhufengic.com/insur/liability/停售示例责任保险条款.pdf">主险</a></td>'
    '<td>P2</td><td><span>停售</span></td></tr>'
)
ZHUfeng_PAGE = ('<div><h2 class="h2_1">工程保险</h2><table><tbody>'
                + ZHUfeng_ROW + ZHUfeng_SOLD_ROW + '</tbody></table></div>')


class ZhufengParseTest(unittest.TestCase):
    def test_only_first_pdf_anchor_per_row_and_status_from_last_cell(self):
        rows = zhufeng_parse(ZHUfeng_PAGE)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['name'], '珠峰财产保险股份有限公司附加绿化植物保险标的扩展保险条款')
        self.assertEqual(rows[0]['status'], '在售')
        self.assertEqual(rows[1]['status'], '停售')


class ZhufengDiscoverTest(unittest.IsolatedAsyncioTestCase):
    async def test_single_page_matches_products(self):
        gateway = RoutedGateway([('/xxpl/xxpl/cpjbxx/index.html', ZHUfeng_PAGE)])
        result = await ZhufengPropertyAdapter(gateway).discover_documents(
            {'name': '珠峰财险'},
            [{'id': 1, 'name': '附加绿化植物保险标的扩展保险条款'},
             {'id': 2, 'name': '官网没有的产品'}])
        self.assertEqual(len(result['candidates']), 1)
        self.assertEqual(result['candidates'][0]['type'], 'clause')
        self.assertEqual(result['candidates'][0]['productIds'], [1])
        self.assertEqual(result['notFoundProductIds'], [2])
        self.assertEqual(result['searchedProductIds'], [1, 2])
        self.assertEqual(result['pageFailures'], [])

    async def test_page_failure_marks_all_products_unsearched(self):
        gateway = RoutedGateway([('/xxpl/xxpl/cpjbxx/index.html', RuntimeError('502'))])
        result = await ZhufengPropertyAdapter(gateway).discover_documents(
            {'name': '珠峰财险'}, [{'id': 1, 'name': '示例条款'}])
        self.assertEqual(result['unsearchedProductIds'], [1])
        self.assertEqual(len(result['pageFailures']), 1)


class PropertyRoutingTest1(unittest.TestCase):
    def test_routes(self):
        registry = CompanyRegistry(None)
        self.assertEqual(registry.adapter_key({'officialSiteUrl': 'https://www.zhufengic.com/'}),
                         'zhufengic')


MSINS_MAIN = """
<table><tbody>
<tr><td width="440"><a href="/bocupload/2025/12/08/A1.pdf" target="_blank"
  textvalue="三井住友财产综合保险条款"> 三井住友财产综合保险条款</a></td>
  <td>企业财产保险</td><td>C00004432312026040902343</td><td>P1</td><td>中风险</td></tr>
<tr><td width="440"><a href="/bocupload/at/file/20240110/A2.pdf" target="_blank">
  三井住友附加人身伤亡责任免赔额保险（A款）</a></td>
  <td>责任保险</td><td>C00004432312026040901213</td><td>P1</td><td>中风险</td></tr>
<tr><td width="440"><a href="/uploadfile/水险条款2/三井住友附加隐蔽损失保险条款（F款）.pdf"
  target="_blank"> </a></td>
  <td>货物运输保险</td><td>C00004432312026040909999</td><td>P2</td><td>低风险</td></tr>
<tr><td width="440"><a href="/bocupload/at/file/20230726/1690361837507746USgD.pdf"
  target="_blank"> </a></td>
  <td>其他保险</td><td>C00004432312026040908888</td><td>P1</td><td>低风险</td></tr>
<tr><td width="440"><a href="/bocupload/2025/12/08/A1.pdf" target="_blank"
  textvalue="三井住友财产综合保险条款"> 三井住友财产综合保险条款</a></td>
  <td>企业财产保险</td><td>C00004432312026040902343</td><td>P1</td><td>中风险</td></tr>
</tbody></table>
"""
MSINS_OTHER = """
<table><tbody><tr><td><a href="/bocupload/2023/07/26/B1.pdf" target="_blank"
  textvalue="三井住友建筑工程一切险条款">三井住友建筑工程一切险条款</a></td>
  <td>工程保险</td><td>C00004432312026040907777</td><td>P1</td><td>中风险</td></tr>
</tbody></table>
"""
MSINS_404 = ('<html><head><title>404</title></head><body>'
             '<a href="https://www.ms-ins.com.cn/index.php/welcome">404</a></body></html>')


class MsInsParseTest(unittest.TestCase):
    def test_textvalue_wins_and_hash_filenames_without_name_are_dropped(self):
        items = msins_parse(MSINS_MAIN)
        self.assertEqual([item['name'] for item in items],
                         ['三井住友财产综合保险条款',
                          '三井住友附加人身伤亡责任免赔额保险（A款）',
                          '三井住友附加隐蔽损失保险条款（F款）'])
        self.assertEqual(len(items), 3)  # 重复挂的 A1 与无名哈希文件都不进来

    def test_error_page_detection(self):
        self.assertTrue(msins_is_error(MSINS_404))
        self.assertFalse(msins_is_error(MSINS_MAIN))

    def test_catalogue_url(self):
        self.assertTrue(msins_catalogue_url(57).endswith('/ajax/baseinfo02_ajax_list/57'))


class MsInsDiscoverTest(unittest.IsolatedAsyncioTestCase):
    def gateway(self, extra=()):
        return RoutedGateway([('/baseinfo02_ajax_list/57', MSINS_MAIN),
                              *extra,
                              ('/baseinfo02_ajax_list/', MSINS_OTHER)])

    async def test_main_catalogue_drives_full_coverage(self):
        gateway = self.gateway([('/baseinfo02_ajax_list/48', RuntimeError('boom'))])
        result = await MsInsChinaAdapter(gateway).discover_documents(
            {'name': '三井住友海上（中国）'},
            [{'id': 1, 'name': '财产综合保险'}, {'id': 2, 'name': '建筑工程一切险'},
             {'id': 3, 'name': '官网没有的产品'}])
        titles = [c['title'] for c in result['candidates']]
        self.assertIn('三井住友财产综合保险条款', titles)
        self.assertIn('三井住友建筑工程一切险条款', titles)
        self.assertEqual(result['notFoundProductIds'], [3])
        self.assertEqual(result['unsearchedProductIds'], [])
        self.assertEqual(len(result['pageFailures']), 1)
        self.assertIn('责任保险', result['pageFailures'][0]['message'])
        self.assertTrue(all(c['downloadUrl'].startswith('https://www.ms-ins.com.cn/')
                            for c in result['candidates']))
        self.assertEqual(result['searchedSalesStatuses'], ['在售', '停售'])

    async def test_catalogue_failure_is_retried_once(self):
        class Flaky:
            def __init__(self):
                self.calls = []

            async def fetch_page(self, url, options=None):
                self.calls.append(url)
                if url.endswith('/57') and self.calls.count(url) == 1:
                    return {'url': url, 'html': MSINS_404}
                if url.endswith('/57'):
                    return {'url': url, 'html': MSINS_MAIN}
                return {'url': url, 'html': MSINS_OTHER}

        gateway = Flaky()
        result = await MsInsChinaAdapter(gateway).discover_documents(
            {'name': '三井住友海上（中国）'}, [{'id': 1, 'name': '财产综合保险'}])
        self.assertEqual(gateway.calls.count('https://www.ms-ins.com.cn/ajax/baseinfo02_ajax_list/57'), 2)
        self.assertEqual(result['pageFailures'], [])
        self.assertEqual(result['unsearchedProductIds'], [])

    async def test_main_catalogue_down_leaves_products_unsearched(self):
        gateway = RoutedGateway([
            ('/baseinfo02_ajax_list/57', RuntimeError('HTTP 502')),
            ('/baseinfo02_ajax_list/', MSINS_OTHER),
        ])
        result = await MsInsChinaAdapter(gateway).discover_documents(
            {'name': '三井住友海上（中国）'},
            [{'id': 1, 'name': '建筑工程一切险'}, {'id': 2, 'name': '财产综合保险'}])
        self.assertEqual(result['unsearchedProductIds'], [1, 2])
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertTrue(any('产品清单' in f['message'] for f in result['pageFailures']))


class PropertyRoutingTest2(unittest.TestCase):
    def test_routes(self):
        registry = CompanyRegistry(None)
        self.assertEqual(registry.adapter_key({'officialSiteUrl': 'https://www.ms-ins.com.cn/'}),
                         'msins')


TK_ZSCP = [
    {'attachmentName': '泰康在线财产保险股份有限公司个人重大疾病保险R款（互联网专属）.pdf',
     'qingCloudUrl': 'https://m.tk.cn/promotion/a1.pdf', 'disclosureDate': '2026-11-23'},
    {'attachmentName': '泰康在线财产保险股份有限公司个人重大疾病保险R款（互联网专属）费率表.pdf',
     'qingCloudUrl': 'https://m.tk.cn/promotion/a2.pdf', 'disclosureDate': '2026-11-23'},
]
TK_TSCP = [
    {'attachmentName': '泰康在线财产保险股份有限公司附加旅行个人责任保险B款.pdf',
     'qingCloudUrl': 'https://m.tk.cn/promotion/a3.pdf', 'disclosureDate': '2026-06-05'},
]
TK_CPSMS = [
    {'relateId': 'r1', 'productName': '守护保·百万重疾险', 'attachments': [
        {'attachmentType': '产品说明书', 'list': [
            {'attachmentName': '守护保·百万重疾险说明书.pdf',
             'attachmentSharePath': 'https://m.tk.cn/promotion/b1.pdf'}]},
        {'attachmentType': '产品条款', 'list': [
            {'attachmentName': '泰康在线财产保险股份有限公司个人重大疾病保险R款（互联网专属）.pdf',
             'attachmentSharePath': 'https://m.tk.cn/promotion/b2.pdf'}]},
    ]},
]


class TkGateway:
    """按 columnCode + pageNum 路由的假接口网关。"""

    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    async def fetch_page(self, url, options=None):
        body = json.loads(options['body'].decode('utf-8'))
        key = (body['columnCode'], body['pageNum'])
        self.calls.append(key)
        value = self.pages.get(key)
        if isinstance(value, Exception):
            raise value
        if value is None:
            value = []
        total = sum(len(rows) for (code, _), rows in self.pages.items()
                    if code == body['columnCode'] and isinstance(rows, list))
        return {'url': url, 'html': json.dumps(
            {'code': '0000', 'error': '', 'data': {'total': total, 'list': value,
                                                   'pageNum': body['pageNum'],
                                                   'pageSize': body['pageSize']}},
            ensure_ascii=False)}


class TkCnParseTest(unittest.TestCase):
    def test_parse_page_rejects_non_zero_code(self):
        with self.assertRaises(ValueError):
            tk_parse(json.dumps({'code': '9999', 'error': 'CMS请求异常'}))

    def test_parse_page_returns_total_and_rows(self):
        total, rows = tk_parse(json.dumps(
            {'code': '0000', 'data': {'total': 1557, 'list': TK_ZSCP}}, ensure_ascii=False))
        self.assertEqual((total, len(rows)), (1557, 2))

    def test_clause_kind_only_trusts_trailing_suffix(self):
        self.assertEqual(tk_clause_kind('泰康在线财产保险股份有限公司招股说明书责任保险'), 'clause')
        self.assertEqual(tk_clause_kind('泰康在线财产保险股份有限公司个人重大疾病保险R款费率表'),
                         'rate_table')

    def test_description_rows_map_group_type_to_kind(self):
        rows = tk_description_rows(TK_CPSMS)
        self.assertEqual([(row['kind'], row['name']) for row in rows],
                         [('prospectus', '守护保·百万重疾险说明书'),
                          ('clause', '泰康在线财产保险股份有限公司个人重大疾病保险R款（互联网专属）')])
        self.assertEqual(rows[0]['alt'], '守护保·百万重疾险')


class TkCnDiscoverTest(unittest.IsolatedAsyncioTestCase):
    async def test_merges_three_columns_and_dedupes_shared_clause(self):
        gateway = TkGateway({('tk03_zscp', 1): TK_ZSCP,
                             ('tk03_tscp', 1): TK_TSCP,
                             ('tk03_cpsms', 1): TK_CPSMS})
        result = await TkCnAdapter(gateway).discover_documents(
            {'name': '泰康在线'},
            [{'id': 1, 'name': '个人重大疾病保险R款'},
             {'id': 2, 'name': '附加旅行个人责任保险B款'},
             {'id': 3, 'name': '招股说明书责任保险'},
             {'id': 4, 'name': '守护保·百万重疾险'}])
        titles = [(c['type'], c['title']) for c in result['candidates']]
        self.assertEqual(len(result['candidates']), 4)
        self.assertIn(('clause', '泰康在线财产保险股份有限公司个人重大疾病保险R款（互联网专属）'), titles)
        self.assertIn(('rate_table', '泰康在线财产保险股份有限公司个人重大疾病保险R款（互联网专属）费率表'), titles)
        self.assertIn(('prospectus', '守护保·百万重疾险说明书'), titles)
        self.assertEqual(result['searchedSalesStatuses'], ['在售', '停售'])
        self.assertEqual(result['notFoundProductIds'], [3])
        self.assertEqual(result['unsearchedProductIds'], [])
        self.assertTrue(any('停售' in c['sourceText'] for c in result['candidates']))

    async def test_clause_column_failure_leaves_products_unsearched(self):
        gateway = TkGateway({('tk03_zscp', 1): RuntimeError('HTTP 502'),
                             ('tk03_tscp', 1): TK_TSCP,
                             ('tk03_cpsms', 1): TK_CPSMS})
        result = await TkCnAdapter(gateway).discover_documents(
            {'name': '泰康在线'}, [{'id': 1, 'name': '个人重大疾病保险R款'}])
        self.assertEqual(result['unsearchedProductIds'], [1])
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertEqual(result['searchedSalesStatuses'], ['停售'])
        self.assertEqual(len(result['pageFailures']), 1)

    async def test_description_failure_keeps_clause_coverage(self):
        gateway = TkGateway({('tk03_zscp', 1): TK_ZSCP,
                             ('tk03_tscp', 1): TK_TSCP,
                             ('tk03_cpsms', 1): RuntimeError('HTTP 500')})
        result = await TkCnAdapter(gateway).discover_documents(
            {'name': '泰康在线'}, [{'id': 1, 'name': '个人重大疾病保险R款'}])
        self.assertEqual(result['unsearchedProductIds'], [])
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertEqual(len(result['pageFailures']), 1)


class PropertyRoutingTest3(unittest.TestCase):
    def test_routes(self):
        registry = CompanyRegistry(None)
        self.assertEqual(registry.adapter_key({'officialSiteUrl': 'https://www.tk.cn/'}), 'tkcn')


GUOREN_ROWS = [
    {'productName': '国任财产保险股份有限公司环境污染责任保险', 'status': '在售',
     'clause': '/col97/1', 'rateTable': '',
     'formatinfo': '{"TYPE":"在售","FILE_PDF":"/upload/file/2026-11/col97/a.pdf",'
                   '"FILE_PDF_ONE":"","FILE_PDF_TEO":"/upload/file/2026-11/col97/t.pdf"}'},
    {'productName': '国任财产保险股份有限公司房屋抵押登记履约保证保险', 'status': '停售',
     'clause': '/col97/2', 'rateTable': '/col97/2',
     'formatinfo': '{"TYPE":"停售","FILE_PDF":"https://cdn.example.com/b.pdf",'
                   '"FILE_PDF_ONE":"/upload/file/2026-11/col97/c.pdf","FILE_PDF_TEO":""}'},
]


class GuorenGateway:
    """按 pageNumber 路由的假接口网关：每页返回固定 500 条，最后一页不足。"""

    def __init__(self, rows, total, fail_pages=()):
        self.rows = rows
        self.total = total
        self.fail_pages = set(fail_pages)
        self.calls = []

    async def fetch_page(self, url, options=None):
        page = int(url.split('pageNumber=')[1].split('&')[0])
        self.calls.append(page)
        if page in self.fail_pages:
            raise RuntimeError(f'HTTP 500 page {page}')
        start = page * 500
        chunk = self.rows[start:start + 500] if self.rows else []
        return {'url': url, 'html': json.dumps(
            {'success': True, 'code': 200, 'message': '操作成功！',
             'info': {'totalCount': self.total, 'items': chunk}}, ensure_ascii=False)}


class GuorenParseTest(unittest.TestCase):
    def test_format_info_tolerates_broken_json(self):
        self.assertEqual(guoren_format_info({'formatinfo': 'not-json'}), {})
        self.assertEqual(guoren_format_info({'formatinfo': None}), {})
        self.assertEqual(guoren_format_info({'formatinfo': {'FILE_PDF': 'x'}}), {'FILE_PDF': 'x'})

    def test_row_documents_skip_sold_notice_and_keep_both_kinds(self):
        self.assertEqual([document['kind'] for document in guoren_documents(GUOREN_ROWS[0])],
                         ['clause'])
        documents = guoren_documents(GUOREN_ROWS[1])
        self.assertEqual([(document['kind'], document['url']) for document in documents],
                         [('clause', 'https://cdn.example.com/b.pdf'),
                          ('rate_table', 'https://www.guorenpcic.com/upload/file/2026-11/col97/c.pdf')])

    def test_parse_page_raises_on_failed_payload(self):
        with self.assertRaises(ValueError):
            guoren_parse(json.dumps({'success': False, 'message': '操作失败'}))


class GuorenDiscoverTest(unittest.IsolatedAsyncioTestCase):
    async def test_walks_pages_and_matches_products(self):
        gateway = GuorenGateway(GUOREN_ROWS, total=1200)
        result = await GuorenPropertyAdapter(gateway).discover_documents(
            {'name': '国任财险'},
            [{'id': 1, 'name': '环境污染责任保险'},
             {'id': 2, 'name': '房屋抵押登记履约保证保险'},
             {'id': 3, 'name': '官网没有的产品'}])
        self.assertEqual(gateway.calls, [0, 1, 2])
        self.assertEqual(len(result['candidates']), 3)
        self.assertEqual(result['notFoundProductIds'], [3])
        self.assertEqual(result['unsearchedProductIds'], [])
        self.assertEqual(result['searchedSalesStatuses'], ['在售', '停售'])
        self.assertEqual(result['pageFailures'], [])
        self.assertTrue(any('停售' in c['sourceText'] for c in result['candidates']))

    async def test_later_page_failure_leaves_products_unsearched(self):
        gateway = GuorenGateway(GUOREN_ROWS, total=1200, fail_pages={1})
        result = await GuorenPropertyAdapter(gateway).discover_documents(
            {'name': '国任财险'}, [{'id': 1, 'name': '环境污染责任保险'}])
        self.assertEqual(result['unsearchedProductIds'], [1])
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertEqual(len(result['pageFailures']), 1)


class PropertyRoutingTest4(unittest.TestCase):
    def test_routes(self):
        registry = CompanyRegistry(None)
        self.assertEqual(registry.adapter_key({'officialSiteUrl': 'https://www.guorenpcic.com/'}),
                         'guorenpcic')


BPIC_HOME = """
<dl class="car_terms"><dt>保险条款</dt><dd>
<ul lang="法定强制保险条款">
  <li><a href="/u/cms/bohai/202009/A1.pdf">• 机动车交通事故强制责任保险</a></li>
</ul>
<a href="https://www.bpic.com.cn:443/compulsoryInsurance/index.jhtml" class="more">更多&gt;</a>
</dd><dd>
<ul lang="机动车商业保险">
  <li><a href="/u/cms/bohai/202412/A2.pdf">• 渤海财产保险股份有限公司特种车商业保险...</a></li>
</ul>
<a href="https://www.bpic.com.cn:443/vehicleBusinessInsurance/index.jhtml" class="more">更多&gt;</a>
</dd></dl>
"""
BPIC_CHILD = """
<ul><li><a href="/u/cms/bohai/202412/A3.pdf">• 渤海财险医疗责任保险条款</a></li></ul>
<a href="/compulsoryInsurance/index.jhtml">更多&gt;</a>
"""


class BpicParseTest(unittest.TestCase):
    def test_clean_name_strips_bullet_and_trailing_ellipsis(self):
        self.assertEqual(bpic_clean('• 渤海财产保险股份有限公司特种车商业保险...'),
                         '渤海财产保险股份有限公司特种车商业保险')
        self.assertEqual(bpic_clean('· 机动车交通事故强制责任保险'), '机动车交通事故强制责任保险')

    def test_parse_page_returns_documents_and_children(self):
        documents, children = bpic_parse(BPIC_HOME, 'https://www.bpic.com.cn/vehicleInsurance/index.jhtml')
        self.assertEqual(len(documents), 2)
        self.assertIn('https://www.bpic.com.cn/u/cms/bohai/202009/A1.pdf', documents)
        self.assertEqual(children, ['https://www.bpic.com.cn/compulsoryInsurance/index.jhtml',
                                    'https://www.bpic.com.cn/vehicleBusinessInsurance/index.jhtml'])

    def test_doc_kind_only_trusts_trailing_suffix(self):
        self.assertEqual(bpic_kind('渤海财险医疗责任保险费率表'), 'rate_table')
        self.assertEqual(bpic_kind('渤海财险医疗责任保险'), 'clause')


class BpicDiscoverTest(unittest.IsolatedAsyncioTestCase):
    async def test_walks_children_and_matches_products(self):
        gateway = RoutedGateway([
            ('/vehicleInsurance/index.jhtml', BPIC_HOME),
            ('/compulsoryInsurance/index.jhtml', BPIC_CHILD),
            ('/vehicleBusinessInsurance/index.jhtml', '<p>暂无条款</p>'),
        ])
        result = await BpicPropertyAdapter(gateway).discover_documents(
            {'name': '渤海财险'},
            [{'id': 1, 'name': '机动车交通事故强制责任保险'},
             {'id': 2, 'name': '特种车商业保险'},
             {'id': 3, 'name': '医疗责任保险'},
             {'id': 4, 'name': '官网没有的产品'}])
        titles = [c['title'] for c in result['candidates']]
        self.assertEqual(titles, ['机动车交通事故强制责任保险',
                                  '渤海财产保险股份有限公司特种车商业保险',
                                  '渤海财险医疗责任保险条款'])
        # 另外 7 个主栏目在这个替身网关里都是 404，属于「有栏目没读到」：
        # 没命中的产品只能记 unsearched，不能断言「官网没有」。
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertEqual(result['unsearchedProductIds'], [4])
        self.assertEqual(result['searchedProductIds'], [1, 2, 3])
        self.assertTrue(result['pageFailures'])
        self.assertEqual(result['searchedSalesStatuses'], ['在售', '停售'])
        self.assertTrue(any('compulsoryInsurance' in page for page in result['searchedPages']))


class BpicPageCapTest(unittest.IsolatedAsyncioTestCase):
    async def test_unvisited_children_are_reported(self):
        # 单轮页数上限压到 1：第一个栏目读完就被截住，队列里还剩子栏目。
        # 这时没命中的产品要记 unsearched，并且报告里必须能看到「还有栏目没读」。
        gateway = RoutedGateway([
            ('/vehicleInsurance/index.jhtml', BPIC_HOME),
            ('/compulsoryInsurance/index.jhtml', BPIC_CHILD),
        ])
        with mock.patch.object(bpic_adapter, 'MAX_PAGES', 1):
            result = await BpicPropertyAdapter(gateway).discover_documents(
                {'name': '渤海财险'},
                [{'id': 1, 'name': '机动车交通事故强制责任保险'},
                 {'id': 9, 'name': '官网没有的产品'}])
        self.assertTrue(any('未读' in failure['message'] for failure in result['pageFailures']))
        self.assertEqual(result['unsearchedProductIds'], [9])
        self.assertEqual(result['notFoundProductIds'], [])


class PropertyRoutingTest5(unittest.TestCase):
    def test_routes(self):
        registry = CompanyRegistry(None)
        self.assertEqual(registry.adapter_key({'officialSiteUrl': 'https://www.bpic.com.cn/'}), 'bpic')


def axa_attachment(name, file_type, kind, file_id):
    return {'attachmentInfo': {'attachmentName': name, 'attachmentType': kind,
                               'fileId': file_id, 'fileType': file_type}}


AXA_PAYLOAD = json.dumps({'data': {
    'statCode': 'success',
    'cubList': [
        {'productName': '安盛天平货物运输保险协会货运保险条款（A）1/1/82',
         'attachments': [axa_attachment('货运保险条款（A）.pdf', '004', 'pdf', 'FID_CLAUSE%2B1='),
                         axa_attachment('货运保险费率表.pdf', '006', 'pdf', 'FID_RATE%2B1=')]},
        # 只有 docx 条款的产品：源站不提供 PDF，收下来由入库侧转 PDF。
        {'productName': '安盛天平附加放弃代位求偿保险条款',
         'attachments': [axa_attachment('放弃代位求偿.docx', '004', 'docx', 'FID_DOCX=')]},
        # 目录里存在但不在被测产品集合里的产品。
        {'productName': '安盛天平无关产品条款',
         'attachments': [axa_attachment('无关.pdf', '004', 'pdf', 'FID_OTHER=')]},
    ],
    'healthList': [
        {'productName': '安盛天平团体特定医疗费用保险（2020版A款）',
         'attachments': [axa_attachment('团体医疗条款.pdf', '004', 'pdf', 'FID_HEALTH='),
                         axa_attachment('团体医疗条款.pdf', '004', 'pdf', 'FID_HEALTH=')]},
    ],
    'retailList': [],
}}, ensure_ascii=False)


class AxaParseTest(unittest.TestCase):
    def test_parse_payload_keeps_section_order(self):
        rows = axa_parse(AXA_PAYLOAD)
        self.assertEqual([section for _, section in rows], ['商业险', '商业险', '商业险', '健康险'])

    def test_parse_payload_rejects_failed_stat_code(self):
        with self.assertRaises(ValueError):
            axa_parse(json.dumps({'data': {'statCode': 'fail'}}, ensure_ascii=False))
        with self.assertRaises(ValueError):
            axa_parse('<html>不是 JSON</html>')

    def test_attachments_keep_pdf_and_word_originals(self):
        rows = axa_parse(AXA_PAYLOAD)
        self.assertEqual([d['kind'] for d in axa_attachments(rows[0][0])], ['clause', 'rate_table'])
        self.assertEqual([d['format'] for d in axa_attachments(rows[1][0])], ['docx'])
        self.assertEqual(len(axa_attachments(rows[3][0])), 1)


class AxaDiscoverTest(unittest.IsolatedAsyncioTestCase):
    async def test_builds_type_download_urls_and_reports_not_found(self):
        gateway = RoutedGateway([('/getExclusionsCarClause.do', AXA_PAYLOAD)])
        result = await AxaTianpingPropertyAdapter(gateway).discover_documents(
            {'name': '安盛天平'},
            [{'id': 1, 'name': '安盛天平货物运输保险协会货运保险条款（A）1/1/82'},
             {'id': 2, 'name': '安盛天平团体特定医疗费用保险（2020版A款）'},
             {'id': 3, 'name': '安盛天平附加放弃代位求偿保险条款'}])
        self.assertEqual([(c['type'], c['productIds']) for c in result['candidates']],
                         [('clause', [1]), ('rate_table', [1]), ('clause', [3]), ('clause', [2])])
        # 产品名本身已带「条款」，标题不能再拼一次。
        self.assertEqual(result['candidates'][0]['title'],
                         '安盛天平货物运输保险协会货运保险条款（A）1/1/82')
        self.assertEqual(result['candidates'][1]['title'],
                         '安盛天平货物运输保险协会货运保险条款（A）1/1/82费率表')
        # 下载必须走 type=download：type=preview 返回的是在线预览页而不是文件本体。
        self.assertTrue(result['candidates'][0]['downloadUrl'].startswith(
            'https://chexian.axa.cn/fileViewAndDownload.do?type=download&fileId=FID_CLAUSE'))
        self.assertNotIn('preview', result['candidates'][0]['downloadUrl'])
        # 只有 docx 的产品也进候选：下载器认 docx，入库侧转 PDF。
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertEqual(result['unsearchedProductIds'], [])
        self.assertEqual(result['searchedSalesStatuses'], ['在售', '停售'])
        self.assertEqual(result['pageFailures'], [])

    async def test_api_failure_marks_every_product_unsearched(self):
        gateway = RoutedGateway([('/getExclusionsCarClause.do', RuntimeError('连接被重置'))])
        result = await AxaTianpingPropertyAdapter(gateway).discover_documents(
            {'name': '安盛天平'}, [{'id': 1, 'name': '甲'}, {'id': 2, 'name': '乙'}])
        self.assertEqual(result['candidates'], [])
        self.assertEqual(result['unsearchedProductIds'], [1, 2])
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertIn('安盛天平产品目录读取失败', result['pageFailures'][0]['message'])


class AxaRoutingTest(unittest.TestCase):
    def test_routes_axa_domains(self):
        registry = CompanyRegistry(None)
        for url in ('https://www.axa.cn/', 'https://chexian.axa.cn/',
                    'https://aidp.axa.cn/about_us/basicInfo/'):
            self.assertEqual(registry.adapter_key({'officialSiteUrl': url}), 'axatp')
        self.assertEqual(registry.adapter_key(
            {'officialSiteUrl': 'https://www.icbc-axa.com/'}), 'icbcaxa')


ZHONGAN_JKX = """
<html><body><div class="za-ab-content"><ul>
  <li><a target="_blank" href="//static.zhongan.com/upload/online/material/1.pdf">
    众安在线财产保险股份有限公司个人门急诊医疗保险（2026A版互联网）条款</a></li>
  <li><a target="_blank" href="//static.zhongan.com/upload/online/material/2.pdf">
    众安在线财产保险股份有限公司个人门急诊医疗保险（2026A版互联网）费率表</a></li>
  <li><a target="_blank" href="//static.zhongan.com/upload/online/material/2.pdf">
    众安在线财产保险股份有限公司个人门急诊医疗保险（2026A版互联网）费率表</a></li>
  <li><a target="_blank" href="https://www.zhongan.com/channel/public/x.html">返回</a></li>
</ul></div></body></html>
"""

ZHONGAN_YWS = """
<html><body><div class="za-ab-content"><ul>
  <li><a target="_blank" href="//static.zhongan.com/upload/online/material/3.pdf">
    众安在线财产保险股份有限公司个人住院医疗保险条款（互联网2026版E款）</a></li>
  <li><a target="_blank" href="//static.zhongan.com/upload/online/material/4.pdf">
    众安在线财产保险股份有限公司网站没有的产品条款</a></li>
</ul></div></body></html>
"""


class ZhonganParseTest(unittest.TestCase):
    def test_doc_kind_uses_suffix(self):
        self.assertEqual(zhongan_kind('…个人门急诊医疗保险费率表'), 'rate_table')
        self.assertEqual(zhongan_kind('…个人门急诊医疗保险条款'), 'clause')
        self.assertEqual(zhongan_kind('…保险条款（互联网2026版E款）'), 'clause')

    def test_product_title_strips_marker_in_both_positions(self):
        self.assertEqual(zhongan_title('甲保险条款', 'clause'), '甲保险')
        self.assertEqual(zhongan_title('甲保险条款（互联网2026版E款）', 'clause'), '甲保险（互联网2026版E款）')
        self.assertEqual(zhongan_title('甲保险费率表', 'rate_table'), '甲保险')

    def test_parse_page_joins_protocol_relative_and_dedupes(self):
        items = zhongan_parse(ZHONGAN_JKX, 'https://www.zhongan.com/channel/public/x.html')
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]['url'], 'https://static.zhongan.com/upload/online/material/1.pdf')
        self.assertEqual(items[1]['kind'], 'rate_table')


class ZhonganDiscoverTest(unittest.IsolatedAsyncioTestCase):
    async def test_matches_products_by_stripped_title(self):
        gateway = RoutedGateway([
            ('cpjbxx2021_jkx.html', ZHONGAN_JKX),
            ('cpjbxx2021_ywx.html', ZHONGAN_YWS),
            ('cpjbxx2021_jtqyccx.html', '<html><body></body></html>'),
            ('cpjbxx2021_zrx.html', '<html><body></body></html>'),
            ('cpjbxx2021_xybzx.html', '<html><body></body></html>'),
            ('cpjbxx2021_hyx.html', '<html><body></body></html>'),
            ('cpjbxx2021_jdclbx.html', '<html><body></body></html>'),
            ('cpjbxx2021_qt.html', '<html><body></body></html>'),
        ])
        result = await ZhonganOnlineAdapter(gateway).discover_documents(
            {'name': '众安在线'},
            [{'id': 1, 'name': '个人门急诊医疗保险（2026A版互联网）'},
             {'id': 2, 'name': '个人住院医疗保险（互联网2026版E款）'}])
        self.assertEqual([(c['type'], c['productIds']) for c in result['candidates']],
                         [('clause', [1]), ('rate_table', [1]), ('clause', [2])])
        self.assertEqual(len(result['searchedPages']), 8)
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertEqual(result['unsearchedProductIds'], [])
        self.assertEqual(result['pageFailures'], [])
        # 站外的那条「返回」链接不是 PDF，不能进候选。
        self.assertFalse(any('x.html' in c['downloadUrl'] for c in result['candidates']))

    async def test_category_failure_keeps_products_unsearched(self):
        gateway = RoutedGateway([
            ('cpjbxx2021_jkx.html', ZHONGAN_JKX),
            ('cpjbxx2021_ywx.html', RuntimeError('HTTP 503')),
        ])
        result = await ZhonganOnlineAdapter(gateway).discover_documents(
            {'name': '众安在线'}, [{'id': 7, 'name': '某个产品'}])
        self.assertEqual(result['candidates'], [])
        self.assertEqual(result['unsearchedProductIds'], [7])
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertTrue(any('意外险' in f['message'] for f in result['pageFailures']))


class ZhonganRoutingTest(unittest.TestCase):
    def test_routes_zhongan(self):
        registry = CompanyRegistry(None)
        self.assertEqual(registry.adapter_key({'officialSiteUrl': 'https://www.zhongan.com/'}),
                         'zhongan')
