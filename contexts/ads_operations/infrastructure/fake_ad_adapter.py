"""离线假广告数据适配器：供单元/集成测试与默认本地装配使用，不访问网络。"""

from __future__ import annotations

from contexts.ads_operations.domain.models import (
    AdCampaign,
    AdDimension,
    AdReportSummary,
    AdTrafficFetchResult,
    AdTrafficQuery,
    AdTrafficRow,
)


class FakeAdTrafficRepository:
    """内存广告事实端口：支持注入数据、错误与截断标记，并记录调用。"""

    def __init__(
        self,
        rows: list[AdTrafficRow] | None = None,
        report: AdReportSummary | None = None,
    ) -> None:
        self.rows = list(rows or [])
        self.report = report
        self.errors: dict[str, Exception] = {}
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.truncated = False

    def fetch_traffic(self, query: AdTrafficQuery) -> AdTrafficFetchResult:
        """按查询条件过滤内存数据（仅实现本地可判断的维度/活动/币种/窗口过滤）。"""
        self.calls.append(
            (
                "fetch_traffic",
                {
                    "dimension": query.dimension.value,
                    "currency": query.currency,
                    "attribution_window_days": query.attribution_window_days,
                    "campaign_id": query.campaign_id,
                    "date_from": (
                        query.date_from.isoformat() if query.date_from is not None else None
                    ),
                    "date_to": query.date_to.isoformat() if query.date_to is not None else None,
                },
            )
        )
        error = self.errors.get("fetch_traffic")
        if error is not None:
            raise error
        expected_currency = (query.currency or "").strip().upper() or None
        filtered: list[AdTrafficRow] = []
        dropped_by_currency = 0
        dropped_by_window = 0
        for row in self.rows:
            # 第 202 轮 G7：行带 business_date 时按查询日期窗口过滤（用于本期/前期环比）；
            # 未带日期的既有夹具行保持原行为（始终返回）
            if (
                query.date_from is not None
                and query.date_to is not None
                and row.business_date is not None
                and not (query.date_from <= row.business_date <= query.date_to)
            ):
                continue
            if row.dimension and row.dimension != query.dimension.value:
                continue
            if query.campaign_id and str(row.campaign_id) != str(query.campaign_id).strip():
                continue
            row_currency = (row.currency or "").strip().upper()
            if expected_currency is not None and row_currency != expected_currency:
                dropped_by_currency += 1
                continue
            if (
                query.attribution_window_days is not None
                and row.attribution_window_days != query.attribution_window_days
            ):
                dropped_by_window += 1
                continue
            filtered.append(row)
        return AdTrafficFetchResult(
            rows=filtered,
            total=len(self.rows),
            fetched=len(filtered),
            truncated=self.truncated,
            dropped_by_currency=dropped_by_currency,
            dropped_by_window=dropped_by_window,
        )

    def fetch_report(self, granularity: str = "month") -> AdReportSummary:
        """返回预设汇总报表；可注入异常。"""
        self.calls.append(("fetch_report", {"granularity": granularity}))
        error = self.errors.get("fetch_report")
        if error is not None:
            raise error
        if self.report is not None:
            return self.report
        return AdReportSummary(granularity=granularity)

    def count_traffic_records(self) -> int:
        """返回记录数（可注入异常）。"""
        self.calls.append(("count_traffic_records", {}))
        error = self.errors.get("count_traffic_records")
        if error is not None:
            raise error
        return len(self.rows)

    def fetch_campaigns(self, limit: int = 100) -> list[AdCampaign]:
        """从内存行按 campaign_id 去重保序返回活动列表（可注入异常）。"""
        self.calls.append(("fetch_campaigns", {"limit": limit}))
        error = self.errors.get("fetch_campaigns")
        if error is not None:
            raise error
        seen: set[int] = set()
        campaigns: list[AdCampaign] = []
        for row in self.rows:
            campaign_id = int(row.campaign_id or 0)
            if campaign_id <= 0 or campaign_id in seen:
                continue
            seen.add(campaign_id)
            campaigns.append(
                AdCampaign(campaign_id=campaign_id, campaign_name=row.campaign_name or "")
            )
            if len(campaigns) >= max(0, limit):
                break
        return campaigns


def sample_ad_rows(dimension: AdDimension = AdDimension.KEYWORDS) -> list[AdTrafficRow]:
    """返回覆盖 ACC-033/034/035 口径的演示数据行。"""
    return [
        AdTrafficRow(
            dimension=dimension.value,
            campaign_id=1001,
            campaign_name="DEMO-US-TEE",
            keyword_text="t-shirt" if dimension is AdDimension.KEYWORDS else None,
            match_type="EXACT" if dimension is AdDimension.KEYWORDS else None,
            search_term="white tee" if dimension is AdDimension.SEARCH_TERMS else None,
            placement="TOP_SEARCH" if dimension is AdDimension.PLACEMENT else None,
            currency="USD",
            attribution_window_days=7,
            impressions=10000,
            clicks=200,
            attributed_orders=20,
            spend_cents=10000,
            attributed_sales_cents=80000,
            fact_count=3,
        ),
        AdTrafficRow(
            dimension=dimension.value,
            campaign_id=1002,
            campaign_name="DEMO-US-HOODIE",
            keyword_text="hoodie" if dimension is AdDimension.KEYWORDS else None,
            match_type="PHRASE" if dimension is AdDimension.KEYWORDS else None,
            search_term="black hoodie" if dimension is AdDimension.SEARCH_TERMS else None,
            placement="DETAIL_PAGE" if dimension is AdDimension.PLACEMENT else None,
            currency="USD",
            attribution_window_days=7,
            impressions=5000,
            clicks=100,
            attributed_orders=5,
            spend_cents=2500,
            attributed_sales_cents=5000,
            fact_count=2,
        ),
    ]
