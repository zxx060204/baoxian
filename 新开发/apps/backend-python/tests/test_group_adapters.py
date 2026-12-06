import re
import unittest

from urllib.parse import unquote

from baoxian_api.cic_group_adapter import CicGroupAdapter
from baoxian_api.cic_group_adapter import parse_page as parse_cic
from baoxian_api.cic_group_adapter import parse_search as parse_cic_search
from baoxian_api.cic_group_adapter import search_queries as cic_queries
from baoxian_api.cic_group_adapter import title_matches as cic_matches
from baoxian_api.company_gateway import CompanyHttpError
from baoxian_api.company_registry import CompanyRegistry
from baoxian_api.cpic_group_adapter import CpicGroupAdapter
from baoxian_api.cpic_group_adapter import parse_page as parse_cpic, pdf_target
from baoxian_api.ehuatai_group_adapter import (is_document_target,
                                              parse_page as parse_huatai,
                                              total_pages as huatai_pages)
from baoxian_api.group_shared import (clamp_pages, match_products, merge_results,
                                      result_without_source)

CONTRACT_FIELDS = ('candidates', 'searchedPages', 'pageFailures')


class FakeGateway:
    def __init__(self, pages=None):
        self.pages = pages or {}
        self.urls = []

    async def fetch_page(self, url, request=None):
        self.urls.append(url)
        for pattern, html in self.pages.items():
            if pattern in url:
                return {'url': url, 'html': html}
        return {'url': url, 'html': '<html></html>'}


HUATAI_PAGE = '''
<html><body><table>
<tr><th>保险产品名称</th><th>险种</th><th>产品分类</th></tr>
<tr><td><a href="/Uploads/File/2026/11/27/a.pdf" class="link">华泰财险雇主责任保险条款</a></td>
    <td>责任保险</td><td>P1</td></tr>
</table>
<div class="page-item"><a href="/product-basic-info/p/884.html">884</a></div>
</body></html>'''

CIC_PAGE = '''
<html><body><ul class="list_ul">
<li><span class="span_fs">产品名称</span><span>分级信息</span><span>披露日期</span></li>
<li><a href="/u/cms/zhcaixian/202009/18182629p7hr.pdf"><i></i>
    <span class="span_fs">机动车交通事故责任强制保险条款</span></a>
    <span>P1</span><span>2020-09-18</span></li>
</ul></body></html>'''

CPIC_PAGE = '''
<html><body><table>
<tr><td>序号</td><td>产品名称</td><td>条款下载</td><td>费率表下载</td>
    <td>报备文件编号</td><td>备案编号</td></tr>
<tr><td>1</td><td>太保互联网个人一年期住院I款医疗保险</td>
    <td><a href="/upload/resources/file/2026/11/06/107758.pdf">点击下载</a></td>
    <td><a href="/upload/resources/file/2026/11/06/107759.pdf">点击下载</a></td>
    <td>太保健〔2026〕180号</td><td>医疗保险058号</td></tr>
</table></body></html>'''

CPIC_LIFE_PAGE = '''
<html><body><table>
<thead><tr><th>序号</th><th>产品名称及条款</th><th>费率表</th>
<th>产品现金价值表</th><th>产品说明/产品说明书</th><th>停售日期</th><th>历史版本</th></tr></thead>
<tbody><tr><td>1</td>
<td><a href="/mpdfjs/pdf.html?file=/upload/resources/file/2023/10/12/77283.pdf">太保特定团体意外伤害保险</a></td>
<td></td><td></td><td></td><td></td><td></td></tr></tbody>
</table></body></html>'''


class PageBudgetTests(unittest.TestCase):
    def test_clamp_reports_truncation(self):
        self.assertEqual(clamp_pages(5, 20), (5, False))
        self.assertEqual(clamp_pages(20, 20), (20, False))
        # 超过上限：返回上限值，并明确告诉调用方「被截断了」。
        self.assertEqual(clamp_pages(21, 20), (20, True))
        self.assertEqual(clamp_pages(0, 20), (1, False))
        self.assertEqual(clamp_pages(None, 20), (1, False))
        self.assertEqual(clamp_pages('不是数字', 20), (1, False))



