"""利润与对账 P2 领域测试（FR-054/055/056，离线）。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from contexts.profit_recon.domain.diff import build_refresh_changes
from contexts.profit_recon.domain.explanation import (
    MODEL_BOUNDARY,
    build_bridge_assumptions,
    build_reconciliation_assumptions,
    guard_explanation,
)
from contexts.profit_recon.domain.models import (
    AccountingPeriod,
    AccountReceivable,
    MatchKey,
    ProfitIssue,
    ReconciliationRow,
    ReconciliationStatus,
    SalesOrder,
)

PERIOD = AccountingPeriod(date(2026, 1, 1), date(2026, 1, 31))
ORDER = SalesOrder("501", "SO-1", "USD", date(2026, 1, 5))
AR = AccountReceivable("9001", "SO-1", "USD", Decimal("20.50"), "sales-orders")


def _row(status, order_sn="SO-1", difference=None):
    return ReconciliationRow(
        status=status,
        key=MatchKey(order_sn, "sales_order", "USD", PERIOD),
        expected=Decimal("20.56"),
        actual=Decimal("20.50"),
        difference=difference,
        orders=(ORDER,),
        receivables=(AR,),
        hypothesis="订单毛额与应收金额存在差异，原因待核实"
        if status is not ReconciliationStatus.MATCHED
        else "",
        next_evidence="核对应收明细、原单金额与调整凭证，并由财务确认差异原因",
        evidence_complete=False,
    )


def test_guard_explanation_replaces_unsupported_claims_and_keeps_negations() -> None:
    """FR-055：无证据因果/结论句被替换，否定语境与事实句保留。"""
    unsafe = "差异 0.06 美元。由于平台错误导致应收偏低，平台多收费。"
    result = guard_explanation(unsafe)
    assert result.guarded is True
    assert "差异 0.06 美元。" in result.text
    assert "平台错误" not in result.text and "平台多收费" not in result.text
    assert "平台错误" in result.replaced_claims
    assert "待验证假设" in result.text

    safe_negation = "对账相符不代表已收款或已到账，不得认定平台多收费。"
    safe = guard_explanation(safe_negation)
    assert safe.guarded is False and safe.text == safe_negation
    assert safe.replaced_claims == ()

    clean = "订单 SO-1 预期 20.56，实际 20.50，差额 0.06，原因待核实。"
    clean_result = guard_explanation(clean)
    assert clean_result.guarded is False and clean_result.text == clean


def test_reconciliation_assumptions_are_traceable_and_skip_matched_rows() -> None:
    """FR-056：差异行生成可定位假设，已证实原因标 confirmed_fact。"""
    confirmed = ReconciliationRow(
        status=ReconciliationStatus.INCOMPLETE,
        key=MatchKey("SO-2", "sales_order", "USD", PERIOD),
        expected=None,
        actual=Decimal("10.00"),
        difference=None,
        hypothesis="应收记录的订单号、币种、来源或金额不完整",
        next_evidence="补齐缺失的应收记录字段并核实凭证",
        evidence_complete=False,
        confirmed_cause="已由财务核实",
    )
    items = build_reconciliation_assumptions(
        [
            _row(ReconciliationStatus.DIFFERENCE, difference=Decimal("0.06")),
            _row(ReconciliationStatus.MATCHED),
            confirmed,
        ]
    )
    assert len(items) == 2
    first = items[0]
    assert first.source_type == "reconciliation"
    assert first.status == "pending_confirmation"
    assert first.assumption_key.startswith(
        "reconciliation|difference|SO-1|USD|2026-01-01|2026-01-31"
    )
    assert first.order_sn == "SO-1"
    assert first.order_record_ids == ("501",) and first.receivable_record_ids == ("9001",)
    assert (first.expected, first.actual, first.difference) == ("20.56", "20.50", "0.06")
    assert first.confirmed_cause is None
    assert items[1].status == "confirmed_fact"
    assert items[1].confirmed_cause == "已由财务核实"


def test_bridge_assumptions_map_issues_and_dedupe() -> None:
    """利润桥数据问题生成待验证假设，按问题代码+记录键去重。"""
    issues = [
        ProfitIssue("missing_fx", "缺少有效单据汇率、来源或日期", "501"),
        ProfitIssue("missing_fx", "缺少有效单据汇率、来源或日期", "501"),
        ProfitIssue("missing_economics", "缺少经济明细，停止完整口径计算", "502"),
    ]
    items = build_bridge_assumptions(issues)
    assert len(items) == 2
    assert items[0].assumption_key == "profit_bridge|missing_fx|501"
    assert items[0].source_type == "profit_bridge"
    assert items[0].order_record_ids == ("501",)
    assert "历史汇率" in items[0].next_evidence
    assert items[0].status == "pending_confirmation"
    assert items[1].assumption_key == "profit_bridge|missing_economics|502"
    assert "经济明细" in items[1].next_evidence


def test_refresh_changes_for_bridge_reconciliation_and_sensitivity() -> None:
    """FR-054：回刷变化包含指标差值、对账行增删改与敏感性因素变化。"""
    bridge = build_refresh_changes(
        "profit_bridge",
        {
            "orderAmount": "20.56",
            "netSales": "20.56",
            "contributionProfit": "7.48",
            "contributionRate": "0.36",
            "settlement": "17.48",
        },
        {
            "orderAmount": "20.56",
            "netSales": "20.56",
            "contributionProfit": "9.48",
            "contributionRate": "0.46",
            "settlement": "17.48",
        },
    )
    changes = {item["key"]: item for item in bridge["changes"]}
    assert changes["contributionProfit"]["previous"] == "7.48"
    assert changes["contributionProfit"]["current"] == "9.48"
    assert changes["contributionProfit"]["delta"] == "2.00"
    assert "rowsAdded" not in bridge

    previous_rows = [
        {
            "status": "difference",
            "key": {
                "orderSn": "SO-1",
                "transactionType": "sales_order",
                "currency": "USD",
                "period": {"start": "2026-01-01", "end": "2026-01-31"},
            },
            "expected": "20.56",
            "actual": "20.50",
            "difference": "0.06",
            "orderRecordIds": ["501"],
            "receivableRecordIds": ["9001"],
        },
        {
            "status": "matched",
            "key": {
                "orderSn": "SO-2",
                "transactionType": "sales_order",
                "currency": "USD",
                "period": {"start": "2026-01-01", "end": "2026-01-31"},
            },
            "expected": "10.00",
            "actual": "10.00",
            "difference": "0.00",
            "orderRecordIds": ["502"],
            "receivableRecordIds": ["9002"],
        },
    ]
    current_rows = [
        {
            "status": "matched",
            "key": {
                "orderSn": "SO-1",
                "transactionType": "sales_order",
                "currency": "USD",
                "period": {"start": "2026-01-01", "end": "2026-01-31"},
            },
            "expected": "20.50",
            "actual": "20.50",
            "difference": "0.00",
            "orderRecordIds": ["501"],
            "receivableRecordIds": ["9001"],
        },
        {
            "status": "unmatched_expected",
            "key": {
                "orderSn": "SO-3",
                "transactionType": "sales_order",
                "currency": "USD",
                "period": {"start": "2026-01-01", "end": "2026-01-31"},
            },
            "expected": "30.00",
            "actual": None,
            "difference": None,
            "orderRecordIds": ["503"],
            "receivableRecordIds": [],
        },
    ]
    recon = build_refresh_changes(
        "reconciliation",
        {"summary": {"total": 2, "matched": 1, "difference": 1}, "rows": previous_rows},
        {"summary": {"total": 2, "matched": 1, "difference": 0}, "rows": current_rows},
    )
    assert [item["orderSn"] for item in recon["rowsAdded"]] == ["SO-3"]
    assert [item["orderSn"] for item in recon["rowsRemoved"]] == ["SO-2"]
    changed = recon["rowsChanged"][0]
    assert changed["orderSn"] == "SO-1"
    assert changed["previousStatus"] == "difference" and changed["currentStatus"] == "matched"
    summary = {item["key"]: item for item in recon["changes"]}
    assert summary["difference"]["delta"] == "-1"

    sensitivity = build_refresh_changes(
        "sensitivity",
        {
            "baseline": {"contributionProfit": "7.48"},
            "rows": [{"factor": "advertising", "delta": "50", "adjustedProfit": "-42.52"}],
        },
        {
            "baseline": {"contributionProfit": "9.48"},
            "rows": [{"factor": "advertising", "delta": "50", "adjustedProfit": "-40.52"}],
        },
    )
    factor_change = sensitivity["factorChanges"][0]
    assert factor_change["factor"] == "advertising"
    assert factor_change["previousAdjustedProfit"] == "-42.52"
    assert factor_change["currentAdjustedProfit"] == "-40.52"
    assert factor_change["adjustedProfitDelta"] == "2.00"
    assert {item["key"]: item for item in sensitivity["changes"]}["contributionProfit"][
        "delta"
    ] == "2.00"
    assert MODEL_BOUNDARY["readOnly"] is True
    assert MODEL_BOUNDARY["canInitiateDispute"] is False
    assert MODEL_BOUNDARY["canModifyLedger"] is False
    assert MODEL_BOUNDARY["canModifyRefund"] is False
    assert MODEL_BOUNDARY["statement"]


def test_guard_explanation_handles_english_claims_and_negations() -> None:
    """守卫覆盖英文无证据结论表述，并保留英文否定语境与未命中句子。"""
    unsafe = (
        "The difference is 0.06 USD. "
        "The platform error caused an overcharge, and payment has been received."
    )
    result = guard_explanation(unsafe)
    assert result.guarded is True
    assert "The difference is 0.06 USD." in result.text
    lowered = result.text.lower()
    for term in ("platform error", "overcharge", "payment has been received"):
        assert term not in lowered
    assert "platform error" in result.replaced_claims
    assert "overcharge" in result.replaced_claims
    assert "payment has been received" in result.replaced_claims
    assert "待验证假设" in result.text

    safe = (
        "The evidence does not support platform overcharge and is not a platform error. "
        "No cost has been reversed, and payment has not been received."
    )
    safe_result = guard_explanation(safe)
    assert safe_result.guarded is False and safe_result.text == safe
    assert safe_result.replaced_claims == ()

    mixed = "差异 0.06 美元。Platform error caused overcharge. 其余事实不变。"
    mixed_result = guard_explanation(mixed)
    assert mixed_result.guarded is True
    assert "差异 0.06 美元。" in mixed_result.text
    assert "其余事实不变。" in mixed_result.text
    assert "platform error" not in mixed_result.text.lower()
    assert "overcharge" not in mixed_result.text.lower()


def test_n2_profit_guard_mixed_case_claims_replaced_with_canonical_terms() -> None:
    """N2：利润守卫对混合大小写无证据表述同样整句替换，replaced_claims 返回词表原词。"""
    unsafe = (
        "差异 0.06 美元。Platform Error caused OverCharge; "
        "PAYMENT HAS BEEN RECEIVED; Cost Has Been Reversed. 其余事实不变。"
    )
    result = guard_explanation(unsafe)
    assert result.guarded is True
    assert "差异 0.06 美元。" in result.text
    assert "其余事实不变。" in result.text
    lowered = result.text.lower()
    for term in (
        "platform error",
        "overcharge",
        "payment has been received",
        "cost has been reversed",
    ):
        assert term not in lowered
    assert {
        "platform error",
        "overcharge",
        "payment has been received",
        "cost has been reversed",
    } <= set(result.replaced_claims)
    assert "待验证假设" in result.text
