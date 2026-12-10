"""公司适配器注册表：官网域名 → 官方目录适配器。

一个公司用哪个适配器，只由「法定主体 + 官网域名」决定，不看公司 id、也不看任务参数。
匹配分两轮：

1. 集团站按**精确主机名**登记（``exact_hosts``）。集团站与它下面的寿险、财险、健康险
   子公司常常共用一个父域（www.pingan.com / life.pingan.com / property.pingan.com），
   子公司的目录结构与集团站完全不同，不能被集团适配器整片吃掉；
2. 其余按**后缀域名**登记，同一主机命中多条时取域名最长的那条（property.picc.com
   优先于 picc.com）。

新一代适配器实现 ``official_catalog.CatalogAdapter``（``list_catalogs`` / ``read_page``），
能逐页遍历官网目录；旧一代只实现 ``discover_documents``，由 ``LegacyCatalog`` 包成
scoped 目录。两者对 worker 是同一个入口——``catalog_for`` 按能力自动分流。
"""

from collections.abc import Callable
from dataclasses import dataclass
import re
from urllib.parse import urlsplit

from .aia_adapter import AiaAdapter
from .axa_adapter import IcbcAxaLifeAdapter
from .chinalife_adapter import ChinaLifeAdapter
from .company_adapter import CompanyAdapter
from .company_gateway import CompanyHttpGateway
from .cpic_adapter import CpicLifeAdapter
from .fzgw_adapter import FzgwCatalogAdapter
from .greatlife_adapter import GreatlifeAdapter
from .harbourlife_adapter import HarbourLifeAdapter
from .panda_adapter import PandaLifeAdapter
from .beijinglife_adapter import BeijingLifeAdapter
from .tongfang_adapter import TongfangAdapter
from .xingfu_adapter import XingfuAdapter
from .zhujiang_adapter import ZhujiangAdapter
from .hetai_adapter import HetaiAdapter
from .qianhai_adapter import QianhaiAdapter
from .starrchina_adapter import StarrChinaAdapter
from .sompo_adapter import SompoJapanAdapter
from .capli_adapter import CapliAdapter
from .chinahuanong_adapter import ChinahuanongAdapter
from .fubon_adapter import FubonAdapter
from .gynybx_adapter import GynybxAdapter
from .aaic_adapter import AaicAdapter
from .aig_property_adapter import AigPropertyAdapter
from .sunlifeeverbright_adapter import SunlifeEverbrightAdapter
from .legacy_catalog import LegacyCatalog
from .nci_adapter import NciAdapter
from .official_catalog import CatalogAdapter
from .pa_adapter import PingAnLifeAdapter
from .picc_adapter import PiccLifeCatalogAdapter
from .post_adapter import PostLifeAdapter
from .product_catalog import ProductCatalog
from .sun_adapter import SunLifeAdapter
from .taikang_adapter import TaikangAdapter

# 集团站适配器
from .allianz_group_adapter import AllianzGroupAdapter
from .anbang_group_adapter import AnbangGroupAdapter
from .chinalife_group_adapter import ChinaLifeGroupAdapter
from .chinare_group_adapter import ChinareGroupAdapter
from .cic_group_adapter import CicGroupAdapter
from .cntaiping_group_adapter import CntaipingGroupAdapter
from .cpic_group_adapter import CpicGroupAdapter
from .djbx_group_adapter import DjbxGroupAdapter
from .ehuatai_group_adapter import EhuataiGroupAdapter
from .funde_group_adapter import FundeGroupAdapter
from .picc_group_adapter import PiccGroupAdapter
from .pingan_group_adapter import PinganGroupAdapter
from .sinosig_group_adapter import SinosigGroupAdapter
from .taikang_group_adapter import TaikangGroupAdapter

# 财险子公司适配器
from .axatp_adapter import AxaTianpingPropertyAdapter
from .bpic_adapter import BpicPropertyAdapter
from .cathay_adapter import CathayPropertyAdapter
from .dadi_property_adapter import DadiPropertyAdapter
from .dinghe_adapter import DinghePropertyAdapter
from .dubon_adapter import DubonPropertyAdapter
from .guorenpcic_adapter import GuorenPropertyAdapter
from .hiins_adapter import HiInsChinaAdapter
from .liberty_adapter import LibertyPropertyAdapter
from .msins_adapter import MsInsChinaAdapter
from .picchealth_adapter import PiccHealthAdapter
from .piccproperty_adapter import PiccPropertyAdapter
from .property_diagnostics import (AlltrustPropertyAdapter, AnbangPropertyAdapter,
                                   BocinsPropertyAdapter, ChinalifePropertyAdapter,
                                   CntaipingPropertyAdapter, PinganPropertyAdapter,
                                   SinosigPropertyAdapter, YaicPropertyAdapter)