def cpic_list_page(index, last_shown=10):
    """一页目录：一行产品 + 分页器（页码条只显示 10 个，滚动着走）。"""
    links = ''.join(f'<a href="index_{number}.shtml">{number}</a>'
                    for number in range(1, last_shown + 1))
    return f'''
<html><body><table>
<tr><td>序号</td><td>产品名称</td><td>条款下载</td></tr>
<tr><td>1</td><td>太保第{index}页示例产品</td>
    <td><a href="/upload/resources/file/2026/12/0{index}/p{index}.pdf">点击下载</a></td></tr>
</table><div class="pager">{links}</div></body></html>'''


class CpicRollingPagerTest(unittest.IsolatedAsyncioTestCase):
    """分页器只显示 10 个页码：首页看见的「最大页码」不等于总页数。

    真实站点上「太保集团互联网保险」目录共 14 页，但任何一页的页码条都只写到 10 左右，
    按「首页最大页码」当上限会漏掉后 4 页（40% 的条款）。
    """

    class RollingGateway:
        def __init__(self, existing, declared_on_first=10):
            self.existing = existing
            self.declared_on_first = declared_on_first

        async def fetch_page(self, url, request=None):
            number = 1
            found = re.search(r'index_(\d+)\.shtml', url)
            if found:
                number = int(found.group(1))
            if number > self.existing:
                raise CompanyHttpError(404)   # 越过最后一页，站点直接 404
            # 页码条：首页显示 1…min(总页数, 10)，往后滚动的窗口是 number…number+9
            last_shown = min(self.existing, self.declared_on_first if number == 1 else number + 3)
            return {'url': url, 'html': cpic_list_page(number, last_shown)}

    async def test_reads_past_the_pager_window(self):
        gateway = self.RollingGateway(existing=14)
        result = await CpicGroupAdapter(gateway).discover_documents(
            {'name': '太保产险'},
            [{'id': 1, 'name': '太保第14页示例产品'}])
        group_pages = [page for page in result['searchedPages'] if 'cpic.com.cn/jkx' in page]
        self.assertEqual(len(group_pages), 14)
        self.assertEqual(result['pageFailures'], [])
        self.assertEqual([candidate['productIds'] for candidate in result['candidates']], [[1]])

    async def test_404_right_after_last_page_is_not_a_failure(self):
        gateway = self.RollingGateway(existing=3)
        result = await CpicGroupAdapter(gateway).discover_documents(
            {'name': '太保产险'}, [{'id': 2, 'name': '不存在的产品'}])
        self.assertEqual(result['pageFailures'], [])
        self.assertEqual(result['notFoundProductIds'], [2])


class GroupParseTests(unittest.TestCase):
    def test_huatai_parses_row_and_page_count(self):
        rows = parse_huatai(HUATAI_PAGE)
        self.assertEqual(rows[0]['name'], '华泰财险雇主责任保险条款')
        self.assertEqual(rows[0]['category'], '责任保险')
        self.assertEqual(rows[0]['grade'], 'P1')
        self.assertEqual(huatai_pages(HUATAI_PAGE), 884)

    def test_huatai_keeps_word_originals_and_skips_empty_links(self):
        """全量实测出现过 .docx 和 href="javascript:;"：前者转 PDF 入库，后者挡掉。"""
        self.assertTrue(is_document_target('/Uploads/File/2024/03/21/u1.docx'))
        self.assertTrue(is_document_target('/Uploads/File/2024/03/21/u1.doc'))
        self.assertFalse(is_document_target('javascript:;'))
        self.assertFalse(is_document_target('/Uploads/File/2024/03/21/u1.pdf.zip'))
        self.assertTrue(is_document_target('/Uploads/File/2026/11/27/u1.PDF'))
        self.assertTrue(is_document_target('/Uploads/File/2026/11/27/u1.pdf?x=1'))

    def test_cic_parses_list_item(self):
        rows = parse_cic(CIC_PAGE)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['name'], '机动车交通事故责任强制保险条款')
        self.assertEqual(rows[0]['grade'], 'P1')
        self.assertEqual(rows[0]['date'], '2020-09-18')

    def test_cpic_maps_columns_by_header(self):
        rows = parse_cpic(CPIC_PAGE)
        kinds = [doc['kind'] for doc in rows[0]['docs']]
        self.assertEqual(kinds, ['clause', 'rate_table'])

    def test_cpic_reads_pdf_from_preview_page(self):
        rows = parse_cpic(CPIC_LIFE_PAGE)
        self.assertEqual(rows[0]['docs'][0]['href'], '/upload/resources/file/2023/10/12/77283.pdf')
        self.assertEqual(pdf_target('/mpdfjs/pdf.html?file=/a/b.pdf'), '/a/b.pdf')
        self.assertEqual(pdf_target('/a/b.pdf'), '/a/b.pdf')


