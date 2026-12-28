"""利润与对账领域验收：课堂金样与独立 ERP 字段夹具。"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from contexts.profit_recon.domain.models import (
    CALIBER_DEFINITIONS,
    AccountingPeriod,
    AccountReceivable,
    ClassroomProfitInput,
    DeductionStatus,
    HistoricalFx,
    OrderEconomics,
    ProfitDomainError,
    ReconciliationStatus,
    SalesOrder,
)
from contexts.profit_recon.domain.reconciliation import reconcile_receivables
from contexts.profit_recon.domain.rules import (
    calculate_classroom_profit,
    calculate_sku_profit,
    next_snapshot_version,
    round_display,
)

JAN = AccountingPeriod(date(2026, 1, 1), date(2026, 1, 31))
FEB = AccountingPeriod(date(2026, 2, 1), date(2026, 2, 28))
FX = HistoricalFx(Decimal("7"), date(2026, 1, 3), "order_economics")
CLASSROOM = ClassroomProfitInput(100000, 5000, 10000, 140000, 12000, 8000, 15000, FX)
ORDER = SalesOrder(
    "o1", "SO-1", "USD", date(2026, 1, 3), economics=OrderEconomics(2056, 308, 0, 1748, 7000)
)
AR = AccountReceivable("ar1", "SO-1", "USD", Decimal("20.50"), "sales-orders")


def test_classroom_gold_profit_and_fx_direction() -> None:
    """ACC-027～029：复算课堂金样，毛额、净实收、贡献利润与结算保持独立。"""
    result = calculate_classroom_profit(CLASSROOM)
    assert result.order_amount == Decimal("1000.00")
    assert result.net_sales == Decimal("850.00")
    assert result.contribution_profit == Decimal("300.00")
    assert round_display(result.contribution_rate * 100) == Decimal("35.29")
    assert result.net_cash_received is None and result.settlement is None
    lines = {line.key: line for line in result.deductions}
    assert lines["cogs"].amount == Decimal("200")
    assert lines["platform_fee"].amount == Decimal("120")
    assert lines["fulfillment_fee"].amount == Decimal("80")
    assert all(line.status is DeductionStatus.DEDUCTED for line in lines.values())
    changed = calculate_classroom_profit(replace(CLASSROOM, fx=replace(FX, rate=Decimal("6.5"))))
    assert round_display(changed.contribution_profit) == Decimal("284.62")


@pytest.mark.parametrize(
    "fx",
    [
        None,
        replace(FX, source=None),
        replace(FX, fx_date=None),
        replace(FX, rate=Decimal(0)),
        replace(FX, rate=Decimal("NaN")),
        replace(FX, base_currency="CNY", quote_currency="USD"),
    ],
)
def test_missing_or_invalid_fx_blocks_profit(fx: HistoricalFx | None) -> None:
    """ACC-040：无有效单据汇率时停止利润核算。"""
    assert calculate_classroom_profit(replace(CLASSROOM, fx=fx)).contribution_profit is None
    result = calculate_sku_profit([ORDER], {ORDER.record_id: fx})
    assert result.contribution_profit is None and result.contribution_rate is None
    assert result.issues[0].record_id == ORDER.record_id


def test_erp_bridge_uses_combined_fees_gross_and_actual_cash_separately() -> None:
    """真实经济快照只扣一次，结算和净实收使用各自证据。"""
    result = calculate_sku_profit([ORDER], {"o1": FX})
    assert result.net_sales == Decimal("20.56")
    assert result.contribution_profit == Decimal("7.48")
    assert result.settlement == Decimal("17.48") and result.net_cash_received is None
    assert result.is_full_cost is False and result.fx_evidence == (("o1", FX),)
    lines = {line.key: line for line in result.deductions}
    assert lines["combined_fee"].status is DeductionStatus.DEDUCTED
    assert lines["advertising_fee"].status is DeductionStatus.NOT_DEDUCTED
    assert lines["advertising_fee"].amount is None
    assert lines["discount"].status is DeductionStatus.DEDUCTED
    assert lines["discount"].amount is None
    paid = replace(ORDER, received_minor=1900, actual_refund_minor=100)
    result = calculate_sku_profit([paid], {"o1": FX})
    assert result.net_cash_received == Decimal("18")


def test_real_bridge_sums_historical_costs_before_rounding_and_rejects_partial_totals() -> None:
    """每单独立折算，缺经济字段时拒绝将部分金额冒充总额。"""
    order1 = replace(ORDER, economics=replace(ORDER.economics, cogs_cny_minor=1))
    order2 = replace(order1, record_id="o2", order_sn="SO-2")
    fx = {"o1": replace(FX, rate=Decimal(4)), "o2": replace(FX, rate=Decimal(2))}
    result = calculate_sku_profit([order1, order2], fx)
    assert result.contribution_profit == Decimal("34.9525")
    assert round_display(result.contribution_profit) == Decimal("34.95")
    assert result.contribution_rate == result.contribution_profit / result.net_sales
    missing = calculate_sku_profit([order1, replace(order2, economics=None)], fx)
    assert missing.net_sales is None and missing.contribution_profit is None
    assert missing.issues[0].record_id == "o2"


def test_bridge_handles_no_data_zero_net_and_unsupported_currency() -> None:
    """空结果、零分母和无匹配币对均显式报告。"""
    assert calculate_sku_profit([], {}).net_sales is None
    assert (
        calculate_classroom_profit(replace(CLASSROOM, refund_minor=95000)).contribution_rate is None
    )
    assert (
        calculate_sku_profit([replace(ORDER, currency="EUR")], {"o1": FX}).contribution_profit
        is None
    )
    values = replace(CLASSROOM, advertising_fee_minor=None)
    assert calculate_classroom_profit(values).contribution_profit is None
    with pytest.raises(ProfitDomainError):
        calculate_sku_profit([ORDER, ORDER], {"o1": FX})


def test_reconciliation_matches_gross_uses_traceable_refs_and_preserves_ar_unknowns() -> None:
    """ACC-031：分别保留毛额、差额、费率证据及收款未知状态。"""
    result = reconcile_receivables([ORDER], [AR], JAN)
    (row,) = result.rows
    assert row.status is ReconciliationStatus.DIFFERENCE
    assert (row.expected, row.actual, row.difference) == (
        Decimal("20.56"),
        Decimal("20.50"),
        Decimal("0.06"),
    )
    assert row.key.order_sn == "SO-1" and row.key.period == JAN
    assert row.orders[0].record_id == "o1" and row.receivables[0].record_id == "ar1"
    assert row.receivables[0].recorded_paid is None
    assert row.fee_rate_version is None and row.hypothesis and row.next_evidence
    (matched,) = reconcile_receivables(
        [ORDER], [replace(AR, due_amount=Decimal("20.56"))], JAN
    ).rows
    assert matched.status is ReconciliationStatus.MATCHED
    assert matched.receivables[0].balance is None


@pytest.mark.parametrize(
    "ar",
    [
        replace(AR, currency="EUR", transaction_type="sales_order"),
        replace(AR, transaction_type="adjustment"),
        replace(AR, period=AccountingPeriod(date(2026, 1, 1), date(2026, 1, 15))),
    ],
)
def test_reconciliation_preserves_currency_type_and_explicit_period(ar: AccountReceivable) -> None:
    """四要素有一项不同就分列为两个方向的未匹配记录。"""
    result = reconcile_receivables([ORDER], [ar], JAN)
    assert {row.status for row in result.rows} == {
        ReconciliationStatus.UNMATCHED_EXPECTED,
        ReconciliationStatus.UNMATCHED_ACTUAL,
    }
    assert all(row.difference is None for row in result.rows)


def test_reconciliation_outside_period_refunds_duplicates_and_missing_amount() -> None:
    """跨期排除，退款分流，行膨胀与缺项单独核查。"""
    future = replace(AR, record_id="future", period=FEB)
    out = reconcile_receivables([ORDER], [future], JAN)
    assert [row.status for row in out.rows] == [ReconciliationStatus.UNMATCHED_EXPECTED]
    refund_order = replace(ORDER, economics=replace(ORDER.economics, refund_minor=1))
    for order, ars, status in (
        (refund_order, [AR], ReconciliationStatus.REFUND),
        (ORDER, [AR, replace(AR, record_id="ar2")], ReconciliationStatus.ROW_EXPANSION),
        (ORDER, [replace(AR, due_amount=None)], ReconciliationStatus.INCOMPLETE),
        (ORDER, [replace(AR, due_amount=Decimal("-1"))], ReconciliationStatus.INCOMPLETE),
        (replace(ORDER, economics=None), [AR], ReconciliationStatus.INCOMPLETE),
    ):
        (row,) = reconcile_receivables([order], ars, JAN).rows
        assert row.status is status and row.difference is None
    (matched,) = reconcile_receivables(
        [ORDER], [replace(AR, due_amount=Decimal("20.56"), period=None)], JAN
    ).rows
    assert matched.status is ReconciliationStatus.MATCHED and matched.difference == Decimal(0)
    incomplete = reconcile_receivables([], [replace(AR, order_sn=None)], JAN).rows[0]
    assert incomplete.status is ReconciliationStatus.INCOMPLETE
    assert incomplete.key.transaction_type == "sales_order" and incomplete.key.period == JAN
    foreign = reconcile_receivables(
        [], [replace(AR, transaction_type="sales_order", period=FEB)], JAN
    )
    assert foreign.rows == ()


def test_reconciliation_sorts_exact_difference_then_evidence_and_deadline() -> None:
    """同币种先比实际精度的绝对差额，再看证据与解决期限。"""
    orders = [replace(ORDER, record_id=str(i), order_sn=f"SO-{i}") for i in range(1, 5)]
    ars = [
        replace(AR, due_amount=Decimal("20.555")),
        replace(AR, record_id="ar2", order_sn="SO-2", due_amount=Decimal("20.554")),
        replace(
            AR,
            record_id="ar3",
            order_sn="SO-3",
            due_amount=Decimal("20.555"),
            evidence_status="matched",
            voucher_ids=("v3",),
        ),
        replace(
            AR,
            record_id="ar4",
            order_sn="SO-4",
            due_amount=Decimal("20.555"),
            evidence_status="matched",
            voucher_ids=("v4",),
            resolution_due_on=JAN.start,
        ),
    ]
    rows = reconcile_receivables(orders, ars, JAN, usd_fx_rates={"USD": FX}).rows
    assert [row.key.order_sn for row in rows] == ["SO-2", "SO-4", "SO-3", "SO-1"]
    assert round_display(rows[0].difference) == round_display(rows[-1].difference)
    assert rows[1].resolution_due_on == JAN.start


def test_snapshot_version_uses_lineage_max_and_rejects_invalid_input() -> None:
    """FR-054 领域基础：同一快照链以最大序号为基准。"""
    assert next_snapshot_version([]) == 1
    assert next_snapshot_version([4, 1, 2]) == 5
    with pytest.raises(ProfitDomainError):
        next_snapshot_version([0])


def test_four_caliber_definitions_cover_order_cash_profit_and_settlement() -> None:
    """ACC-027：四类口径独立定义，并各自说明证据来源。"""
    assert [item.key for item in CALIBER_DEFINITIONS] == [
        "order_amount",
        "net_cash_received",
        "contribution_profit",
        "settlement",
    ]
    assert all(
        item.label and item.definition and item.evidence_source for item in CALIBER_DEFINITIONS
    )


def test_unknown_fee_or_missing_economics_does_not_become_zero() -> None:
    """未知扣费不按零计算，缺经济明细时不输出部分结算汇总。"""
    assert (
        calculate_classroom_profit(replace(CLASSROOM, platform_fee_minor=None)).contribution_profit
        is None
    )
    with pytest.raises(ProfitDomainError):
        calculate_classroom_profit(replace(CLASSROOM, advertising_fee_minor=-1))
    result = calculate_sku_profit(
        [ORDER, replace(ORDER, record_id="o2", economics=None)], {"o1": FX}
    )
    assert result.settlement is None and result.net_cash_received is None


def test_real_bridge_subtracts_refund_once_and_keeps_deduction_line() -> None:
    """真实口径退款只经净销售扣除一次，不在扣费表重复扣减。"""
    refunded = replace(ORDER, economics=OrderEconomics(2056, 308, 500, 1248, 7000))
    result = calculate_sku_profit([refunded], {"o1": FX})
    assert result.order_amount == Decimal("20.56")
    assert result.net_sales == Decimal("15.56")
    assert result.contribution_profit == Decimal("2.48")
    assert result.contribution_rate == Decimal("2.48") / Decimal("15.56")
    lines = {line.key: line for line in result.deductions}
    assert lines["refund"].amount == Decimal("5.00")
    assert lines["refund"].status is DeductionStatus.DEDUCTED
    assert "不重复" in lines["refund"].reason


def test_real_bridge_allows_negative_settlement_from_full_refund_fee() -> None:
    """真实数据恒等式结算额可为负：gross - fee - refund 可为负，不应阻断整批利润桥。"""
    full_refund = SalesOrder(
        "o2",
        "SO-2",
        "USD",
        date(2026, 1, 5),
        OrderEconomics(4998, 29, 4998, -29, 0),
    )
    result = calculate_sku_profit([full_refund], {"o2": FX})
    assert result.order_amount == Decimal("49.98")
    assert result.net_sales == Decimal("0")
    assert result.contribution_profit == Decimal("-0.29")
    assert result.contribution_rate is None
    assert result.settlement == Decimal("-0.29")
    assert "nonpositive_net_sales" in {issue.code for issue in result.issues}
    negative_gross = replace(ORDER, economics=OrderEconomics(-1, 0, 0, 0, 0))
    with pytest.raises(ProfitDomainError):
        calculate_sku_profit([negative_gross], {"o1": FX})


def test_g4_settlement_identity_self_check_emits_warning_without_blocking() -> None:
    """G4：economics 恒等式 settlement=gross-fee-refund 不成立时产出 warning 且不阻断计算。"""
    matched = calculate_sku_profit([ORDER], {"o1": FX})
    assert all(issue.code != "settlement_identity_mismatch" for issue in matched.issues)

    mismatched = replace(
        ORDER,
        economics=OrderEconomics(2056, 308, 0, 1700, 7000),
    )
    result = calculate_sku_profit([mismatched], {"o1": FX})
    issues = [issue for issue in result.issues if issue.code == "settlement_identity_mismatch"]
    assert len(issues) == 1
    issue = issues[0]
    assert issue.record_id == "o1"
    assert "48" in issue.message
    # 不阻断利润桥计算（金额与贡献利润照常输出）
    assert result.order_amount == Decimal("20.56")
    assert result.net_sales == Decimal("20.56")
    assert result.contribution_profit is not None
    assert result.settlement == Decimal("17.00")


def test_g5_reconciliation_propagates_evidence_status_and_flags_mismatch_matched_rows() -> None:
    """G5：应收证据状态透传到对账行；mismatch 的 MATCHED 行附「待核实」但差额不变。"""
    from contexts.profit_recon.domain.explanation import build_reconciliation_assumptions

    matched_ar = AccountReceivable(
        "ar1", "SO-1", "USD", Decimal("20.56"), "sales-orders", evidence_status="matched"
    )
    normal = reconcile_receivables([ORDER], [matched_ar], JAN).rows[0]
    assert normal.status is ReconciliationStatus.MATCHED
    assert normal.evidence_status == "matched"
    assert normal.hypothesis == ""
    assert "mismatch" not in (normal.confirmed_cause or "")

    mismatch_ar = replace(matched_ar, record_id="ar2", evidence_status="mismatch")
    mismatch = reconcile_receivables([ORDER], [mismatch_ar], JAN)
    row = mismatch.rows[0]
    assert row.status is ReconciliationStatus.MATCHED
    assert row.difference == Decimal(0)
    assert row.expected == Decimal("20.56")
    assert row.actual == Decimal("20.56")
    assert row.evidence_status == "mismatch"
    assert "应收证据状态 mismatch，待核实" in row.hypothesis
    assert "应收证据状态 mismatch，待核实" in (row.confirmed_cause or "")

    assumptions = build_reconciliation_assumptions(mismatch.rows)
    assert len(assumptions) == 1
    assert assumptions[0].status == "pending_confirmation"
    assert "应收证据状态 mismatch，待核实" in assumptions[0].hypothesis

    # 仅有应收（无订单预期）的行同样透传证据状态
    orphan_ar = AccountReceivable(
        "ar3", "SO-9", "USD", Decimal("10.00"), "sales-orders", evidence_status="mismatch"
    )
    orphan = reconcile_receivables([], [orphan_ar], JAN).rows[0]
    assert orphan.status is ReconciliationStatus.UNMATCHED_ACTUAL
    assert orphan.evidence_status == "mismatch"


def test_g6_non_usd_reconciliation_incomplete_states_missing_fx_source() -> None:
    """G6：非 USD 且无合规汇率来源时维持 INCOMPLETE，并明确说明数据源限制。"""
    order = SalesOrder(
        "o-cny",
        "SO-C",
        "CNY",
        date(2026, 1, 5),
        OrderEconomics(10000, 1000, 0, 9000, 0),
    )
    ar = AccountReceivable("ar-cny", "SO-C", "CNY", Decimal("100.00"), "sales-orders")
    result = reconcile_receivables([order], [ar], JAN)
    row = result.rows[0]
    assert row.status is ReconciliationStatus.INCOMPLETE
    assert row.expected is None and row.actual is None and row.difference is None
    assert "缺少该币种相对 USD 的历史汇率来源" in row.hypothesis
    assert "ERP" in row.hypothesis
    assert "不伪造" in row.next_evidence or "合规" in row.next_evidence