from .shenergy_property_adapter import ShenergyPropertyAdapter
from .sinosafe_property_adapter import SinosafePropertyAdapter
from .taishan_adapter import TaishanPropertyAdapter
from .zhongan_adapter import ZhonganOnlineAdapter
from .zhufengic_adapter import ZhufengPropertyAdapter
from .zsins_adapter import ZsinsPropertyAdapter

# 寿险子公司适配器
from .abchinalife_adapter import AbcLifeAdapter
from .avivacofco_adapter import AvivaCofcoAdapter
from .bocommlife_adapter import BocommLifeAdapter
from .ccblife_adapter import CcbLifeAdapter
from .cinacmb_adapter import CinacmbAdapter
from .citicprudential_adapter import CiticPrudentialAdapter
from .fundelife_adapter import FundeLifeAdapter
from .generalichina_adapter import GeneraliChinaAdapter
from .manulifesinochem_adapter import ManulifeSinochemAdapter
from .tkcn_adapter import TkCnAdapter
from .tokiomarine_adapter import TokiomarineAdapter
from .swissre_adapter import SwissreAdapter
from .nipponkoa_adapter import NipponkoaAdapter
from .generali_adapter import GeneraliAdapter
from .ejintai_adapter import EjintaiAdapter
from .champion_adapter import ChampionAdapter
from .fundins_adapter import FundinsAdapter
from .beibugulf_adapter import BeibuGulfAdapter
from .changjiang_adapter import ChangjiangAdapter
from .kbfgins_adapter import KbfginsAdapter
from .lloyds_adapter import LloydsAdapter


def domain_matches(host, domain):
    return host == domain or host.endswith('.' + domain)


def official_host(company):
    try:
        site = urlsplit(company.get('officialSiteUrl') or '')
        return site.hostname if site.scheme in ('http', 'https') else None
    except ValueError:
        return None


@dataclass(frozen=True)
class CatalogRegistration:
    """一条登记：法定主体名（可空）、官网域名、适配器工厂。

    ``legal_name`` 用来把同一域名下的不同法人区分开（集团站与子公司共用一个父域时
    必须写）；留空表示「这个域名只有这一家」，只按域名匹配。``exact_hosts`` 打开后
    只认精确主机名，不做后缀匹配。
    """

    legal_name: str
    domains: tuple[str, ...]
    factory: Callable[[CompanyHttpGateway], CatalogAdapter]
    aliases: tuple[str, ...] = ()
    exact_hosts: bool = False
    name_required: bool = False
    key: str = ''