class GroupMatchTests(unittest.TestCase):
    def test_longest_contained_name_wins(self):
        products = [{'id': 1, 'name': '雇主责任保险'},
                    {'id': 2, 'name': '雇主责任保险附加紧急运送费用条款'}]
        matched = match_products('华泰财险雇主责任保险附加紧急运送费用条款（2026版）', products)
        self.assertEqual([product['id'] for product in matched], [2])

    def test_reverse_match_requires_single_candidate(self):
        products = [{'id': 1, 'name': '华泰财险机动车保险条款（2020版）'}]
        self.assertEqual([p['id'] for p in match_products('机动车保险条款', products)], [1])

    def test_merge_keeps_order_and_dedupes(self):
        first = {'candidates': [{'productIds': [1], 'type': 'clause', 'title': 'a',
                                 'downloadUrl': 'http://x/a.pdf', 'sourcePageUrl': 'http://x'}],
                 'searchedPages': ['http://x/1'], 'searchedProductIds': [1],
                 'notFoundProductIds': [], 'unsearchedProductIds': [], 'pageFailures': []}
        second = dict(first)
        merged = merge_results([first, second], [{'id': 1, 'name': 'a'}])
        self.assertEqual(len(merged['candidates']), 1)
        self.assertEqual(merged['searchedPages'], ['http://x/1'])

    def test_merge_unsearched_is_intersection(self):
        """一家子公司查过，就不能把产品标成「未搜索」。"""
        searched = {'candidates': [], 'searchedPages': ['http://a'], 'searchedProductIds': [7],
                    'notFoundProductIds': [7], 'unsearchedProductIds': [], 'pageFailures': []}
        skipped = {'candidates': [], 'searchedPages': [], 'searchedProductIds': [],
                   'notFoundProductIds': [], 'unsearchedProductIds': [7], 'pageFailures': []}
        merged = merge_results([searched, skipped], [{'id': 7, 'name': '示例'}])
        self.assertEqual(merged['unsearchedProductIds'], [])
        self.assertEqual(merged['notFoundProductIds'], [7])

    def test_result_without_source_marks_all_products(self):
        result = result_without_source('站点为前端渲染', 'http://x', [{'id': 1}, {'id': 2}])
        self.assertEqual(result['candidates'], [])
        self.assertEqual(result['unsearchedProductIds'], [1, 2])
        self.assertEqual(result['pageFailures'][0]['message'], '站点为前端渲染')


GROUP_SITES = (
    ('中国人民保险集团', 'https://www.picc.com', 'picc_group'),
    ('中国人寿保险（集团）', 'https://www.chinalife.com.cn', 'chinalife_group'),
    ('中国太平保险集团', 'https://www.cntaiping.com', 'cntaiping_group'),
    ('中国再保险（集团）', 'https://www.chinare.com.cn', 'chinare_group'),
    ('中国平安保险（集团）', 'https://www.pingan.com', 'pingan_group'),
    ('中国太平洋保险（集团）', 'https://www.cpic.com.cn', 'cpic_group'),
    ('中华联合保险集团', 'https://www.cic.cn', 'cic_group'),
    ('阳光保险集团', 'https://www.sinosig.com', 'sinosig_group'),
    ('华泰保险集团', 'https://www.ehuatai.com', 'ehuatai_group'),
    ('安邦保险集团', 'http://www.anbanggroup.com', 'anbang_group'),
    ('富德保险控股', 'http://www.funde-ins.com', 'funde_group'),
    ('泰康保险集团', 'https://www.taikang.com', 'taikang_group'),
    ('大家保险集团', 'https://www.djbx.com', 'djbx_group'),
    ('安联（中国）保险控股', 'http://www.allianzholding.cn', 'allianz_group'),
)


