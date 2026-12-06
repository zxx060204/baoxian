import unittest

from baoxian_api.company_registry import CompanyRegistry
from baoxian_api.legacy_catalog import LegacyCatalog
from baoxian_api.official_catalog import CatalogQuery


COMPANY = {'id': 1, 'name': '建信人寿保险股份有限公司', 'officialSiteUrl': 'https://www.ccb-life.com.cn'}


class StubLegacyAdapter:
    """旧式适配器：只回答「这几个产品有没有材料」。"""

    def __init__(self, result=None):
        self.result = result or {}

    async def discover_documents(self, company, products):
        return self.result


LEGACY_RESULT = {
    'candidates': [{
        'productIds': [7], 'type': 'clause', 'title': '示例终身寿险 产品条款',
        'downloadUrl': 'https://www.ccb-life.com.cn/static/a.pdf',
        'sourcePageUrl': 'https://www.ccb-life.com.cn/html/6182/3131/index.html',
        'sourceText': '示例终身寿险（建信人寿，在售）', 'snapshotKind': 'html_excerpt',
        'snapshotHtml': '<p>示例终身寿险</p>',
    }],
    'searchedPages': ['https://www.ccb-life.com.cn/html/6182/3131/index.html'],
    'searchedSalesStatuses': ['在售', '停售'],
    'searchedProductIds': [7],
    'notFoundProductIds': [],
    'unsearchedProductIds': [],
    'pageFailures': [],
}


class LegacyCatalogTests(unittest.IsolatedAsyncioTestCase):
    async def test_search_result_becomes_one_scoped_catalog_page(self):
        catalog = LegacyCatalog(StubLegacyAdapter(LEGACY_RESULT), COMPANY, [{'id': 7, 'name': '示例终身寿险'}])
        entry, = catalog.list_catalogs()
        self.assertTrue(entry.scoped)
        page = await catalog.read_page(CatalogQuery(entry))
        self.assertEqual(page.source.url, LEGACY_RESULT['searchedPages'][0])
        self.assertEqual(page.source_pages, tuple(LEGACY_RESULT['searchedPages']))
        self.assertEqual(page.scoped_candidates, tuple(LEGACY_RESULT['candidates']))
        self.assertIsNone(page.next_cursor)
        self.assertEqual(page.failures, ())

    async def test_page_failures_keep_their_reason(self):
        result = {**LEGACY_RESULT, 'candidates': [], 'pageFailures': [
            {'url': 'https://www.ccb-life.com.cn/html/6182/3131/index.html', 'message': '目录页被 WAF 拦（403）'}]}
        catalog = LegacyCatalog(StubLegacyAdapter(result), COMPANY, [{'id': 7, 'name': '示例终身寿险'}])
        page = await catalog.read_page(CatalogQuery(catalog.list_catalogs()[0]))
        self.assertEqual(page.failures[0].code, 'html_search_failed')
        self.assertIn('403', page.failures[0].message)

    async def test_search_runs_once_per_task(self):
        calls = []

        class Counting(StubLegacyAdapter):
            async def discover_documents(self, company, products):
                calls.append(company)
                return LEGACY_RESULT

        catalog = LegacyCatalog(Counting(), COMPANY, [{'id': 7, 'name': '示例终身寿险'}])
        query = CatalogQuery(catalog.list_catalogs()[0])
        await catalog.read_page(query)
        await catalog.read_page(query)
        self.assertEqual(len(calls), 1)

    def test_registry_wraps_legacy_adapters_and_keeps_native_ones(self):
        registry = CompanyRegistry(None)
        legacy = registry.catalog_for(
            {'name': '建信人寿保险股份有限公司', 'officialSiteUrl': 'https://www.ccb-life.com.cn'}, [])
        self.assertIsInstance(legacy, LegacyCatalog)
        self.assertEqual(legacy.list_catalogs()[0].scoped, True)
        native = registry.catalog_for(
            {'name': '友邦人寿保险有限公司', 'officialSiteUrl': 'https://www.aia.com.cn'}, [])
        self.assertFalse(isinstance(native, LegacyCatalog))
        self.assertTrue(hasattr(native, 'read_page'))


class RegistryContractTests(unittest.IsolatedAsyncioTestCase):
    async def test_discover_documents_returns_the_shared_receipt(self):
        class Gateway:
            async def fetch_page(self, url, request=None):
                return {'url': url, 'html': '<html><body><a href="a.pdf">产品条款</a></body></html>'}
        registry = CompanyRegistry(Gateway())
        result = await registry.discover_documents(
            {'id': 1, 'name': '建信人寿保险股份有限公司', 'officialSiteUrl': 'https://www.ccb-life.com.cn'},
            [{'id': 7, 'name': '示例终身寿险'}])
        # scoped 目录不宣称「官网已查全」，但会交出搜到的候选与读过的页面。
        self.assertFalse(result['coverageComplete'])
        self.assertEqual(len(result['searchedPages']), 1)
        self.assertIn('candidates', result)