REGISTRATIONS = (
    # --- 逐页遍历官网目录的新一代适配器：登记法定主体，避免同域其它法人误用 ---
    CatalogRegistration('友邦人寿保险有限公司', ('aia.com.cn',), AiaAdapter, key='aia'),
    CatalogRegistration('中国人寿保险股份有限公司', ('e-chinalife.com',), ChinaLifeAdapter, key='chinalife'),
    CatalogRegistration('中国太平洋人寿保险股份有限公司', ('cpic.com.cn',), CpicLifeAdapter, key='cpic'),
    CatalogRegistration('中国人民人寿保险股份有限公司', ('picclife.com',), PiccLifeCatalogAdapter, key='picc'),
    CatalogRegistration('中邮人寿保险股份有限公司', ('chinapost-life.com',), PostLifeAdapter, key='chinapostlife'),
    CatalogRegistration('中国平安人寿保险股份有限公司', ('life.pingan.com',), PingAnLifeAdapter, key='pinganlife'),
    CatalogRegistration('工银安盛人寿保险有限公司', ('icbc-axa.com',), IcbcAxaLifeAdapter, key='icbcaxa'),
    CatalogRegistration('泰康人寿保险有限责任公司', ('taikanglife.com',), TaikangAdapter, key='taikanglife'),
    CatalogRegistration('新华人寿保险股份有限公司', ('newchinalife.com',), NciAdapter, key='newchinalife'),
    CatalogRegistration('阳光人寿保险股份有限公司', ('life.sinosig.com',), SunLifeAdapter, key='sinosiglife'),
    # 长城人寿在售／停售两本目录走 iframe 里的服务端表格（&page=N），附件是行内下拉链接。
    CatalogRegistration('长城人寿保险股份有限公司', ('greatlife.cn',), GreatlifeAdapter, key='greatlife'),
    # 光大永明产品基本信息下分在售／停售两本目录，列表为 ul.bxcp_list_ul，分页在 {module}-{page}.html。
    CatalogRegistration('光大永明人寿保险有限公司', ('sunlife-everbright.com',), SunlifeEverbrightAdapter,
                        key='sunlifeeverbright'),
    # 海港人寿把四类材料各自做成一个栏目（11145–11148），每栏单页列出产品行。
    CatalogRegistration('海港人寿保险股份有限公司', ('harbourlife.com.cn',), HarbourLifeAdapter,
                        key='harbourlife'),
    # 国宝人寿没有披露表格：产品中心按个人／法人两个频道列产品卡片，条款在各自详情页。
    CatalogRegistration('国宝人寿保险股份有限公司', ('panda-assets.com',), PandaLifeAdapter,
                        key='panda'),
    # 同方全球只有产品博览五个分类＋详情页，四类材料官网不放，适配器按缺失报。
    CatalogRegistration('同方全球人寿保险有限公司', ('aegonthtf.com',), TongfangAdapter,
                        key='tongfang'),
    # 北京人寿产品基本信息是一张表：条款／费率／现价／说明四列各自挂下载链接。
    CatalogRegistration('北京人寿保险股份有限公司', ('beijinglife.com.cn',), BeijingLifeAdapter,
                        key='beijinglife'),
    # 幸福人寿产品基本信息是服务端表格（list_25_26_N.html），材料链接在行内下拉盒里。
    CatalogRegistration('幸福人寿保险股份有限公司', ('happyinsurance.com.cn',), XingfuAdapter,
                        key='xingfu'),
    # 珠江人寿目录由前端渲染，数据走 eservice 子域的 aboutAndMessage 接口（type=22）。
    CatalogRegistration('珠江人寿保险股份有限公司', ('prlife.com.cn',), ZhujiangAdapter,
                        key='zhujiang'),
    # 和泰人寿产品目录是 Nuxt 单页，数据走 owmsProxy 的 POST getProductClauseList。
    CatalogRegistration('和泰人寿保险股份有限公司', ('htlic.com',), HetaiAdapter, key='hetai'),
    # 前海人寿整页前端渲染，在售／停售靠点标签切换，必须走渲染通道。
    CatalogRegistration('前海人寿保险股份有限公司', ('foresealife.com',), QianhaiAdapter,
                        key='qianhai'),
    # 史带财险产品披露分成人身险、财产险、停售公告三本，表格体由脚本填，必须渲染后取。
    CatalogRegistration('史带财产保险股份有限公司', ('starrchina.cn',), StarrChinaAdapter,
                        key='starrchina'),
    # 日本财险「商品信息」是一张两列表，右列是条款/说明书等 PDF 串在一起。
    CatalogRegistration('日本财产保险（中国）有限公司', ('sompo-cn.com',), SompoJapanAdapter,
                        key='sompo'),
    # 长安责任产品基本信息十行一页，第 N 页是 /cpjbxx_N，条款地址藏在 showPdf 的第二个参数里。
    CatalogRegistration('长安责任保险股份有限公司', ('capli.com.cn',), CapliAdapter,
                        key='capli'),
    # 华农产品基本信息十二行一页，分页参数 p 是行偏移而不是页码。
    CatalogRegistration('华农财产保险股份有限公司', ('chinahuanong.com.cn',), ChinahuanongAdapter,
                        key='chinahuanong'),
    # 富邦的「产品条款」页把 PDF 文件名放进 productsClause() 里，实际地址是 UIReadFTPFile 跳转。
    CatalogRegistration('富邦财产保险有限公司', ('fubon.com.cn',), FubonAdapter, key='fubon'),
    # 国元农业目录只有两张清单入口，清单详情页挂着 Excel 与几百份条款附件，按子目录展开。
    CatalogRegistration('国元农业保险股份有限公司', ('gynybx.com.cn',), GynybxAdapter,
                        key='gynybx'),
    # 太平洋安信农险整页一次给全，按品种手风琴分组，条款直链集团文件库。
    CatalogRegistration('太平洋安信农业保险股份有限公司', ('aaic.com.cn',), AaicAdapter,
                        key='aaic'),
    # 美亚（AIG 中国）产品基本是一段 AEM 富文本，必须渲染滚到底才出条目，标题常被拆成两个 a。
    CatalogRegistration('美亚财产保险有限公司', ('aig.com.cn',), AigPropertyAdapter,
                        key='aig_property'),
    # 东京海上日动不按产品拆页，整本「产品目录及条款」是一个带日期的 Word 文档。
    CatalogRegistration('东京海上日动火灾保险（中国）有限公司', ('tokiomarine.com.cn',),
                        TokiomarineAdapter, key='tokiomarine'),
    # 瑞再企商把产品拆成在售、停售、停售公告三张表，左列本身即条款或说明书。
    CatalogRegistration('瑞再企商保险有限公司', ('swissrecorporatesolutions.com.cn',),
                        SwissreAdapter, key='swissre'),
    # 日本兴亚目录树整棵内联在脚本变量 jsonData 里，附带被注释掉的旧条目。
    CatalogRegistration('日本兴亚财产保险（中国）有限公司', ('nipponkoa-cn.com',),
                        NipponkoaAdapter, key='nipponkoa'),
    # 中意财险在售/停售两本表，下载链接是站内 PDF 阅读器，file 参数才是真地址。
    CatalogRegistration('中意财产保险有限公司', ('generali.com.cn',), GeneraliAdapter,
                        key='generali'),
    # 锦泰产品目录按一级/二级分类 POST 接口取，一页 10 条，文件地址可由文件 id 直拼。
    CatalogRegistration('锦泰财产保险股份有限公司', ('ejintai.com',), EjintaiAdapter,
                        key='ejintai'),
    # 诚泰 14 个险类各一篇列表页，序号列 rowspan 使 td 数量不定，只能按单元格内容定位。
    CatalogRegistration('诚泰财产保险股份有限公司', ('champion-ic.com',), ChampionAdapter,
                        key='champion'),
    # 富德财险产品目录是一张超长单页，按险类拆成十二张服务端表格，产品状态列直接写在售／停售。
    CatalogRegistration('富德财产保险股份有限公司', ('fundins.com',), FundinsAdapter,
                        key='fundins'),
    # 北部湾财险不逐产品铺开，产品基本信息按险类打包（清单/条款/说明三个整包），列表走 CMS 片段接口。
    CatalogRegistration('北部湾财产保险股份有限公司', ('bgic.com',), BeibuGulfAdapter,
                        key='beibugulf'),
    # 长江财险产品中心只发整包：非车险条款、农险条款各一个 zip，产品风险等级清单一个 pdf。
    CatalogRegistration('长江财产保险股份有限公司', ('cjbx.com.cn',), ChangjiangAdapter,
                        key='changjiang'),
    # 凯本的条款／费率表／说明书全靠三个 POST 接口，直接发 POST 会被拦，
    # 所以走渲染通道：渲染列表页后在同一页面上下文里按官网相对路径请求，把结果回填 DOM。
    CatalogRegistration('凯本财产保险（中国）有限公司', ('kbfgins.com.cn',), KbfginsAdapter,
                        key='kbfgins'),
    # 劳合社中国是 Angular SPA，正文在 /Data/BaseInfo 的 JSON 里，产品按险种小标题聚行。
    CatalogRegistration('劳合社保险（中国）有限公司', ('lloyds.com.cn',), LloydsAdapter,
                        key='lloyds'),
    # 富泽与君康共用同一个前端（脚本字节一致、路径与标签相同），一套核心按主体登记域名；
    # 站的目录只能由页面脚本带签名请求回来，所以适配器走浏览器渲染 + 读接口响应。
    # 附件地址在站点的静态资源前缀下（各主体前缀不同），要单独登记，不能按站点根拼。
    CatalogRegistration('富泽人寿保险股份有限公司', ('fzlife.com',),
                        lambda gateway: FzgwCatalogAdapter(gateway, 'https://www.fzlife.com',
                                                          'https://www.fzlife.com/fzgwimage/'),
                        key='fzgw_fuzhe'),
    CatalogRegistration('君康人寿保险股份有限公司', ('jklife.com',),
                        lambda gateway: FzgwCatalogAdapter(gateway, 'https://www.jklife.com',
                                                          'https://www.jklife.com/jkgwimage/'),
                        key='fzgw_junkang'),

    # --- 集团站：只认精确主机名，子公司挂在同一父域下也不会被整片吃掉 ---
    CatalogRegistration('中国人民保险集团股份有限公司', ('picc.com', 'picc.com.cn', 'www.picc.com', 'www.picc.com.cn'), PiccGroupAdapter, exact_hosts=True, key='picc_group'),
    CatalogRegistration('中国人寿保险（集团）公司', ('chinalife.com.cn', 'www.chinalife.com.cn'), ChinaLifeGroupAdapter, exact_hosts=True, key='chinalife_group'),
    CatalogRegistration('中国太平保险集团有限责任公司', ('cntaiping.com', 'www.cntaiping.com'), CntaipingGroupAdapter, exact_hosts=True, key='cntaiping_group'),
    CatalogRegistration('中国再保险（集团）股份有限公司', ('chinare.com.cn', 'www.chinare.com.cn'), ChinareGroupAdapter, exact_hosts=True, key='chinare_group'),
    CatalogRegistration('中国平安保险（集团）股份有限公司', ('group.pingan.com', 'pingan.com', 'www.pingan.com'), PinganGroupAdapter, exact_hosts=True, key='pingan_group'),
    CatalogRegistration('中国太平洋保险（集团）股份有限公司', ('cpic.com.cn', 'www.cpic.com.cn'), CpicGroupAdapter, exact_hosts=True, key='cpic_group'),
    CatalogRegistration('中华联合保险集团股份有限公司', ('cic.cn', 'www.cic.cn'), CicGroupAdapter, exact_hosts=True, key='cic_group'),
    CatalogRegistration('阳光保险集团股份有限公司', ('sinosig.com', 'www.sinosig.com'), SinosigGroupAdapter, exact_hosts=True, key='sinosig_group'),
    # 阳光财险的官网填的就是集团站 www.sinosig.com，主机名分不出是哪一家，只能借公司名：
    # 登记在同一条主机上，且必须公司名对得上才算命中。
    CatalogRegistration('阳光财产保险股份有限公司', ('sinosig.com', 'www.sinosig.com'), SinosigPropertyAdapter, exact_hosts=True, name_required=True, key='sinosig_property'),
    CatalogRegistration('华泰保险集团股份有限公司', ('ehuatai.com', 'www.ehuatai.com'), EhuataiGroupAdapter, exact_hosts=True, key='ehuatai_group'),
    # 华泰财险的官网也填集团站 www.ehuatai.com（产品目录在 pc.ehuatai.com），
    # 库里的公司名是「华泰财产保险（目录全量）」，只能借公司名与集团区分。
    CatalogRegistration('华泰财产保险股份有限公司', ('ehuatai.com', 'www.ehuatai.com'), EhuataiGroupAdapter, aliases=('华泰财产保险',), exact_hosts=True, name_required=True, key='ehuatai_group'),
    CatalogRegistration('安邦保险集团股份有限公司', ('anbanggroup.com', 'www.anbanggroup.com'), AnbangGroupAdapter, exact_hosts=True, key='anbang_group'),
    CatalogRegistration('富德保险控股股份有限公司', ('funde-ins.com', 'www.funde-ins.com'), FundeGroupAdapter, exact_hosts=True, key='funde_group'),
    CatalogRegistration('泰康保险集团股份有限公司', ('taikang.com', 'www.taikang.com'), TaikangGroupAdapter, exact_hosts=True, key='taikang_group'),
    CatalogRegistration('大家保险集团有限责任公司', ('djbx.com', 'www.djbx.com'), DjbxGroupAdapter, exact_hosts=True, key='djbx_group'),
    CatalogRegistration('安联（中国）保险控股有限公司', ('allianzholding.cn', 'www.allianzholding.cn'), AllianzGroupAdapter, exact_hosts=True, key='allianz_group'),

    # --- 子公司：后缀域名；同一父域下的单体站按更长的域名优先匹配 ---
    CatalogRegistration('', ('property.picc.com', 'property.picc.com.cn'), PiccPropertyAdapter, key='piccproperty'),
    CatalogRegistration('', ('picchealth.com',), PiccHealthAdapter, key='picchealth'),
    CatalogRegistration('', ('property.cic.cn',), CicGroupAdapter, key='cic_group'),
    CatalogRegistration('', ('pc.ehuatai.com',), EhuataiGroupAdapter, key='ehuatai_group'),
    CatalogRegistration('', ('chinalife-p.com.cn',), ChinalifePropertyAdapter, key='chinalifep_property'),
    CatalogRegistration('', ('property.pingan.com',), PinganPropertyAdapter, key='pingan_property'),
    CatalogRegistration('', ('caixian.cntaiping.com',), CntaipingPropertyAdapter, key='cntaiping_property'),
    CatalogRegistration('', ('property.sinosig.com',), SinosigPropertyAdapter, key='sinosig_property'),
    CatalogRegistration('', ('ccic-net.com.cn',), DadiPropertyAdapter, key='dadi_property'),
    CatalogRegistration('', ('sinosafe.com.cn',), SinosafePropertyAdapter, key='sinosafe_property'),
    CatalogRegistration('', ('95505.com.cn',), ShenergyPropertyAdapter, key='shenergy_property'),
    CatalogRegistration('', ('yaic.com.cn',), YaicPropertyAdapter, key='yaic_property'),
    CatalogRegistration('', ('zhongan.com',), ZhonganOnlineAdapter, key='zhongan'),
    CatalogRegistration('', ('zsins.com',), ZsinsPropertyAdapter, key='zsins'),
    CatalogRegistration('', ('dbic.com.cn',), DubonPropertyAdapter, key='dubon'),
    CatalogRegistration('', ('cathay-ins.com.cn',), CathayPropertyAdapter, key='cathay'),
    CatalogRegistration('', ('hi-ins.com.cn',), HiInsChinaAdapter, key='hiins'),
    CatalogRegistration('', ('libertymutual.com.cn',), LibertyPropertyAdapter, key='liberty'),
    CatalogRegistration('', ('zhufengic.com',), ZhufengPropertyAdapter, key='zhufengic'),
    CatalogRegistration('', ('ms-ins.com.cn',), MsInsChinaAdapter, key='msins'),
    CatalogRegistration('', ('guorenpcic.com',), GuorenPropertyAdapter, key='guorenpcic'),
    CatalogRegistration('', ('bpic.com.cn',), BpicPropertyAdapter, key='bpic'),
    CatalogRegistration('', ('edhic.com',), DinghePropertyAdapter, key='dinghe_property'),
    CatalogRegistration('', ('taishanpic.com', 'taishanpic.com.cn'), TaishanPropertyAdapter, key='taishan_property'),
    CatalogRegistration('', ('alltrust.com.cn',), AlltrustPropertyAdapter, key='alltrust_property'),
    CatalogRegistration('', ('axa.cn',), AxaTianpingPropertyAdapter, key='axatp'),
    CatalogRegistration('', ('ab-insurance.com',), AnbangPropertyAdapter, key='anbang_property'),
    # 中银保险挂在中行主站路径下（/bocins/），只能按主机识别；该主机不会作为
    # 其它保险主体的官网出现，所以按后缀登记不会误伤。
    CatalogRegistration('', ('bankofchina.com',), BocinsPropertyAdapter, key='bocins_property'),
    CatalogRegistration('', ('ccb-life.com.cn',), CcbLifeAdapter, key='ccblife'),
    CatalogRegistration('', ('cignacmb.com',), CinacmbAdapter, key='cinacmb'),
    CatalogRegistration('', ('tk.cn',), TkCnAdapter, key='tkcn'),
    CatalogRegistration('', ('aviva-cofco.com.cn',), AvivaCofcoAdapter, key='avivacofco'),
    CatalogRegistration('', ('generalichina.com',), GeneraliChinaAdapter, key='generalichina'),
    CatalogRegistration('', ('sino-life.com',), FundeLifeAdapter, key='fundelife'),
    CatalogRegistration('', ('manulife-sinochem.com',), ManulifeSinochemAdapter, key='manulifesinochem'),
    CatalogRegistration('', ('citic-prudential.com.cn',), CiticPrudentialAdapter, key='citicprudential'),
    CatalogRegistration('', ('abchinalife.com',), AbcLifeAdapter, key='abchinalife'),
    CatalogRegistration('', ('bocommlife.com',), BocommLifeAdapter, key='bocommlife'),
)

