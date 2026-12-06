"""中国人民保险集团（picc.com）官网适配器。

集团站的产品信息栏目只是把读者分到三家子公司：人保寿险、人保健康、人保财险。
三家的资料目录各有各的形态（寿险是静态分页 + onclick 摊开四类资料，健康是
contentList.json 一次给全，财险是 POST JSON + 内联 HTML 正文），已经分别实现了
picc_adapter / picchealth_adapter / piccproperty_adapter。

集团适配器的职责只是「同一批产品，依次问三家子公司，合并结果」：产品清单是集团
层面的，具体资料归属由各子公司目录自己决定。合并时按 (下载地址, 类型, 产品集合)
去重，避免同一份共用条款被重复入库。
"""

from .group_shared import merge_results, result_without_source
from .picc_life_html_adapter import PiccAdapter
from .picchealth_adapter import PiccHealthAdapter
from .piccproperty_adapter import PiccPropertyAdapter


class PiccGroupAdapter:
    key = 'picc_group'

    def __init__(self, gateway):
        self.gateway = gateway
        # 顺序即优先级：寿险与健康先跑，财险最后补齐。
        self.children = (
            ('人保寿险', PiccAdapter(gateway), 'https://www.picclife.com/'),
            ('人保健康', PiccHealthAdapter(gateway), 'https://www.picchealth.com/'),
            ('人保财险', PiccPropertyAdapter(gateway), 'https://property.picc.com/'),
        )

    async def discover_documents(self, company, products):
        results = []
        for label, adapter, site in self.children:
            if not products:
                break
            child = dict(company or {})
            child['officialSiteUrl'] = site
            try:
                results.append(await adapter.discover_documents(child, products))
            except Exception as error:
                results.append(result_without_source(
                    f'人保集团 · {label} 目录读取失败：{error}', site, products))
        return merge_results(results, products)
