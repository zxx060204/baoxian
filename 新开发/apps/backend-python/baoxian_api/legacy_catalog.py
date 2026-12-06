"""把「按产品定向搜索」的旧式适配器包装成官方目录契约。

系统里有两代适配器：

* 新一代实现 ``official_catalog.CatalogAdapter``（``list_catalogs`` / ``read_page``），
  能逐页遍历官网目录、给出每一行的资料归属，worker 用它判定「官网查全了没有」；
* 旧一代实现 ``discover_documents(company, products)``，拿到产品清单后去官网按名字
  找对应条目，返回 ``candidates / searchedPages / pageFailures`` 这份既有回执。

旧一代无法枚举官网的全量目录（它只回答「这几个产品有没有材料」），但它的回执对
worker 仍然有价值：命中的候选、读不出来的页面、以及为什么读不出来。这里把它包成
一个 ``scoped`` 目录：目录只有一页、由适配器自己决定搜哪些页，候选以
``scoped_candidates`` 上交，由 ``product_catalog`` 统一投影成任务回执。

这样两代适配器对 worker 是同一个入口，旧适配器不必为了换契约重写解析逻辑；
哪一家要升级成逐页遍历，把它的类改成实现 ``list_catalogs`` / ``read_page`` 即可，
``company_registry`` 会自动走新契约（见 ``catalog_for``）。
"""

from .official_catalog import CatalogEntry, CatalogFailure, CatalogPage, CatalogSource


class LegacyCatalog:
    """scoped 目录：一次搜索即整个目录，不提供逐页游标。"""

    def __init__(self, adapter, company, products):
        self.adapter, self.company, self.products = adapter, company, products
        self._result = None
        # 旧适配器若自带 read_filing（条款 PDF 校验），原样透传给 product_catalog。
        self.read_filing = getattr(adapter, 'read_filing', None)

    def list_catalogs(self):
        url = self.company.get('documentEntryUrl') or self.company.get('officialSiteUrl')
        if not url:
            raise ValueError('公司未配置官网')
        return (CatalogEntry('product_documents', '产品基本信息', url, scoped=True),)

    async def read_page(self, query):
        result = await self._search()
        pages = tuple(result.get('searchedPages') or ())
        failures = tuple(
            CatalogFailure('html_search_failed', item.get('message') or '页面读取失败', url=item.get('url'))
            for item in result.get('pageFailures') or ()
        )
        return CatalogPage(
            CatalogSource(pages[0] if pages else query.entry.url, snapshot_kind='html'),
            failures=failures,
            reported_pages=1,
            source_pages=pages,
            scoped_candidates=tuple(result.get('candidates') or ()),
        )

    async def _search(self):
        # 目录遍历器会对同一页读两次（refresh），搜索只跑一次，结果复用。
        if self._result is None:
            self._result = await self.adapter.discover_documents(self.company, self.products)
        return self._result
