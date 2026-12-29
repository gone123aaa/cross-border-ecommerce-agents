"""利润与对账本地演示模拟数据适配器（仅演示开关开启时使用，不访问真实 ERP）。

生成确定性的模拟订单、应收、汇率、发票与广告费数据，用于本地完整演示；
结果由应用服务标记 demoSimulation=true，页面明确提示为演示模拟数据。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from contexts.profit_recon.domain.evidence import SalesReturn
from contexts.profit_recon.domain.models import (
    AccountingPeriod,
    AccountReceivable,
    HistoricalFx,
    OrderEconomics,
    SalesOrder,
)

DEMO_SPECIAL_RECON_SKU = "DEMO-RECON-ALL"

# (gross, fee, refund, settlement, cogs_cny, received, actual_refund)，单位：分（cogs 为 CNY 分）
_DEFAULT_TEMPLATES: tuple[tuple[int, int, int, int, int, int, int], ...] = (
    (10000, 1000, 0, 9000, 7000, 9000, 0),
    (5000, 500, 0, 4500, 3500, 4500, 0),
    (8000, 800, 2000, 5200, 5000, 5200, 2000),
)

_SPECIAL_TEMPLATES: tuple[tuple[int, int, int, int, int, int, int], ...] = (
    (10000, 1000, 0, 9000, 7000, 9000, 0),  # 0 已对平（含额外孤儿应收 → 有应收无预期）
    (10000, 1000, 0, 9000, 7000, None, 0),  # 1 差异（应收少记 5.00）
    (4000, 400, 0, 3600, 2800, 3600, 0),  # 2 有预期无应收
    (6000, 600, 0, 5400, 4200, 5400, 0),  # 3 一单多结算
    (8000, 800, 2000, 5200, 5000, 5200, 2000),  # 4 退款单分流
    (3000, 300, 0, 2700, 2100, 2700, 0),  # 5 缺经济明细（不完整）
)

_FX_RATE = Decimal("7.00")


def _order_sn(order_date: date, index: int, sku: str) -> str:
    """构造可解析的演示订单号（日期与序号在前，SKU 在后）。"""
    return f"DEMO-SO-{order_date:%Y%m%d}-{index}-{sku}"


def _record_id(order_date: date, index: int, sku: str) -> str:
    """构造演示订单记录 ID。"""
    return f"DEMO-ORD-{order_date:%Y%m%d}-{index}-{sku}"


def _parse_order_sn(order_sn: str) -> tuple[date, int, str] | None:
    """从演示订单号解析日期、序号与 SKU。"""
    parts = str(order_sn or "").split("-", 5)
    if len(parts) != 6 or parts[0] != "DEMO" or parts[1] != "SO":
        return None
    try:
        parsed_date = date(
            int(parts[2][0:4]), int(parts[2][4:6]), int(parts[2][6:8])
        )
        index = int(parts[3])
    except (ValueError, IndexError):
        return None
    sku = "-".join(parts[4:]).strip()
    if not sku:
        return None
    return parsed_date, index, sku


class ProfitReconDemoAdapter:
    """本地演示模拟 ERP 适配器：覆盖利润桥与对账所需的只读数据端口。"""

    def __init__(self) -> None:
        """初始化适配器状态（记录最近一次查询窗口供发票等增强读取使用）。"""
        self._last_skus: list[str] = []
        self._last_start: date | None = None
        self._last_end: date | None = None
        self._last_orders: list[SalesOrder] = []

    def close(self) -> None:
        """无底层 HTTP 连接，关闭为空操作。"""

    @staticmethod
    def _templates_for(sku: str) -> tuple[tuple[int, int, int, int, int, int, int], ...]:
        """按 SKU 选模板：DEMO-RECON-ALL 覆盖全部对账状态，其他 SKU 用默认模板。"""
        return _SPECIAL_TEMPLATES if sku == DEMO_SPECIAL_RECON_SKU else _DEFAULT_TEMPLATES

    @staticmethod
    def _make_order(
        sku: str,
        order_date: date,
        index: int,
        template: tuple[int, int, int, int, int, int, int],
        *,
        missing_economics: bool = False,
    ) -> SalesOrder:
        """按模板构造一条规范化模拟订单。"""
        gross, fee, refund, settlement, cogs, received, actual_refund = template
        economics = (
            None
            if missing_economics
            else OrderEconomics(
                gross_minor=gross,
                fee_minor=fee,
                refund_minor=refund,
                settlement_minor=settlement,
                cogs_cny_minor=cogs,
                fx_cny_per_usd=_FX_RATE,
            )
        )
        return SalesOrder(
            record_id=_record_id(order_date, index, sku),
            order_sn=_order_sn(order_date, index, sku),
            currency="USD",
            order_date=order_date,
            economics=economics,
            received_minor=received,
            actual_refund_minor=actual_refund,
            sku=sku,
            fee_rate_version="DEMO-RATE-v1",
            fee_region="美国站",
            fee_product_spec="标准件",
            fee_calculated_difference=Decimal("0.00"),
            fee_attachments="演示附件 DEMO-PDF-001",
            fee_owner="演示运营",
        )

    def fetch_sales_orders(
        self, skus: Sequence[str], start: date, end: date
    ) -> list[SalesOrder]:
        """按 SKU 与日期窗口生成确定性模拟订单。"""
        cleaned_skus = [str(sku).strip() for sku in skus if str(sku).strip()]
        self._last_skus = cleaned_skus
        self._last_start = start
        self._last_end = end
        span = max((end - start).days, 0)
        orders: list[SalesOrder] = []
        seen: set[str] = set()
        for sku in cleaned_skus:
            templates = self._templates_for(sku)
            for index, template in enumerate(templates):
                offset = min(index, span)
                order_date = start + timedelta(days=offset)
                order = self._make_order(
                    sku,
                    order_date,
                    index,
                    template,
                    missing_economics=sku == DEMO_SPECIAL_RECON_SKU and index == 5,
                )
                if order.record_id in seen:
                    continue
                seen.add(order.record_id)
                orders.append(order)
        self._last_orders = orders
        return orders

    def fetch_receivables(
        self, period: AccountingPeriod, order_sn: str | None = None
    ) -> list[AccountReceivable]:
        """按订单号生成确定性模拟应收记录（覆盖已对平、差异、缺失、一单多结算等）。"""
        parsed = _parse_order_sn(order_sn or "")
        if parsed is None:
            return []
        _order_date, index, sku = parsed
        templates = self._templates_for(sku)
        if index >= len(templates):
            return []
        gross = templates[index][0]
        due = Decimal(gross) / Decimal(100)
        base_id = f"DEMO-AR-{order_sn}"
        if sku != DEMO_SPECIAL_RECON_SKU:
            return [
                AccountReceivable(
                    record_id=base_id,
                    order_sn=order_sn,
                    currency="USD",
                    due_amount=due,
                    transaction_type="sales_order",
                    period=period,
                    recorded_paid=due,
                    reversed_amount=Decimal("0.00"),
                    balance=Decimal("0.00"),
                    evidence_status="matched",
                    voucher_ids=(f"DEMO-V-{index}",),
                )
            ]
        if index == 0:
            return [
                AccountReceivable(
                    record_id=base_id,
                    order_sn=order_sn,
                    currency="USD",
                    due_amount=due,
                    transaction_type="sales_order",
                    period=period,
                    recorded_paid=Decimal("90.00"),
                    reversed_amount=Decimal("0.00"),
                    balance=Decimal("10.00"),
                    evidence_status="matched",
                    voucher_ids=("DEMO-V-001",),
                ),
                AccountReceivable(
                    record_id="DEMO-AR-ORPHAN-0001",
                    order_sn="DEMO-SO-ORPHAN-0001",
                    currency="USD",
                    due_amount=Decimal("12.34"),
                    transaction_type="sales_order",
                    period=period,
                    recorded_paid=Decimal("12.34"),
                    reversed_amount=Decimal("0.00"),
                    balance=Decimal("0.00"),
                    evidence_status="matched",
                    voucher_ids=("DEMO-V-ORPHAN",),
                    fee_rate_version="DEMO-RATE-v1",
                    fee_region="美国站",
                    fee_product_spec="标准件",
                    fee_attachments="演示附件 DEMO-AR-PDF-001",
                    fee_owner="演示运营",
                ),
            ]
        if index == 1:
            return [
                AccountReceivable(
                    record_id=base_id,
                    order_sn=order_sn,
                    currency="USD",
                    due_amount=Decimal("95.00"),
                    transaction_type="sales_order",
                    period=period,
                    recorded_paid=None,
                    reversed_amount=Decimal("0.00"),
                    balance=None,
                    evidence_status="mismatch",
                    voucher_ids=(),
                )
            ]
        if index == 2:
            return []
        if index == 3:
            return [
                AccountReceivable(
                    record_id=f"{base_id}-A",
                    order_sn=order_sn,
                    currency="USD",
                    due_amount=due,
                    transaction_type="sales_order",
                    period=period,
                    recorded_paid=Decimal("30.00"),
                    reversed_amount=Decimal("0.00"),
                    balance=Decimal("30.00"),
                    evidence_status="matched",
                    voucher_ids=("DEMO-V-3A",),
                ),
                AccountReceivable(
                    record_id=f"{base_id}-B",
                    order_sn=order_sn,
                    currency="USD",
                    due_amount=due,
                    transaction_type="sales_order",
                    period=period,
                    recorded_paid=Decimal("30.00"),
                    reversed_amount=Decimal("0.00"),
                    balance=Decimal("30.00"),
                    evidence_status="matched",
                    voucher_ids=("DEMO-V-3B",),
                ),
            ]
        if index == 4:
            return [
                AccountReceivable(
                    record_id=base_id,
                    order_sn=order_sn,
                    currency="USD",
                    due_amount=due,
                    transaction_type="sales_order",
                    period=period,
                    recorded_paid=due,
                    reversed_amount=Decimal("0.00"),
                    balance=Decimal("0.00"),
                    evidence_status="matched",
                    voucher_ids=("DEMO-V-004",),
                )
            ]
        return [
            AccountReceivable(
                record_id=base_id,
                order_sn=order_sn,
                currency="USD",
                due_amount=None,
                transaction_type="sales_order",
                period=period,
                recorded_paid=None,
                reversed_amount=None,
                balance=None,
                evidence_status="mismatch",
                voucher_ids=(),
            )
        ]

    def fetch_order_fx(self, record_id: str, order_sn: str) -> HistoricalFx | None:
        """返回确定性的模拟历史汇率（1 USD = 7.00 CNY）。"""
        parsed = _parse_order_sn(order_sn)
        fx_date = parsed[0] if parsed is not None else date(2026, 1, 1)
        return HistoricalFx(
            rate=_FX_RATE,
            fx_date=fx_date,
            source="demo-simulation",
            base_currency="USD",
            quote_currency="CNY",
        )

    def fetch_sales_report(
        self,
        kind: str = "profit",
        granularity: str = "month",
        *,
        sku: str | None = None,
        date_from: date | str | None = None,
        date_to: date | str | None = None,
        store_name: str | None = None,
        site: str | None = None,
    ) -> Mapping[str, Any]:
        """返回模拟的服务端利润汇总，用于报表口径穿透演示。"""
        del granularity, sku, date_from, date_to, store_name, site
        return {
            "source_count": 3,
            "metrics": [
                ["订单数", "3", f"{kind} 演示模拟数据"],
                ["净销售额", "230.00", "演示模拟数据"],
                ["贡献利润", "164.86", "演示模拟数据"],
            ],
        }

    def fetch_exchange_rates(self, **filters: Any) -> list[dict[str, Any]]:
        """返回一条模拟的未来生效汇率配置（仅参考）。"""
        del filters
        return [
            {
                "base_currency": "USD",
                "quote_currency": "CNY",
                "rate": "7.12",
                "effective_date": "2026-09-18",
                "version": "demo-1",
                "reason": "演示模拟：未来生效汇率配置（不参与历史订单核算）",
            }
        ]

    def fetch_commercial_invoices(
        self, *, page_size: int | None = None, **filters: Any
    ) -> list[dict[str, Any]]:
        """为最近查询的 SKU 生成采购发票模拟行（期间内命中，展示有发票状态）。"""
        del page_size, filters
        if not self._last_skus or self._last_end is None:
            return []
        issue_date = self._last_end.isoformat()
        rows: list[dict[str, Any]] = []
        for sku in self._last_skus:
            cogs_total = sum(
                order.economics.cogs_cny_minor or 0
                for order in self._last_orders
                if order.sku == sku and order.economics is not None
            )
            amount = (Decimal(cogs_total) / Decimal(100)).quantize(Decimal("0.01"))
            rows.append(
                {
                    "invoice_no": f"DEMO-INV-{sku}",
                    "direction": "purchase",
                    "currency": "CNY",
                    "issue_date": issue_date,
                    "voided_at": None,
                    "void_reason": None,
                    "item_list": [{"sku": sku, "amount": str(amount)}],
                }
            )
        # 添加两条不可归属的噪声发票，用于演示本地过滤丢弃计数
        rows.append(
            {
                "invoice_no": "DEMO-INV-SALES",
                "direction": "sales",
                "currency": "USD",
                "issue_date": issue_date,
                "voided_at": None,
                "void_reason": None,
                "item_list": [{"sku": self._last_skus[0], "amount": "9.99"}],
            }
        )
        rows.append(
            {
                "invoice_no": "DEMO-INV-VOID",
                "direction": "purchase",
                "currency": "CNY",
                "issue_date": issue_date,
                "voided_at": "2026-01-01",
                "void_reason": "演示作废发票",
                "item_list": [{"sku": self._last_skus[0], "amount": "1.00"}],
            }
        )
        return rows

    def fetch_payables(self, **filters: Any) -> list[dict[str, Any]]:
        """应付账款暂不参与演示。"""
        del filters
        return []

    def fetch_ad_traffic(self, **filters: Any) -> list[dict[str, Any]]:
        """返回模拟的店铺级广告花费行，用于利润桥广告费参考备注。"""
        del filters
        return [
            {"currency": "USD", "spend_cents": 12345, "spend": "123.45"},
            {"currency": "USD", "spend_cents": 4567, "spend": "45.67"},
        ]

    def fetch_sales_returns(self, **filters: Any) -> list[dict[str, Any]]:
        """返回空列表（退款证据通过 fetch_return_evidence 提供）。"""
        del filters
        return []

    def fetch_return_evidence(self, order_ids: Sequence[str]) -> list[SalesReturn]:
        """为退款订单生成带 refund_view 的模拟退货证据。"""
        returns: list[SalesReturn] = []
        for raw_id in order_ids:
            order_id = str(raw_id).strip()
            if not order_id:
                continue
            returns.append(
                SalesReturn(
                    return_no=f"DEMO-RET-{order_id}",
                    order_ref=order_id,
                    reason="演示退货：尺寸不符",
                    refund_amount=Decimal("20.00"),
                    currency="USD",
                    state="completed",
                    requested="20.00",
                    authorized="20.00",
                    actual="20.00",
                    evidence_status="matched",
                    inspection_record="已检验：商品完好，可再次销售（演示模拟）",
                    inventory_disposal="已入可售库存（演示模拟）",
                    cost_reversal="已确认回转（演示模拟）",
                )
            )
        return returns