# 公司名在不同表里写法不一（「中国人民财产保险」/「…股份有限公司」/「…（规模验证）」），
# 比对前去掉括号备注与公司后缀，只留主体名。
BRACKETS = re.compile(r'[（(][^）)]*[）)]')
COMPANY_SUFFIXES = ('股份有限公司', '有限责任公司', '有限公司', '公司')


def _name_core(name):
    text = BRACKETS.sub('', name or '')
    text = re.sub(r'\s+', '', text)
    for suffix in COMPANY_SUFFIXES:
        if text.endswith(suffix):
            return text[:-len(suffix)]
    return text


def _name_matches(registration, company_name):
    """宽松匹配：去掉括号备注与公司后缀后比主体名。

    库里的公司名常常是简称（「中国人民财产保险」）或带业务备注（「华泰保险集团（规模验证）」），
    严格全等比会漏掉这些行。但两个字的简称（「平安」「国寿」）歧义太大——同一个集团下
    好几家法人都能对上——所以短名只认全等。
    """
    if not registration.legal_name:
        return True
    name = _name_core(company_name)
    if not name:
        return True
    fuzzy = len(name) >= 6
    for label in (registration.legal_name, *registration.aliases):
        core = _name_core(label)
        if not core:
            continue
        if core == name or (fuzzy and (core in name or name in core)):
            return True
    return False


