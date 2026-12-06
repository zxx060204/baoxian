"""中国平安保险（集团）（pingan.com）官网适配器。

平安的公开信息分散在集团、产险（property.pingan.com）、寿险、健康险各自的门户里，
且都是前端渲染：集团首页源码里没有指向「信息披露 / 产品目录」的 <a>，/xxpl/ 一类
路径统一 404 或 302 到 404 页。

走渲染通道后集团站与产险门户都能正常渲染（导航、热销产品、产品名称都在），但：
* 披露栏目由 hover 菜单触发，菜单项不带 href；
* 产品条款不在门户页面上，而是在投保流程里的「条款」tab 后面（baoxian.pingan.com
  的 productInfo 单页应用），需要产品编码才能拼出地址。

所以适配器渲染后如实报告「未在门户页拿到条款文件链接」，并把已知的两个门户入口
列进报告，便于后续按子公司产品编码接入。
"""

from .rendered_catalog import RenderedCatalogAdapter


class PinganGroupAdapter(RenderedCatalogAdapter):
    key = 'pingan_group'
    site_name = '中国平安'
    pages = (
        {'url': 'https://www.pingan.com/',
         'label': '集团首页',
         'options': {'waitForIdleMs': 3000, 'scrollToBottom': True,
                     'capture': ['/api/', 'official']}},
        {'url': 'https://property.pingan.com/',
         'label': '产险门户',
         'options': {'waitForIdleMs': 3000, 'scrollToBottom': True,
                     'capture': ['/api/']}},
    )
