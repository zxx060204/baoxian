"""财险公司官网里「当前抓不到条款」的那一批适配器。

2026-11-29 逐站实测（纯 HTTP + Playwright 渲染两轮），这八家的障碍都在站点一侧，
不是请求姿势问题。共同点是：产品信息栏目存在，但要么没有文件、要么文件不是按产品
拆分的单份 PDF、要么列表必须靠页内交互逐级点开。适配器不假装成功：一律把产品标成
「本轮未搜索」，并把具体障碍写进 pageFailures，好让运营在报告里直接看到该补什么。

各家实测结论（写进 reason，便于报告里逐条对账）：

- 国寿财险 www.chinalife-p.com.cn：Vue SPA + `/ng_dynamic_defend`（瑞数）双重保护。
  产品基本信息页渲染后能读到 17 个险类，但列表是 POST /eportal/site/homePage/page/
  navContentList {"navId": 69, "pageNum": 1, "pageSize": 100} 逐险类返回；
  该接口纯 HTTP 一律返回 NS Loading 挑战页，必须在浏览器态下带着 cookie 调用。
- 平安产险 property.pingan.com：「产品基本信息」与「产险条款」两页都只有一段说明，
  把用户导向行业协会查询平台（cxcx.iachina.cn）与金融产品查询平台（jrcpcx.cn），
  官网自己没有条款目录；真正的条款挂在商城 SKU 页
  （baoxian.pingan.com/pa18shopnst/nstShop/index.html#/productInfo/<商品编码>），
  缺「商品编码 ↔ 产品名」对应表。
- 太平财险 caixian.cntaiping.com：瑞数动态防护，根路径与产品目录一律 HTTP 400，
  响应体只有 `$_ts` 脚本；headless 与完整内核、先访问根域再进子页都拿不到完整 cookie。
- 阳光财险 property.sinosig.com：域名已不解析（ERR_NAME_NOT_RESOLVED），
  集团站 www.sinosig.com 是 Vue 挂载壳，财险子站在自己的 hash 路由里，
  没有可直接请求的产品目录地址。
- 永安财险 www.yaic.com.cn：「产品基本信息」(/news/show?cid=28&id=3861) 只挂三个文件：
  产品目录 .xlsx + 条款 .zip（地方性）+ 条款 .zip（全国性）。入库通道只收 %PDF，
  整包解压也不在发现层职责内。
- 永诚财险 www.alltrust.com.cn：「保险条款查询」是一个检索表单（按产品名模糊查询），
  无全量目录；接口 /gateway/news/queryNewsDetail 返回的是加密串，未查询时列表恒为
  「暂无数据 共 0 页」。
- 中银保险 www.bankofchina.com/bocins/：只有「保险目录条款」(/cusser/cs4/)，
  按险类汇编成 20 份大 PDF（企业财产险类、家庭财产险类……），一份文件覆盖整个险类，
  无法对齐到单个产品。
- 安邦财险 www.ab-insurance.com：站点还活着（只有 http 可用，https 证书主机名不匹配），
  产品信息按 13 个险类分页，但条款全是 2015 年的 .doc（/docs/2015xxxx.doc），
  入库通道只收 PDF。
"""

from .group_shared import UnsupportedSiteAdapter


class ChinalifePropertyAdapter(UnsupportedSiteAdapter):
    """国寿财险：Vue SPA + 瑞数，产品目录接口需浏览器态。"""

    key = 'chinalifep_property'
    site_name = '国寿财险'
    entry_url = 'https://www.chinalife-p.com.cn/'
    reason = ('国寿财险官网为 Vue SPA，接口 /eportal/site/homePage/page/navContentList '
              '受瑞数（/ng_dynamic_defend）保护，纯 HTTP 返回 NS Loading 挑战页；'
              '产品基本信息需按 17 个险类的 navId 逐个在浏览器态下取，尚未接入')


class PinganPropertyAdapter(UnsupportedSiteAdapter):
    """平安产险：官网不托管条款目录，只给协会查询链接。"""

    key = 'pingan_property'
    site_name = '平安产险'
    entry_url = 'https://property.pingan.com/gongkaixinxipilu/baoxianchanpinmulujitiaokuan.shtml'
    reason = ('平安产险「产品基本信息」「产险条款」两页都只有说明文字，把用户导向行业协会'
              '（cxcx.iachina.cn）与金融产品查询平台（jrcpcx.cn），官网无条款目录；'
              '条款挂在商城 SKU 页，缺「商品编码 ↔ 产品名」对应表')


class CntaipingPropertyAdapter(UnsupportedSiteAdapter):
    """太平财险：瑞数动态防护，HTTP 400。"""

    key = 'cntaiping_property'
    site_name = '太平财险'
    entry_url = 'https://caixian.cntaiping.com/'
    reason = ('太平财险站点启用瑞数动态防护（Riversafe）：根路径与产品目录页均返回 HTTP 400，'
              '响应体只有 $_ts 挑战脚本，浏览器渲染也拿不到完整 cookie')


class SinosigPropertyAdapter(UnsupportedSiteAdapter):
    """阳光财险：子站域名不解析，集团站为前端挂载壳。"""

    key = 'sinosig_property'
    site_name = '阳光财险'
    entry_url = 'https://www.sinosig.com/'
    reason = ('阳光财险独立域名 property.sinosig.com 已不解析（ERR_NAME_NOT_RESOLVED）；'
              '集团站是 Vue 挂载壳，财险子站走自己的 hash 路由，没有可直接请求的产品目录地址')


class YaicPropertyAdapter(UnsupportedSiteAdapter):
    """永安财险：只提供 xlsx 目录 + 两个 zip 条款包。"""

    key = 'yaic_property'
    site_name = '永安财险'
    entry_url = 'https://www.yaic.com.cn/news/show?cid=28&id=3861'
    reason = ('永安财险「产品基本信息」只挂三个文件：产品目录 .xlsx、条款 .zip（地方性）、'
              '条款 .zip（全国性），没有按产品拆分的单份 PDF，入库通道只收 PDF')


class AlltrustPropertyAdapter(UnsupportedSiteAdapter):
    """永诚财险：条款查询是检索表单，无全量目录。"""

    key = 'alltrust_property'
    site_name = '永诚财险'
    entry_url = 'https://www.alltrust.com.cn/service-centre/insurance-clauses-search'
    reason = ('永诚财险「保险条款查询」是按产品名模糊检索的表单，未输入时列表恒为「暂无数据 共 0 页」；'
              '网关接口 /gateway/news/ 返回加密串，没有可整批拉取的产品目录')


class BocinsPropertyAdapter(UnsupportedSiteAdapter):
    """中银保险：条款按险类汇编，一份 PDF 覆盖整类。"""

    key = 'bocins_property'
    site_name = '中银保险'
    entry_url = 'https://www.bankofchina.com/bocins/cusser/cs4/'
    reason = ('中银保险只有「保险目录条款」栏目，按险类汇编成 20 份大 PDF'
              '（企业财产险类、家庭财产险类……），一份文件覆盖整个险类，无法对齐到单个产品')


class AnbangPropertyAdapter(UnsupportedSiteAdapter):
    """安邦财险：站点仍在线，但条款是 2015 年的 .doc。"""

    key = 'anbang_property'
    site_name = '安邦财险'
    entry_url = 'http://www.ab-insurance.com/'
    reason = ('安邦财险站点仍在线（仅 http 可用，https 证书主机名不匹配），产品信息按 13 个险类'
              '分页，但条款全部是 2015 年的 .doc（/docs/2015xxxxxx.doc），入库通道只收 PDF')
