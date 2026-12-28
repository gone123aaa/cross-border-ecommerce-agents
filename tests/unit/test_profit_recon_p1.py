"""利润与对账 P1 领域测试（FR-046、FR-051、FR-052、FR-053，离线）。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from contexts.profit_recon.domain.evidence import (
    FeeDisputeSource,
    SalesReturn,
    build_fee_dispute_items,
    build_refund_cost_items,
)
from contexts.profit_recon.domain.models import (
    ProfitDomainError,
    SensitivityAdjustment,
    SkuProfitSummary,
)
from contexts.profit_recon.domain.rules import (
    CALIBER_SENSITIVITY,
    aggregate_sku_profits,
    analyze_sensitivity,
)


def test_multi_sku_total_sums_amounts_then_computes_rate() -> None:
    """ACC-030 / FR-046 课堂金样：先汇总金额再算比率（82.73%），不做利润率算术平均。"""
    rows = [
        SkuProfitSummary("A", Decimal("100"), Decimal("100"), Decimal("10"), Decimal("0.1")),
        SkuProfitSummary("B", Decimal("1000"), Decimal("1000"), Decimal("900"), Decimal("0.9")),
    ]
    total = aggregate_sku_profits(rows)
    assert total.sku_count == 2
    assert total.net_sales == Decimal("1100")
    assert total.contribution_profit == Decimal("910")
    assert total.contribution_rate == Decimal("910") / Decimal("1100")
    assert str(total.contribution_rate.quantize(Decimal("0.0001"))) == "0.8273"
    assert total.issues == ()


def test_multi_sku_total_returns_nulls_and_reasons_for_missing_or_nonpositive() -> None:
    """关键成本缺失或净销售不大于零时合计返回 null 并说明原因。"""
    incomplete = [
        SkuProfitSummary("A", Decimal("100"), Decimal("100"), Decimal("10"), Decimal("0.1")),
        SkuProfitSummary(
            "B", None, None, None, None, complete=False, issue_codes=("missing_fx",)
        ),
    ]
    total = aggregate_sku_profits(incomplete)
    assert total.net_sales is None and total.contribution_profit is None
    assert total.contribution_rate is None
    assert "incomplete_sku" in {issue.code for issue in total.issues}

    zero = [SkuProfitSummary("A", Decimal("0"), Decimal("0"), Decimal("0"), None)]
    t2 = aggregate_sku_profits(zero)
    assert t2.net_sales == Decimal("0") and t2.contribution_profit == Decimal("0")
    assert t2.contribution_rate is None
    assert "nonpositive_net_sales" in {issue.code for issue in t2.issues}

    with pytest.raises(ProfitDomainError):
        aggregate_sku_profits([])


def test_sensitivity_gold_single_factor_and_distinct_actions() -> None:
    """ACC-032 / FR-053 金样：广告/退款/成本各 +50 均使利润 300 降至 250，责任动作不同。"""
    adjustments = [
        SensitivityAdjustment(factor, Decimal("50")) for factor in ("advertising", "refund", "cost")
    ]
    result = analyze_sensitivity(Decimal("1100"), Decimal("300"), adjustments)
    assert [row.factor for row in result.rows] == ["advertising", "refund", "cost"]
    assert all(row.adjusted_profit == Decimal("250") for row in result.rows)
    assert all(row.profit_change == Decimal("-50") for row in result.rows)
    assert all(row.direction == "increase" for row in result.rows)
    assert len({row.responsible_action for row in result.rows}) == 3
    assert result.issues == ()

    negative = analyze_sensitivity(
        Decimal("1100"), Decimal("300"), [SensitivityAdjustment("refund", Decimal("-20"))]
    )
    assert negative.rows[0].adjusted_profit == Decimal("320")
    assert negative.rows[0].profit_change == Decimal("20")
    assert negative.rows[0].direction == "decrease"
    assert CALIBER_SENSITIVITY == "sensitivity-v1"


def test_sensitivity_rejects_unknown_factor_and_handles_incomplete_baseline() -> None:
    """非法因素拒绝；基准不完整时不输出调整后金额并说明。"""
    with pytest.raises(ProfitDomainError):
        analyze_sensitivity(
            Decimal("100"), Decimal("10"), [SensitivityAdjustment("unknown", Decimal("1"))]
        )
    with pytest.raises(ProfitDomainError):
        analyze_sensitivity(
            Decimal("100"), Decimal("10"), [SensitivityAdjustment("refund", Decimal("NaN"))]
        )
    incomplete = analyze_sensitivity(
        None, None, [SensitivityAdjustment("advertising", Decimal("50"))]
    )
    assert incomplete.rows[0].adjusted_profit is None
    assert incomplete.rows[0].adjusted_rate is None
    assert "incomplete_baseline" in {issue.code for issue in incomplete.issues}


def test_fee_dispute_items_fill_real_values_and_mark_missing() -> None:
    """ACC-041 / FR-051：可得字段填真实值，缺项标「待补」（未知费不按 0），不认定平台多收费。"""
    source = FeeDisputeSource(
        transaction_id="501",
        order_sn="SO-1",
        event_date=date(2026, 1, 5),
        amount=Decimal("3.08"),
        fee_rate_version="v1",
    )
    item = build_fee_dispute_items([source])[0]
    assert item.transaction_id == "501" and item.order_sn == "SO-1"
    assert item.date == "2026-01-05" and item.amount == "3.08"
    assert item.fee_rate_version == "v1"
    assert item.region == "待补" and item.product_spec == "待补"
    assert item.attachments == "待补" and item.owner == "待补"
    assert item.calculated_difference == "待补"
    assert item.status == "待核对"
    assert "不认定平台多收费" in item.note


def test_refund_cost_items_show_refund_view_and_missing_evidence() -> None:
    """FR-052：展示 refund_view，缺检验/处置证据输出待补证据且不自动冲回成本。"""
    return_row = SalesReturn(
        return_no="R-1",
        order_ref="SO-1",
        reason="damaged",
        refund_amount=Decimal("15.00"),
        currency="USD",
        state="completed",
        requested="15.00",
        authorized="15.00",
        actual="15.00",
        evidence_status="matched",
    )
    item = build_refund_cost_items([return_row])[0]
    assert (item.return_no, item.order_ref, item.currency, item.refund_amount) == (
        "R-1",
        "SO-1",
        "USD",
        "15.00",
    )
    assert (item.requested, item.authorized, item.actual, item.evidence_status) == (
        "15.00",
        "15.00",
        "15.00",
        "matched",
    )
    assert item.inspection_record == "待补" and item.inventory_disposal == "待补"
    assert item.cost_reversal == "待补证据"
    assert "不自动冲回" in item.note

    empty = SalesReturn(return_no="R-2")
    item2 = build_refund_cost_items([empty])[0]
    assert item2.order_ref == "待补" and item2.currency == "待补"
    assert item2.refund_amount == "待补" and item2.requested == "待补"
