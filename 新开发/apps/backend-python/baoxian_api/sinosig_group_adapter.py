"""阳光保险集团（sinosig.com）官网适配器。

sinosig.com 是 Vue 单页应用：首页源码只有挂载壳，导航与内容全由 static.sinosig.com
上的 JS bundle 在浏览器里渲染，路由与接口都不出现在 HTML 里。

走渲染通道后集团站首页可正常渲染（导航、热销产品、集团成员都能看到），但「公开信息披露」
是 hover 展开的二级菜单，菜单项不带 href；子公司门户（如 life.sinosig.com）是 hash 路由
的单页应用，披露内容同样藏在点击之后的接口里。

因此适配器渲染后如实报告「站点可渲染，但披露栏目未暴露条款文件链接」——结论具体到
「卡在哪一步」，运营据此判断是否需要人工提供栏目深链。
"""

from .rendered_catalog import RenderedCatalogAdapter


class SinosigGroupAdapter(RenderedCatalogAdapter):
    key = 'sinosig_group'
    site_name = '阳光保险'
    pages = (
        {'url': 'https://www.sinosig.com/',
         'label': '集团首页',
         'options': {'waitForIdleMs': 3000, 'scrollToBottom': True,
                     'capture': ['/app/', '/api/']}},
        {'url': 'https://life.sinosig.com/#/index/Index',
         'label': '阳光人寿门户',
         'options': {'waitForIdleMs': 3000, 'capture': ['/api/']}},
    )
