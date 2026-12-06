"""安邦保险集团（anbanggroup.com）官网适配器。

原网址已不再独立运营：请求 anbanggroup.com 会 302 到 djbx.com（大家保险集团），
原安邦的保险业务由大家保险承接。为了不在数据里留下一个「已消失的公司」，
适配器不重复实现抓取，直接委托大家保险适配器，并在结果里补一条说明，
让报告能看出这批产品实际来自承接方。
"""

from .djbx_group_adapter import DjbxGroupAdapter
from .group_shared import merge_results


class AnbangGroupAdapter:
    key = 'anbang_group'

    def __init__(self, gateway):
        self.gateway = gateway
        self.delegate = DjbxGroupAdapter(gateway)

    async def discover_documents(self, company, products):
        merged = merge_results([await self.delegate.discover_documents(company, products)], products)
        merged['pageFailures'].append({
            'url': 'http://www.anbanggroup.com/',
            'message': '安邦保险集团网址已 302 到 djbx.com（大家保险集团），'
                       '原业务由大家保险承接，本次结果来自大家保险适配器',
        })
        return merged
