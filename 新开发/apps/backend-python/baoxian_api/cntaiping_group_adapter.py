"""中国太平保险集团（cntaiping.com）官网适配器。

太平的「公开信息披露 - 产品基本信息」实际挂在子公司站：
* 太平人寿 life.cntaiping.com/info-zstscp/（在售 / 停售产品及变更信息，
  每个产品给出条款、费率表、现金价值全表、产品说明书四份 PDF）
* 太平财险 caixian.cntaiping.com/info-hlwbxcpxx（互联网保险产品信息）

这两处整站前置了瑞数（Riversafe）JS 挑战。实测结论比「需浏览器」更进一步：

* 纯 HTTP 直接请求返回 HTTP 412，响应是 $_ts 挑战脚本；
* 用真实 Chromium 渲染（headless 与完整内核都试过、先访问根域再进子页也试过）
  仍然被拒——返回 HTTP 400、响应体为空，只拿到 YZyi8ddheCfCS / SF_cookie_* 三个
  半成品 cookie，拿不到通行凭证。

所以这里保留渲染通道（万一站点放开或校验策略变化，适配器能自己恢复），但当前
运行结果会是「渲染失败：HTTP 400」，失败原因写进报告，而不是静默返回空。
"""

from .rendered_catalog import RenderedCatalogAdapter


class CntaipingGroupAdapter(RenderedCatalogAdapter):
    key = 'cntaiping_group'
    site_name = '中国太平'
    pages = (
        {'url': 'https://life.cntaiping.com/info-zstscp/',
         'label': '太平人寿产品目录',
         'options': {'waitForIdleMs': 3000, 'scrollToBottom': True}},
        {'url': 'https://caixian.cntaiping.com/info-hlwbxcpxx',
         'label': '太平财险互联网保险产品',
         'options': {'waitForIdleMs': 3000, 'scrollToBottom': True}},
    )
