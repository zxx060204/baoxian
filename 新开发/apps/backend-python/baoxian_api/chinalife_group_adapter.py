"""中国人寿保险（集团）（chinalife.com.cn）官网适配器。

集团站「公开信息披露 - 基本信息 - 产品基本信息」只有四条链接，分别指向四家子公司：

* 中国人寿保险股份有限公司   e-chinalife.com/xxpl/gsgk/cpjbxx/
* 中国人寿财产保险股份        chinalife-p.com.cn（前端渲染的 publicInfo 单页）
* 中国人寿养老保险股份        clpc.com.cn（养老金产品，非保险条款目录）
* 中国人寿保险（海外）        港澳台/海外业务，境内不适用

其中只有寿险那家提供结构化资料目录，已由 chinalife_adapter 实现（JSON 分页接口，
一次给出条款 / 产品说明 / 费率表 / 现金价值表四类）。集团适配器复用它，并把另外
三家「尚未接入」的事实写进 pageFailures，避免它们被误判成「查过了但没有资料」。
"""

from .chinalife_adapter import ChinaLifeAdapter
from .group_shared import merge_results, result_without_source

GROUP_DISCLOSURE = 'https://www.chinalife.com.cn/chinalife/xxpl/gkxxpl/jbxx/cpjbxx/'

UNCOVERED = (
    ('中国人寿财产保险',
     'https://www.chinalife-p.com.cn/#/publicInfo?component=BaseInfo&level2Nav=ProductBasicInfo',
     '国寿财险产品基本信息是前端渲染单页，数据由浏览器内接口拉取，尚未接入'),
    ('中国人寿养老保险',
     'http://www.clpc.com.cn/chinalifepension/gkxxpl/jbxx/cpjbxx/index.html',
     '国寿养老披露的是养老金产品组合，不是保险条款资料目录，尚未接入'),
)


class ChinaLifeGroupAdapter:
    key = 'chinalife_group'

    def __init__(self, gateway):
        self.gateway = gateway
        self.children = (ChinaLifeAdapter(gateway),)

    async def discover_documents(self, company, products):
        results = []
        for adapter in self.children:
            if not products:
                break
            child = dict(company or {})
            child['officialSiteUrl'] = 'https://www.e-chinalife.com/'
            try:
                results.append(await adapter.discover_documents(child, products))
            except Exception as error:
                results.append(result_without_source(
                    f'国寿集团 · 中国人寿寿险目录读取失败：{error}',
                    'https://www.e-chinalife.com/xxpl/gsgk/cpjbxx/', products))
        merged = merge_results(results, products)
        for label, url, reason in UNCOVERED:
            merged['pageFailures'].append({'url': url, 'message': f'{label}：{reason}'})
        if not merged['searchedPages']:
            merged['pageFailures'].append({'url': GROUP_DISCLOSURE,
                                           'message': '中国人寿集团产品基本信息页未产出任何可比对目录'})
        return merged
