"""安联（中国）保险控股（allianzholding.cn）官网适配器。

该站是 Vite 单页应用：任何路径都返回同一份挂载壳，披露内容由 /assets/index-*.js
在浏览器里渲染后调用 /dev-api/openapi/azFile/list 取回。渲染之后目录是真能看到的，
所以这里走渲染通道：

* 产品信息      /informationDisclosure/AZ0100108
* 互联网保险    /informationDisclosure/AZ0100107（网上销售平台地址）

实测这两个栏目渲染后都是「暂无内容」——安联（中国）是控股主体，条款类材料由持牌子
公司在各自渠道披露，控股站不托管。适配器不臆造数据：页面没有文件链接时把「已渲染但
没有条款文件」写进报告，等官网补齐栏目即可自动接入。

（接口带 appid / timestamp / sign 三个头，sign 由前端 JS 计算；渲染通道不需要复刻
这套签名，这也是这里走浏览器而不是直连接口的原因。）
"""

from .rendered_catalog import RenderedCatalogAdapter


class AllianzGroupAdapter(RenderedCatalogAdapter):
    key = 'allianz_group'
    site_name = '安联（中国）保险控股'
    pages = (
        {'url': 'https://www.allianzholding.cn/informationDisclosure/AZ0100108',
         'label': '产品信息',
         'options': {'waitForIdleMs': 2500}},
        {'url': 'https://www.allianzholding.cn/informationDisclosure/AZ0100107',
         'label': '互联网保险',
         'options': {'waitForIdleMs': 2500}},
    )