class GroupRoutingTests(unittest.IsolatedAsyncioTestCase):
    def test_every_group_site_has_its_own_adapter(self):
        registry = CompanyRegistry(FakeGateway())
        for name, site, expected in GROUP_SITES:
            with self.subTest(name=name):
                self.assertEqual(registry.adapter_key({'officialSiteUrl': site}), expected)

    def test_subsidiary_domains_are_not_swallowed_by_group_adapter(self):
        registry = CompanyRegistry(FakeGateway())
        for site in ('https://life.pingan.com', 'https://health.pingan.com',
                     'https://health.cpic.com.cn'):
            with self.subTest(site=site):
                self.assertNotIn(registry.adapter_key({'officialSiteUrl': site}),
                                 {key for _, _, key in GROUP_SITES})

    def test_property_cic_routes_to_the_catalog_that_actually_holds_the_files(self):
        """property.cic.cn 是中华财险自己的目录（cic_group 就是直接解析这个站）。

        与 life.pingan.com 一类不同：集团适配器在这里不是「吃掉」子公司，
        而是本来就以财险目录为数据源，所以按主机显式登记而不是留给通用适配器。
        """
        registry = CompanyRegistry(FakeGateway())
        self.assertEqual(registry.adapter_key({'officialSiteUrl': 'https://property.cic.cn'}),
                         'cic_group')
        self.assertEqual(registry.adapter_key({'officialSiteUrl': 'https://life.cic.cn'}), None)

    async def test_all_group_adapters_return_contract(self):
        gateway = FakeGateway({'pc.ehuatai.com': HUATAI_PAGE,
                               'property.cic.cn': CIC_PAGE,
                               'hlwbxcpxx': CPIC_PAGE})
        registry = CompanyRegistry(gateway)
        for name, site, _ in GROUP_SITES:
            with self.subTest(name=name):
                result = await registry.discover_documents(
                    {'name': name, 'officialSiteUrl': site},
                    [{'id': 1, 'name': '示例保险', 'salesStatus': 'on_sale'}])
                for field in CONTRACT_FIELDS:
                    self.assertIn(field, result)

    async def test_unsupported_sites_explain_themselves(self):
        """没抓到资料时必须留下交代：要么写明为什么抓不到，要么把产品标为「查过但没有」。"""
        registry = CompanyRegistry(FakeGateway())
        for name, site, _ in GROUP_SITES:
            result = await registry.discover_documents(
                {'name': name, 'officialSiteUrl': site},
                [{'id': 9, 'name': '示例保险', 'salesStatus': 'on_sale'}])
            if result['candidates']:
                continue
            with self.subTest(name=name):
                accounted = bool(result['pageFailures']) or 9 in (result['notFoundProductIds'] or [])
                self.assertTrue(accounted, f'{name} 既没有产出，也没有说明原因')
                self.assertTrue(all(failure.get('message') for failure in result['pageFailures']))


CIC_SEARCH_PAGE = '''
<html><body><ul class="deta_list">
<li class="deta_li"><a href="/u/cms/zhcaixian/201705/11144035ctsu.doc">水暖管爆裂附加险-中华联合（备案）[2010]附446号-条款</a></li>
<li class="deta_li"><a href="/u/cms/zhcaixian/202608/13152102i6io.pdf">中华联合财产保险股份有限公司附加水暖管爆裂保险</a></li>
<li class="deta_li"><a href="javascript:;">相关新闻</a></li>
</ul></body></html>'''