def _name_is_exactly(registration, company_name):
    """严格匹配：括号里的「集团」也算主体名的一部分，用来把集团站与同名子公司分开。"""
    if not registration.legal_name:
        return True
    name = re.sub(r'\s+', '', company_name or '')
    if not name:
        return True
    for label in (registration.legal_name, *registration.aliases):
        label = re.sub(r'\s+', '', label)
        if label and (label == name or label in name or name in label):
            return True
    return False


class CompanyRegistry:
    key = 'company-registry'

    def __init__(self, gateway, registrations=None):
        self.gateway = gateway
        self.registrations = REGISTRATIONS if registrations is None else tuple(registrations)
        self.fallback = CompanyAdapter('company-official-site', gateway)

    def registration_for(self, company):
        host = official_host(company)
        if not host:
            return None
        name = company.get('name')
        # 1. 集团站：主机名精确 + 主体名严格一致（「（集团）」也是名字的一部分）。
        for registration in self.registrations:
            if not (registration.exact_hosts and host in registration.domains):
                continue
            if registration.name_required and (not name or not _name_is_exactly(registration, name)):
                continue
            if _name_is_exactly(registration, name):
                return registration
        # 2. 子公司：后缀域名，命中最长的那条；域名相同时主体名必须对得上。
        best, best_length = None, -1
        for registration in self.registrations:
            if registration.exact_hosts or not _name_matches(registration, name):
                continue
            for domain in registration.domains:
                if domain_matches(host, domain) and len(domain) > best_length:
                    best, best_length = registration, len(domain)
        if best is not None:
            return best
        # 3. 集团站兜底：主体名写法对不上（简称、别名）也还是这家集团的站，
        #    总比落到通用适配器去扫全站强；但同一主机登记了多家的（阳光集团/财险），
        #    仍然按名字粗筛，免得把财险的站交给集团适配器。
        for registration in self.registrations:
            if (registration.exact_hosts and not registration.name_required
                    and host in registration.domains and _name_matches(registration, name)):
                return registration
        return None

    def adapter_key(self, company):
        """命中的适配器键；没有登记返回 None。用于日志与运营排查，不参与路由。"""
        registration = self.registration_for(company)
        return registration.key or None if registration is not None else None

    def catalog_for(self, company, products):
        registration = self.registration_for(company)
        if registration is None:
            return self.fallback.for_company(company, products)
        adapter = registration.factory(self.gateway)
        if hasattr(type(adapter), 'list_catalogs'):
            return adapter
        return LegacyCatalog(adapter, company, products)

    async def discover_documents(self, company, products, *, writable_ids=None):
        return await ProductCatalog(self, company, products).resolve(writable_ids=writable_ids)
