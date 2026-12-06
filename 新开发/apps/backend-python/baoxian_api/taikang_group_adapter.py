"""泰康保险集团（taikang.com）官网适配器。

taikang.com 是 Nuxt 3 单页应用：HTML 只有 _nuxt 入口脚本与挂载点，公开信息披露在
/disclosure 路由下，内容由浏览器内的 /api 网关二次请求（脚本里有 /api/auth/sig
这类签名接口）。

现在走渲染通道：/disclosure 能真实渲染出「公开信息披露」栏目（含三个时间段的栏目卡）。
实测这一步只到栏目层级——栏目卡是 JS 点击态（页面里几乎没有 <a href>），点进去才是
条款列表，列表本身由签名接口分页返回。适配器据此如实报告「已渲染到栏目层级、未出现
条款文件」，而不是笼统写「需浏览器渲染」。
"""

from .rendered_catalog import RenderedCatalogAdapter


class TaikangGroupAdapter(RenderedCatalogAdapter):
    key = 'taikang_group'
    site_name = '泰康保险'
    pages = (
        {'url': 'https://www.taikang.com/disclosure',
         'label': '公开信息披露',
         'options': {'waitForIdleMs': 3000, 'scrollToBottom': True,
                     'capture': ['/api/']}},
        {'url': 'https://www.taikanglife.com/',
         'label': '泰康人寿门户',
         'options': {'waitForIdleMs': 2500, 'scrollToBottom': True,
                     'capture': ['/api/']}},
    )