class CicSearchTests(unittest.TestCase):
    def test_parse_search_keeps_file_links_with_title(self):
        rows = parse_cic_search(CIC_SEARCH_PAGE)
        self.assertEqual([row['name'] for row in rows],
                         ['水暖管爆裂附加险-中华联合（备案）[2010]附446号-条款',
                          '中华联合财产保险股份有限公司附加水暖管爆裂保险'])
        self.assertEqual(rows[1]['href'], '/u/cms/zhcaixian/202608/13152102i6io.pdf')

    def test_search_queries_drop_company_prefix_brackets_and_tail(self):
        queries = cic_queries('中华联合财产保险股份有限公司无人机综合保险（2024版）附加按日计算保费保险')
        self.assertEqual(queries[0], '中华联合财产保险股份有限公司无人机综合保险（2024版）附加按日计算保费保险')
        self.assertTrue(all(not q.startswith('中华联合财产保险股份有限公司') for q in queries[1:]))
        self.assertIn('无人机综合保险附加按日计算保费保险', queries)

    def test_title_matches_tolerates_version_and_company_prefix(self):
        self.assertTrue(cic_matches('中华联合财产保险股份有限公司附加水暖管爆裂保险',
                                    '附加水暖管爆裂保险'))
        self.assertTrue(cic_matches('中华财险天津市商业性肉牛收入保险（2026版）条款',
                                    '中华财险天津市商业性肉牛收入保险'))

    def test_title_matches_does_not_swallow_other_riders(self):
        """「工程保险」不能把「工程保险附加岩爆保险」认成自己。"""
        self.assertFalse(cic_matches('中华联合财产保险股份有限公司工程保险附加岩爆保险',
                                     '中华联合财产保险股份有限公司工程保险'))


class CicSearchGateway:
    """站内搜索替身：按 q= 参数返回不同结果，记录访问过的地址。"""

    def __init__(self, pages):
        self.pages = pages
        self.urls = []

    async def fetch_page(self, url, request=None):
        self.urls.append(url)
        query = unquote(url.split('q=', 1)[1]) if 'q=' in url else ''
        value = self.pages.get(query)
        if isinstance(value, Exception):
            raise value
        return {'url': url, 'html': value or '<html><body></body></html>'}


class CicSearchDiscoverTests(unittest.IsolatedAsyncioTestCase):
    async def test_search_hit_becomes_candidate(self):
        gateway = CicSearchGateway({'附加水暖管爆裂保险': CIC_SEARCH_PAGE})
        result = await CicGroupAdapter(gateway).discover_documents(
            {'name': '中华联合财产保险'}, [{'id': 1, 'name': '附加水暖管爆裂保险'}])
        self.assertEqual([candidate['productIds'] for candidate in result['candidates']], [[1]])
        self.assertEqual(result['candidates'][0]['downloadUrl'],
                         'http://property.cic.cn/u/cms/zhcaixian/202608/13152102i6io.pdf')
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertEqual(result['unsearchedProductIds'], [])
        self.assertTrue(result['candidates'][0]['snapshotHtml'].count('<li>') == 1)

    async def test_search_miss_marks_not_found(self):
        gateway = CicSearchGateway({'不存在的产品': CIC_SEARCH_PAGE})
        result = await CicGroupAdapter(gateway).discover_documents(
            {'name': '中华联合财产保险'}, [{'id': 2, 'name': '不存在的产品'}])
        self.assertEqual(result['candidates'], [])
        self.assertEqual(result['notFoundProductIds'], [2])

    async def test_search_failure_marks_unsearched_and_reports_page(self):
        gateway = CicSearchGateway({'坏掉的产品': RuntimeError('HTTP 502')})
        result = await CicGroupAdapter(gateway).discover_documents(
            {'name': '中华联合财产保险'}, [{'id': 3, 'name': '坏掉的产品'}])
        self.assertEqual(result['unsearchedProductIds'], [3])
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertEqual(result['pageFailures'][0]['productIds'], [3])

    async def test_empty_search_pages_raise_page_failure(self):
        """整站搜索一条都没解析出来（改版）时不能静默返回「官网没有」。"""
        gateway = CicSearchGateway({})
        result = await CicGroupAdapter(gateway).discover_documents(
            {'name': '中华联合财产保险'}, [{'id': 4, 'name': '某产品保险'}])
        self.assertEqual(result['pageFailures'][0]['message'],
                         '中华财险站内搜索未返回任何结果，疑似改版')
        self.assertEqual(result['notFoundProductIds'], [4])
