import unittest

from baoxian_api.rendered_catalog import RenderedCatalogAdapter, extract_documents

ALLIANZ_PAGE = '''
<html><body>
<a href="/dev-api/profile/upload/2026/05/12/a.pdf">安联守护人生医疗保险条款</a>
<a href="/dev-api/profile/upload/2026/05/12/b.pdf">安联守护人生医疗保险费率表</a>
<a href="/dev-api/profile/upload/2026/05/12/c.pdf">安联（中国）保险控股临时信息披露报告2026年2号</a>
<a href="javascript:void(0)">下一页</a>
</body></html>'''

DJBX_PAGE = '''
<html><body><table><tr><td>2026-05-12</td>
<td><a href="/module/download/downfile.jsp?classid=0&amp;showname=%E9%92%A2%E9%93%81%E4%BA%BA%E5%91%98%E6%84%8F%E5%A4%96%E4%BC%A4%E5%AE%B3%E4%BF%9D%E9%99%A9%E6%9D%A1%E6%AC%BE.pdf">下载</a></td>
</tr></table></body></html>'''


class ExtractDocumentsTests(unittest.TestCase):
    def test_keeps_clause_like_files_and_drops_reports(self):
        docs = extract_documents(ALLIANZ_PAGE, 'https://www.allianzholding.cn/x/')
        kinds = [doc['kind'] for doc in docs]
        self.assertEqual(kinds, ['clause', 'rate_table'])
        self.assertEqual(docs[0]['url'],
                         'https://www.allianzholding.cn/dev-api/profile/upload/2026/05/12/a.pdf')

    def test_reads_kind_from_encoded_filename(self):
        docs = extract_documents(DJBX_PAGE, 'https://www.djbx.com/col/col100/index.html')
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0]['kind'], 'clause')
        self.assertIn('showname=', docs[0]['url'])


class FakeGateway:
    def __init__(self, pages=None, error=None):
        self.pages = pages or {}
        self.error = error
        self.requests = []

    async def fetch_page(self, url, request=None):
        self.requests.append((url, request))
        if self.error is not None:
            raise self.error
        for pattern, html in self.pages.items():
            if pattern in url:
                return {'url': url, 'html': html, 'rendered': True}
        return {'url': url, 'html': '<html></html>', 'rendered': True}


class AdapterClass(RenderedCatalogAdapter):
    key = 'demo_group'
    site_name = '演示保险'
    pages = ({'url': 'https://demo.example/disclosure', 'label': '披露',
              'options': {'waitForIdleMs': 2000}},)


PRODUCTS = [{'id': 1, 'name': '安联守护人生医疗保险'}, {'id': 2, 'name': '钢铁人员意外伤害保险'}]


class RenderedCatalogAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def test_matches_products_and_reports_contract(self):
        gateway = FakeGateway({'disclosure': ALLIANZ_PAGE})
        result = await AdapterClass(gateway).discover_documents({}, PRODUCTS)
        self.assertEqual([candidate['type'] for candidate in result['candidates']],
                         ['clause', 'rate_table'])
        self.assertEqual(result['candidates'][0]['productIds'], [1])
        self.assertEqual(result['searchedProductIds'], [1])
        self.assertEqual(result['notFoundProductIds'], [2])
        self.assertEqual(result['searchedPages'], ['https://demo.example/disclosure'])
        self.assertEqual(result['pageFailures'], [])
        self.assertEqual(gateway.requests[0][1]['render'], 'always')
        self.assertEqual(gateway.requests[0][1]['renderOptions']['waitForIdleMs'], 2000)

    async def test_render_failure_marks_products_unsearched(self):
        gateway = FakeGateway(error=RuntimeError('HTTP 412'))
        result = await AdapterClass(gateway).discover_documents({}, PRODUCTS)
        self.assertEqual(result['unsearchedProductIds'], [1, 2])
        self.assertEqual(result['notFoundProductIds'], [])
        self.assertIn('浏览器渲染失败', result['pageFailures'][0]['message'])
        self.assertIn('HTTP 412', result['pageFailures'][0]['message'])

    async def test_rendered_page_without_matching_docs_is_reported(self):
        gateway = FakeGateway({'disclosure': ALLIANZ_PAGE})
        result = await AdapterClass(gateway).discover_documents(
            {}, [{'id': 5, 'name': '完全无关的保险'}])
        self.assertEqual(result['candidates'], [])
        self.assertEqual(result['notFoundProductIds'], [5])
        self.assertIn('均未匹配在库产品', result['pageFailures'][-1]['message'])

    async def test_company_entry_url_overrides_site_pages(self):
        gateway = FakeGateway({'custom': DJBX_PAGE})
        result = await AdapterClass(gateway).discover_documents(
            {'documentEntryUrl': 'https://demo.example/custom'}, PRODUCTS)
        self.assertEqual(gateway.requests[0][0], 'https://demo.example/custom')
        self.assertEqual(result['candidates'][0]['productIds'], [2])
