"""富德保险控股（funde-ins.com）官网适配器。

富德保险控股是控股平台，「信息公开披露」栏目（/publicinfo/）只披露公司概况、
股东股权、偿付能力等治理信息，旗下没有把产品条款挂在集团站上。个人险产品由
富德生命人寿（sino-life.com）披露。

适配器据实返回「集团站无产品资料」，并把富德生命人寿的入口写进报告，供后续
单独接入其产品信息披露目录。
"""

from .group_shared import result_without_source

GROUP_DISCLOSURE = 'http://www.funde-ins.com/publicinfo/'
LIFE_SITE = 'https://www.sino-life.com/'
REASON = ('富德保险控股「信息公开披露」只含公司概况与股东信息，没有产品条款目录；'
          '个人险产品由富德生命人寿披露，需另接 ' + LIFE_SITE)


class FundeGroupAdapter:
    key = 'funde_group'

    def __init__(self, gateway):
        self.gateway = gateway

    async def discover_documents(self, company, products):
        return result_without_source(f'富德保险控股：{REASON}', GROUP_DISCLOSURE, products)
