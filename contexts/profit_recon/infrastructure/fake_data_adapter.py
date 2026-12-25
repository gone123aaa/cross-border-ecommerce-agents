"""利润与对账离线 Fake ERP 适配器：供单元/集成测试注入，不触网。"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

from contexts.profit_recon.domain.evidence import SalesReturn
from contexts.profit_recon.domain.models import (
    AccountingPeriod,
    AccountReceivable,
    HistoricalFx,
    SalesOrder,
)

_DEFAULT_REPORT: dict[str, Any] = {
    "source_count": 0,
    "metrics": [],
    "summary": {"headers": [], "rows": []},
}


class FakeProfitErpAdapter:
    """记录调用的内存替身，实现与真实适配器相同的只读方法。"""

    def __init__(
        self,
        *,
        orders: list[SalesOrder] | None = None,
        receivables: list[AccountReceivable] | None = None,
        fx_by_order: dict[str, HistoricalFx | None] | None = None,
        sales_report: Mapping[str, Any] | None = None,
        exchange_rates: list[dict[str, Any]] | None = None,
        commercial_invoices: list[dict[str, Any]] | None = None,
        payables: list[dict[str, Any]] | None = None,
        ad_traffic: list[dict[str, Any]] | None = None,
        sales_returns: list[dict[str, Any]] | None = None,
        return_evidence: list[SalesReturn] | None = None,
    ) -> None:
        self.orders = list(orders or [])
        self.receivables = list(receivables or [])
        self.fx_by_order = dict(fx_by_order or {})
        self.sales_report = dict(sales_report or _DEFAULT_REPORT)
        self.exchange_rates = list(exchange_rates or [])
        self.commercial_invoices = list(commercial_invoices or [])
        self.payables = list(payables or [])
        self.ad_traffic = list(ad_traffic or [])
        self.sales_returns = list(sales_returns or [])
        self.return_evidence = list(return_evidence or [])
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    def fetch_sales_orders(self, skus, start: date, end: date) -> list[SalesOrder]:
        """返回日期区间内的预置订单；订单带 SKU 时按 SKU 过滤。"""
        self.calls.append(("fetch_sales_orders", (tuple(skus), start, end), {}))
        wanted = set(skus)
        return [
            order
            for order in self.orders
            if start <= order.order_date <= end
            and (order.sku is None or order.sku in wanted)
        ]

    def fetch_receivables(
        self, period: AccountingPeriod, order_sn: str | None = None
    ) -> list[AccountReceivable]:
        """按可选订单号过滤预置应收记录。"""
        self.calls.append(("fetch_receivables", (period, order_sn), {}))
        if order_sn is None:
            return list(self.receivables)
        return [ar for ar in self.receivables if ar.order_sn == order_sn]

    def fetch_order_fx(self, record_id: str, order_sn: str) -> HistoricalFx | None:
        """按记录键返回预置单据汇率。"""
        self.calls.append(("fetch_order_fx", (record_id, order_sn), {}))
        return self.fx_by_order.get(record_id)

    def fetch_sales_report(self, **kwargs: Any) -> Mapping[str, Any]:
        """返回预置汇总报告。"""
        self.calls.append(("fetch_sales_report", (), dict(kwargs)))
        return dict(self.sales_report)

    def fetch_exchange_rates(self, **filters: Any) -> list[dict[str, Any]]:
        """返回预置汇率配置。"""
        self.calls.append(("fetch_exchange_rates", (), dict(filters)))
        return list(self.exchange_rates)

    def fetch_commercial_invoices(self, **filters: Any) -> list[dict[str, Any]]:
        """返回预置商业发票。"""
        self.calls.append(("fetch_commercial_invoices", (), dict(filters)))
        return list(self.commercial_invoices)

    def fetch_payables(self, **filters: Any) -> list[dict[str, Any]]:
        """返回预置应付账款。"""
        self.calls.append(("fetch_payables", (), dict(filters)))
        return list(self.payables)

    def fetch_ad_traffic(self, **filters: Any) -> list[dict[str, Any]]:
        """返回预置广告日事实。"""
        self.calls.append(("fetch_ad_traffic", (), dict(filters)))
        return list(self.ad_traffic)

    def fetch_sales_returns(self, **filters: Any) -> list[dict[str, Any]]:
        """返回预置退货单。"""
        self.calls.append(("fetch_sales_returns", (), dict(filters)))
        return list(self.sales_returns)

    def fetch_return_evidence(self, order_ids) -> list[SalesReturn]:
        """返回预置退货退款证据，并记录查询的订单 ID 列表。"""
        self.calls.append(("fetch_return_evidence", (tuple(order_ids),), {}))
        return list(self.return_evidence)
