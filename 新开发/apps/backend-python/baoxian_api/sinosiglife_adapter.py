"""阳光人寿保险股份有限公司官网资料目录适配器（占位）。

实测结论（2026-11）：

1. `https://life.sinosig.com/` 返回的是一段 695 字节的 Vue 挂载壳，`<div id="app">`
   里什么都没有，而且页面用相对路径引 `js/app.*.js`——直接访问
   `/productList/ProductTerms` 时浏览器会把脚本解析成 `/productList/js/app.*.js`，
   404，页面永远是白屏；真正可用的路由是 hash 形式 `/#/productList/...`。
2. 客服口径的「公开信息披露 - 基本信息 - 产品基本信息」在渲染后的导航里点不出来，
   hash 路由 `/consumer/servicePublicize` 拿到的是消保文章列表（`/cs/article/search`），
   不是产品条款。
3. 营销子站 `https://product.sinosig.com/` 的产品数据来自
   `/c/pageconfig_v2/page_product`，只有产品名、标签、海报图和二维码，**没有任何 PDF**；
   `page_productClass`、`productList/ProductTerms`（实际是特药门店附表）同理。
4. 该站还只协商低强度 TLS 套件，纯 httpx 请求要先过 tls_compat 那层才拿得到响应。

也就是说条款 PDF 藏在登录态或某个未公开的接口后面，先把障碍写清楚，
等找到稳定入口再换成真适配器；不要让任务报告里出现「查过了，没有」这种假阴性。
"""

from .group_shared import UnsupportedSiteAdapter


class SinosigLifeAdapter(UnsupportedSiteAdapter):
    key = 'sinosiglife'
    site_name = '阳光人寿'
    entry_url = 'https://life.sinosig.com/'
    reason = ('官网是 Vue 挂载壳且脚本用相对路径（非 hash 路由抓到的是白屏），'
              '「公开信息披露 - 产品基本信息」没有可请求的静态地址；'
              '营销子站 product.sinosig.com 的产品接口只给海报图和二维码，不含条款 PDF')
