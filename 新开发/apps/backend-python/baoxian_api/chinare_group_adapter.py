"""中国再保险（集团）（chinare.com.cn）官网适配器。

中再集团是再保险公司，客户是直保公司，不面向个人销售保单，因此官网「公开信息
披露 - 产品基本信息」只发布再保合约与分保安排的说明性公告，没有条款 / 费率表 /
现金价值的单品文件目录。也就是说：这家公司不存在本项目意义上的「个人保险产品
资料」，而不是抓不到。

适配器据此明确返回「无可抓取产品资料」，并把入口地址写进报告，便于运营复核。
若后续接入直保子公司（中再产险、中再寿险、大地保险），应另写子公司适配器。
"""

from .group_shared import result_without_source

GROUP_DISCLOSURE = 'https://www.chinare.com.cn/zhzjt/xxplzl/jbxx15/615994/index.html'
REASON = ('再保险集团不面向个人销售保单，产品基本信息栏目只发布再保合约说明，'
          '没有条款 / 费率表 / 现金价值类单品文件；如需直保产品请接入中再产险、'
          '中再寿险或大地保险的目录')


class ChinareGroupAdapter:
    key = 'chinare_group'

    def __init__(self, gateway):
        self.gateway = gateway

    async def discover_documents(self, company, products):
        return result_without_source(f'中再集团：{REASON}', GROUP_DISCLOSURE, products)
