"""中国保险行业协会「保险产品信息库」目录适配器（tiaokuan.iachina.cn）。

协会备案库是全行业统一的法定产品备案查询入口，覆盖人身险、财产险等各险种。
本适配器把它接成 ``official_catalog.CatalogAdapter``，复用 ``CatalogReader`` 的
分页遍历、末页终止、完整度校验与入库流程，并与各家官网适配器做交叉核对。

两个维度筛选：
- 按「保险类别」：``list_catalogs()`` 按协会现成的险种分类（人寿/年金/健康/意外/委托管理）
  拆成多个 ``CatalogEntry``，``entry.key`` 就是分类 code（如 ``PubNewProdTypeCode_00``）。
- 按「公司」：``read_page`` 通过 ``CatalogQuery.keyword`` 传公司法定全称，走协会接口的
  ``inscomname`` 精确筛选（server 侧，``supports_keyword=True``）。

只抓在售：``salestatus='01'``（协会在售编码），停售/停用不纳入。
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from .association import AssociationGateway, AssociationGatewayError
from .official_catalog import (
    CatalogEntry,
    CatalogFailure,
    CatalogPage,
    CatalogQuery,
    CatalogRow,
    CatalogSource,
    RowRef,
)

# 协会在售编码。停售='02'、停用='03' 不抓。
SALES_ON_SALE = '01'

_STATUS_MAP = {
    '在售': 'on_sale',
    '停售': 'off_sale',
    '停用': 'disabled',
}


class AssociationCatalogAdapter:
    """把协会备案库的产品目录暴露成标准 CatalogAdapter。

    一个 adapter 实例对应一个协会网关；不同险种分类通过 ``list_catalogs`` 拆成
    多个 ``CatalogEntry``，公司筛选走 ``keyword``（server 侧 ``inscomname``）。
    """

    def __init__(self, gateway: AssociationGateway, *, page_size: int = 20,
                 only_on_sale: bool = True, interval_seconds: float = 1.5,
                 max_retries: int = 6, rate_limit_backoff: float = 30.0):
        self.gateway = gateway
        self.page_size = page_size
        self.only_on_sale = only_on_sale
        self.interval_seconds = interval_seconds
        self.max_retries = max_retries
        self.rate_limit_backoff = rate_limit_backoff
        self._last_request_at: float | None = None
        self._throttle_lock = asyncio.Lock()

    async def _throttle(self):
        """保证请求之间至少间隔 interval_seconds，降低触发协会限流的概率。"""
        if self.interval_seconds <= 0:
            return
        async with self._throttle_lock:
            now = asyncio.get_event_loop().time()
            if self._last_request_at is not None:
                wait = self.interval_seconds - (now - self._last_request_at)
                if wait > 0:
                    await asyncio.sleep(wait)
            self._last_request_at = asyncio.get_event_loop().time()

    # 协会险种分类（code → 名称），与协会接口 syscodeEntity/queryCodeType 一致。
    # 固定写死 5 类，避免 list_catalogs 同步协议依赖异步分类接口。
    CATEGORY_CODES: tuple[tuple[str, str], ...] = (
        ('PubNewProdTypeCode_00', '人寿保险'),
        ('PubNewProdTypeCode_01', '年金保险'),
        ('PubNewProdTypeCode_02', '健康保险'),
        ('PubNewProdTypeCode_03', '意外伤害保险'),
        ('PubNewProdTypeCode_04', '委托管理业务'),
    )

    def list_catalogs(self) -> tuple[CatalogEntry, ...]:
        entries: list[CatalogEntry] = []
        # 按现成险种分类拆分目录
        for code, label in self.CATEGORY_CODES:
            entries.append(CatalogEntry(
                key=code,
                label=label,
                url=self.gateway.site_url,
                first_cursor=1,
                supports_keyword=True,
                sales_status='on_sale',
                params={'category': code, 'salestatus': SALES_ON_SALE},
            ))
        return tuple(entries)

    async def read_page(self, query: CatalogQuery) -> CatalogPage:
        entry = query.entry
        category = entry.params.get('category') if entry.params else None
        salestatus = (entry.params.get('salestatus') if entry.params else None) or (
            SALES_ON_SALE if self.only_on_sale else None)
        company = (query.keyword or '').strip() or None

        page = int(query.cursor) if query.cursor is not None else 1
        source = None
        last_error: Exception | None = None
        for attempt in range(self.max_retries):
            await self._throttle()
            try:
                source = await self.gateway.list_product_page(
                    category or 'PubNewProdTypeCode_00',
                    page,
                    query.page_size or self.page_size,
                    salestatus=salestatus,
                    company=company,
                )
                break
            except AssociationGatewayError as error:
                if error.kind != 'rate_limited':
                    return CatalogPage(
                        CatalogSource(query.entry.url),
                        failures=(CatalogFailure('request_error', str(error)),),
                    )
                last_error = error
                # 限流惩罚冷却较长，用固定长退避而非短指数退避。
                await asyncio.sleep(self.rate_limit_backoff)
            except Exception as error:  # noqa: BLE001
                return CatalogPage(
                    CatalogSource(query.entry.url),
                    failures=(CatalogFailure('request_error', str(error)),),
                )
        if source is None:
            return CatalogPage(
                CatalogSource(query.entry.url),
                failures=(CatalogFailure('request_error', f'协会接口限流重试 {self.max_retries} 次仍失败：{last_error}'),),
            )

        fetched_at = datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
        rows: list[CatalogRow] = []
        for idx, record in enumerate(source['records']):
            row_key = record.get('recordId') or f"{record['companyName']}|{record['productName']}"
            ref = RowRef(catalog_key=entry.key, row_key=row_key, version_key=fetched_at)
            rows.append(CatalogRow(
                ref=ref,
                name=record['productName'],
                source=CatalogSource(source['sourceUrl']),
                version_status='current',
                version_evidence={'companyName': record['companyName']},
                row_index=idx,
                receipt_key=record.get('recordId'),
                sales_status=_STATUS_MAP.get((record.get('salesStatusRaw') or '').strip(), 'unknown'),
                raw=record,
            ))

        total = int(source['total'])
        next_cursor = page + 1 if page * (query.page_size or self.page_size) < total else None
        reported_pages = -(-total // (query.page_size or self.page_size)) if total else 0

        return CatalogPage(
            source=CatalogSource(source['sourceUrl'], snapshot_kind='api_response'),
            rows=tuple(rows),
            next_cursor=next_cursor,
            reported_total=total,
            reported_pages=reported_pages,
            observed_count=len(rows),
            observed_cursor=page,
            requested_url=source['sourceUrl'],
        )


def build_association_catalog_adapter(client, *, page_size: int = 20,
                                      only_on_sale: bool = True,
                                      interval_seconds: float = 0.8,
                                      max_retries: int = 5) -> AssociationCatalogAdapter:
    """用 httpx client 构造协会目录适配器。"""
    gateway = AssociationGateway(client)
    return AssociationCatalogAdapter(gateway, page_size=page_size, only_on_sale=only_on_sale,
                                     interval_seconds=interval_seconds, max_retries=max_retries)
