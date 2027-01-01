"""广告与经营本地演示模拟数据适配器（仅演示开关开启时使用，不访问真实 ERP）。

生成确定性的广告维度行与汇总报表，覆盖关键词/搜索词/广告位、多币种多归因窗口、
零分母、缺币种/缺归因窗口等演示场景；结果由应用服务标记 demoSimulation=true。
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date

from contexts.ads_operations.domain.models import (
    AdCampaign,
    AdDimension,
    AdReportSummary,
    AdTrafficFetchResult,
    AdTrafficQuery,
    AdTrafficRow,
)

_PREVIOUS_PERIOD_SCALE = 1.38


def _scaled(value: int, *, previous: bool) -> int:
    """前期窗口演示数据按 1.38 缩小，使本期环比约 +38%。"""
    if not previous or value == 0:
        return value
    return max(int(round(value / _PREVIOUS_PERIOD_SCALE)), 0)


def _row(
    *,
    dimension: str,
    campaign_id: int,
    campaign_name: str,
    currency: str | None,
    window: int | None,
    impressions: int,
    clicks: int,
    orders: int,
    spend_cents: int,
    sales_cents: int,
    keyword_text: str | None = None,
    match_type: str | None = None,
    search_term: str | None = None,
    placement: str | None = None,
    sku: str = "DEMO-SKU-A",
) -> AdTrafficRow:
    """构造一条确定性广告模拟行（含规格书可选字段，全部标记演示值）。"""
    return AdTrafficRow(
        dimension=dimension,
        campaign_id=campaign_id,
        campaign_name=campaign_name,
        keyword_text=keyword_text,
        match_type=match_type,
        search_term=search_term,
        placement=placement,
        currency=currency,
        attribution_window_days=window,
        impressions=impressions,
        clicks=clicks,
        attributed_orders=orders,
        spend_cents=spend_cents,
        attributed_sales_cents=sales_cents,
        fact_count=1,
        fact_id=f"DEMO-FACT-{campaign_id}-{dimension}",
        business_date=None,
        store_id="1",
        store_name="演示店铺 A",
        sku=sku,
        listing_id="DEMO-LISTING-001",
    )


def _build_rows(dimension: AdDimension) -> list[AdTrafficRow]:
    """按维度构造演示广告行集合。"""
    if dimension is AdDimension.SEARCH_TERMS:
        return [
            _row(
                dimension=dimension.value,
                campaign_id=101,
                campaign_name="演示活动-宠物饮水机",
                currency="USD",
                window=7,
                impressions=40000,
                clicks=1600,
                orders=120,
                spend_cents=240000,
                sales_cents=1000000,
                search_term="pet water fountain",
                sku="DEMO-SKU-A",
            ),
            _row(
                dimension=dimension.value,
                campaign_id=102,
                campaign_name="演示活动-猫砂盆",
                currency="USD",
                window=14,
                impressions=20000,
                clicks=600,
                orders=30,
                spend_cents=90000,
                sales_cents=360000,
                search_term="cat water fountain",
                sku="DEMO-SKU-B",
            ),
            _row(
                dimension=dimension.value,
                campaign_id=102,
                campaign_name="演示活动-猫砂盆",
                currency="CNY",
                window=7,
                impressions=10000,
                clicks=300,
                orders=15,
                spend_cents=30000,
                sales_cents=120000,
                search_term="宠物饮水机评论",
                sku="DEMO-SKU-B",
            ),
            _row(
                dimension=dimension.value,
                campaign_id=102,
                campaign_name="演示活动-猫砂盆",
                currency=None,
                window=7,
                impressions=1000,
                clicks=10,
                orders=1,
                spend_cents=1000,
                sales_cents=2000,
                search_term="missing currency term",
                sku="DEMO-SKU-B",
            ),
        ]
    if dimension is AdDimension.PLACEMENT:
        return [
            _row(
                dimension=dimension.value,
                campaign_id=101,
                campaign_name="演示活动-宠物饮水机",
                currency="USD",
                window=7,
                impressions=80000,
                clicks=3200,
                orders=240,
                spend_cents=480000,
                sales_cents=2000000,
                placement="TOP_SEARCH",
                sku="DEMO-SKU-A",
            ),
            _row(
                dimension=dimension.value,
                campaign_id=101,
                campaign_name="演示活动-宠物饮水机",
                currency="USD",
                window=7,
                impressions=40000,
                clicks=1200,
                orders=60,
                spend_cents=180000,
                sales_cents=750000,
                placement="PRODUCT_PAGE",
                sku="DEMO-SKU-A",
            ),
            _row(
                dimension=dimension.value,
                campaign_id=102,
                campaign_name="演示活动-猫砂盆",
                currency="USD",
                window=14,
                impressions=30000,
                clicks=900,
                orders=45,
                spend_cents=135000,
                sales_cents=540000,
                placement="TOP_SEARCH",
                sku="DEMO-SKU-B",
            ),
            _row(
                dimension=dimension.value,
                campaign_id=102,
                campaign_name="演示活动-猫砂盆",
                currency="USD",
                window=None,
                impressions=1000,
                clicks=10,
                orders=1,
                spend_cents=1000,
                sales_cents=2000,
                placement="PRODUCT_PAGE",
                sku="DEMO-SKU-B",
            ),
        ]
    # 默认 keywords 维度
    return [
        _row(
            dimension=AdDimension.KEYWORDS.value,
            campaign_id=101,
            campaign_name="演示活动-宠物饮水机",
            currency="USD",
            window=7,
            impressions=120000,
            clicks=4800,
            orders=360,
            spend_cents=720000,
            sales_cents=3000000,
            keyword_text="pet water fountain",
            match_type="exact",
            sku="DEMO-SKU-A",
        ),
        _row(
            dimension=AdDimension.KEYWORDS.value,
            campaign_id=101,
            campaign_name="演示活动-宠物饮水机",
            currency="USD",
            window=7,
            impressions=60000,
            clicks=1800,
            orders=90,
            spend_cents=360000,
            sales_cents=1500000,
            keyword_text="pet water fountain filter",
            match_type="exact",
            sku="DEMO-SKU-A",
        ),
        _row(
            dimension=AdDimension.KEYWORDS.value,
            campaign_id=102,
            campaign_name="演示活动-猫砂盆",
            currency="USD",
            window=14,
            impressions=50000,
            clicks=1500,
            orders=75,
            spend_cents=225000,
            sales_cents=900000,
            keyword_text="cat water fountain",
            match_type="phrase",
            sku="DEMO-SKU-B",
        ),
        _row(
            dimension=AdDimension.KEYWORDS.value,
            campaign_id=102,
            campaign_name="演示活动-猫砂盆",
            currency="CNY",
            window=7,
            impressions=30000,
            clicks=900,
            orders=45,
            spend_cents=90000,
            sales_cents=400000,
            keyword_text="宠物饮水机",
            match_type="exact",
            sku="DEMO-SKU-B",
        ),
        _row(
            dimension=AdDimension.KEYWORDS.value,
            campaign_id=102,
            campaign_name="演示活动-猫砂盆",
            currency="USD",
            window=7,
            impressions=20000,
            clicks=400,
            orders=0,
            spend_cents=10000,
            sales_cents=0,
            keyword_text="zero sales keyword",
            match_type="broad",
            sku="DEMO-SKU-B",
        ),
        _row(
            dimension=AdDimension.KEYWORDS.value,
            campaign_id=101,
            campaign_name="演示活动-宠物饮水机",
            currency="USD",
            window=7,
            impressions=0,
            clicks=0,
            orders=0,
            spend_cents=0,
            sales_cents=0,
            keyword_text="zero impression keyword",
            match_type="exact",
            sku="DEMO-SKU-A",
        ),
        _row(
            dimension=AdDimension.KEYWORDS.value,
            campaign_id=101,
            campaign_name="演示活动-宠物饮水机",
            currency="USD",
            window=7,
            impressions=1000,
            clicks=0,
            orders=0,
            spend_cents=0,
            sales_cents=0,
            keyword_text="zero click keyword",
            match_type="phrase",
            sku="DEMO-SKU-A",
        ),
        # 缺字段阻断样例单独放在活动 103，避免活动 101 演示时被阻断告警干扰
        _row(
            dimension=AdDimension.KEYWORDS.value,
            campaign_id=103,
            campaign_name="演示活动-数据缺失样例",
            currency=None,
            window=7,
            impressions=1000,
            clicks=10,
            orders=1,
            spend_cents=1000,
            sales_cents=2000,
            keyword_text="missing currency keyword",
            match_type="exact",
            sku="DEMO-SKU-A",
        ),
        _row(
            dimension=AdDimension.KEYWORDS.value,
            campaign_id=103,
            campaign_name="演示活动-数据缺失样例",
            currency="USD",
            window=None,
            impressions=1000,
            clicks=10,
            orders=1,
            spend_cents=1000,
            sales_cents=2000,
            keyword_text="missing window keyword",
            match_type="exact",
            sku="DEMO-SKU-A",
        ),
    ]


class DemoFakeAdTrafficRepository:
    """本地演示模拟广告数据适配器：实现 AdTrafficRepository 协议。"""

    def fetch_traffic(self, query: AdTrafficQuery) -> AdTrafficFetchResult:
        """按维度生成演示行，并按查询条件过滤与统计本地丢弃数。"""
        rows = _build_rows(query.dimension)
        # 服务端筛选条件（店铺/活动/SKU）在模拟中同样生效
        if query.store_id and query.store_id.strip():
            rows = [row for row in rows if row.store_id == query.store_id.strip()]
        if query.campaign_id and str(query.campaign_id).strip():
            rows = [
                row
                for row in rows
                if str(row.campaign_id) == str(query.campaign_id).strip()
            ]
        if query.sku and query.sku.strip():
            rows = [row for row in rows if row.sku == query.sku.strip()]

        previous = bool(
            query.date_to is not None and query.date_to < date(2025, 11, 1)
        )
        timestamp = query.date_from if query.date_from is not None else None
        expected_currency = (query.currency or "").strip().upper() or None
        expected_window = query.attribution_window_days
        filtered: list[AdTrafficRow] = []
        dropped_by_currency = 0
        dropped_by_window = 0
        for row in rows:
            row_currency = (row.currency or "").strip().upper()
            if expected_currency is not None and row_currency != expected_currency:
                dropped_by_currency += 1
                continue
            if expected_window is not None and row.attribution_window_days != expected_window:
                dropped_by_window += 1
                continue
            filtered.append(
                replace(
                    row,
                    spend_cents=_scaled(row.spend_cents, previous=previous),
                    attributed_sales_cents=_scaled(
                        row.attributed_sales_cents, previous=previous
                    ),
                    attributed_orders=_scaled(row.attributed_orders, previous=previous),
                    clicks=_scaled(row.clicks, previous=previous),
                    impressions=_scaled(row.impressions, previous=previous),
                    business_date=timestamp,
                )
            )
        total = len(rows)
        return AdTrafficFetchResult(
            rows=filtered,
            total=total,
            fetched=total,
            truncated=False,
            dropped_by_currency=dropped_by_currency,
            dropped_by_window=dropped_by_window,
        )

    def fetch_report(self, granularity: str = "month") -> AdReportSummary:
        """返回确定性的演示广告汇总报表（含曝光量/点击量列供总览汇总）。"""
        return AdReportSummary(
            granularity=granularity,
            source_count=3,
            metrics=[
                ["广告花费", "$7,200.00", "USD，当前筛选"],
                ["广告销售额", "$30,000.00", "USD，归因销售"],
                ["整体 ACOS", "24.00%", "花费 / 归因销售"],
                ["ROAS", "4.17", "归因销售 / 花费"],
            ],
            headers=["期间", "曝光量", "点击量", "店铺"],
            rows=[
                ["2025-11", "140000", "6000", "演示店铺 A"],
                ["2025-11", "60000", "2400", "演示店铺 B"],
            ],
        )

    def count_traffic_records(self) -> int:
        """返回关键词维度演示记录总数。"""
        return len(_build_rows(AdDimension.KEYWORDS))

    def fetch_campaigns(self, limit: int = 100) -> list[AdCampaign]:
        """从演示关键词行按活动 ID 去重保序返回活动列表。"""
        seen: set[int] = set()
        result: list[AdCampaign] = []
        for row in _build_rows(AdDimension.KEYWORDS):
            if row.campaign_id <= 0 or row.campaign_id in seen:
                continue
            seen.add(row.campaign_id)
            result.append(
                AdCampaign(campaign_id=row.campaign_id, campaign_name=row.campaign_name or "")
            )
            if len(result) >= max(0, limit):
                break
        return result
