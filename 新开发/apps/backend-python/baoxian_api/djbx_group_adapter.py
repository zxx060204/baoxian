"""大家保险集团（djbx.com）官网适配器。

集团站「全部产品」入口 service.djbx.com/officialproduct/index.do 已 301 到 404，
服务中心整块显示「服务已下架」。公开信息披露仍在，是 CMS 生成的栏目页：

* 公司概况      /col/col100/index.html
* 专项信息      /col/col103/index.html
* 公开信息披露  /col/col144/index.html

栏目页纯 HTTP 能取到壳，但列表由 JS 拼出（首屏只有 2 条 PDF），所以走渲染通道把整页
展开后再抽文件。实测栏目里只有公司公告类 PDF，没有条款/费率表——大家的产品条款由
大家财险、大家人寿各自披露，集团站不托管。
"""

from .rendered_catalog import RenderedCatalogAdapter


class DjbxGroupAdapter(RenderedCatalogAdapter):
    key = 'djbx_group'
    site_name = '大家保险'
    pages = (
        {'url': 'https://www.djbx.com/col/col144/index.html',
         'label': '公开信息披露', 'options': {'scrollToBottom': True, 'waitForIdleMs': 2000}},
        {'url': 'https://www.djbx.com/col/col100/index.html',
         'label': '公司概况', 'options': {'scrollToBottom': True, 'waitForIdleMs': 1500}},
        {'url': 'https://www.djbx.com/col/col103/index.html',
         'label': '专项信息', 'options': {'scrollToBottom': True, 'waitForIdleMs': 1500}},
    )
