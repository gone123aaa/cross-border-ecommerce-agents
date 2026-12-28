"""利润与对账 P1 应用层服务测试（Fake ERP + 临时 SQLite，不触网）。"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock

import pytest

from contexts.profit_recon.application.errors import ProfitReconValidationError
from contexts.profit_recon.application.service import ProfitReconService
from contexts.profit_recon.domain.evidence import SalesReturn
from contexts.profit_recon.domain.models import (
    AccountReceivable,
    HistoricalFx,
    OrderEconomics,
    SalesOrder,
    SensitivityAdjustment,
)
from contexts.profit_recon.infrastructure.fake_data_adapter import FakeProfitErpAdapter
from contexts.profit_recon.infrastructure.repositories import SqlProfitAnalysisRepository
from tests.api.api_support import make_settings, prepare_session_factory

START = date(2026, 1, 1)
END = date(2026, 1, 31)
FX = HistoricalFx(Decimal("7"), date(2026, 1, 5), "order_economics")
ORDER_A = SalesOrder(
    "501",
    "SO-1",
    "USD",
    date(2026, 1, 5),
    OrderEconomics(2056, 308, 0, 1748, 7000),
    sku="SKU-A",
)
ORDER_B = SalesOrder(
    "502",
    "SO-2",
    "USD",
    date(2026, 1, 6),
    OrderEconomics(10000, 1000, 0, 9000, 7000),
    sku="SKU-B",
)
RETURN_ROW = SalesReturn(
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


@pytest.fixture
def env(tmp_path: Path):
    engine, factory = prepare_session_factory(f"sqlite:///{tmp_path / 'p1.db'}")
    settings = make_settings(
        tmp_path,
        profit_max_orders=10,
        profit_max_skus=5,
        profit_bridge_max_days=31,
        profit_reconciliation_max_days=31,
    )
    try:
        yield engine, factory, settings
    finally:
        engine.dispose()


def _service(factory, settings, erp, id_factory=None):
    session = factory()
    repo = SqlProfitAnalysisRepository(session)
    kwargs = {"id_factory": id_factory} if id_factory is not None else {}
    return ProfitReconService(settings=settings, erp=erp, repository=repo, **kwargs), session


def test_profit_bridge_multi_sku_rows_total_report_and_evidence(env) -> None:
    """FR-046/047/051/052：多 SKU 分行与合计、报表穿透、争议证据、退款证据。"""
    _engine, factory, settings = env
    erp = FakeProfitErpAdapter(
        orders=[ORDER_A, ORDER_B],
        fx_by_order={"501": FX, "502": FX},
        sales_report={
            "source_count": 2,
            "metrics": [{"key": "contribution_profit", "value": "123.45"}],
            "summary": {"headers": [], "rows": []},
        },
        return_evidence=[RETURN_ROW],
    )
    service, session = _service(factory, settings, erp, id_factory=lambda: "p1-1")
    try:
        record = service.run_profit_bridge(
            skus=["SKU-A", "SKU-B"], start=START, end=END, actor="finance"
        )
        result = record.result
        per_sku = {row["sku"]: row for row in result["perSku"]}
        assert list(per_sku) == ["SKU-A", "SKU-B"]
        assert per_sku["SKU-A"]["netSales"] == "20.56"
        assert per_sku["SKU-A"]["contributionProfit"] == "7.48"
        assert per_sku["SKU-B"]["netSales"] == "100"
        assert per_sku["SKU-B"]["contributionProfit"] == "80"
        assert all(row["complete"] is True for row in per_sku.values())

        total = result["total"]
        assert total["skuCount"] == 2
        assert total["netSales"] == "120.56"
        assert total["contributionProfit"] == "87.48"
        assert total["contributionRate"] == str(Decimal("87.48") / Decimal("120.56"))
        assert total["issues"] == []

        penetration = result["reportPenetration"]
        assert penetration["available"] is True
        assert penetration["report"]["sourceCount"] == 2
        assert penetration["missingEconomicsCount"] == 0
        assert penetration["missingEconomicsRecordIds"] == []
        assert penetration["feeCoverage"][0]["key"] == "combined_fee"
        assert "不能直接对比" in penetration["caliberDifference"]
        report_calls = [call for call in erp.calls if call[0] == "fetch_sales_report"]
        assert report_calls and report_calls[0][2]["kind"] == "profit"
        assert report_calls[0][2]["sku"] is None

        fee_block = result["feeDisputeEvidence"]
        assert fee_block["status"] == "pending_verification"
        assert "不认定平台多收费" in fee_block["disclaimer"]
        assert [item["transactionId"] for item in fee_block["items"]] == ["501", "502"]
        assert fee_block["items"][0]["amount"] == "3.08"
        assert fee_block["items"][0]["region"] == "待补"
        assert fee_block["items"][0]["status"] == "待核对"

        refund_block = result["refundCostEvidence"]
        assert refund_block["status"] == "no_returns"
        assert refund_block["autoReversedCost"] is False
        assert refund_block["items"] == []
        assert [call for call in erp.calls if call[0] == "fetch_return_evidence"] == []
    finally:
        session.close()


def test_refund_evidence_queries_refund_flagged_order_ids(env) -> None:
    """FR-052：仅对有退款标记的订单按 order_id 查退货证据并映射待补字段。"""
    _engine, factory, settings = env
    refund_order = replace(ORDER_A, economics=OrderEconomics(2056, 308, 500, 1248, 7000))
    erp = FakeProfitErpAdapter(
        orders=[refund_order], fx_by_order={"501": FX}, return_evidence=[RETURN_ROW]
    )
    service, session = _service(factory, settings, erp, id_factory=lambda: "p1-refund")
    try:
        record = service.run_profit_bridge(
            skus=["SKU-A"], start=START, end=END, actor="finance"
        )
        assert record.result["netSales"] == "15.56"
        assert record.result["contributionProfit"] == "2.48"
        refund_block = record.result["refundCostEvidence"]
        assert refund_block["status"] == "needs_evidence"
        assert refund_block["autoReversedCost"] is False
        assert refund_block["missingEvidenceCount"] == 1
        assert refund_block["items"][0]["returnNo"] == "R-1"
        assert refund_block["items"][0]["costReversal"] == "待补证据"
        assert refund_block["items"][0]["inspectionRecord"] == "待补"
        return_calls = [call for call in erp.calls if call[0] == "fetch_return_evidence"]
        assert return_calls == [("fetch_return_evidence", (("501",),), {})]
    finally:
        session.close()


def test_profit_bridge_lists_missing_economics_and_degrades_evidence(env) -> None:
    """缺经济明细保留范围说明；报表/退货接口异常降级但不阻断主结果。"""
    _engine, factory, settings = env
    missing = SalesOrder("m1", "SO-M1", "USD", date(2026, 1, 5), None, sku="SKU-A")
    refunded = SalesOrder(
        "r2",
        "SO-R2",
        "USD",
        date(2026, 1, 5),
        OrderEconomics(1000, 100, 300, 600, 7000),
        sku="SKU-A",
    )
    erp = FakeProfitErpAdapter(orders=[missing, refunded], fx_by_order={})
    erp.fetch_sales_report = Mock(side_effect=RuntimeError("report down"))
    erp.fetch_return_evidence = Mock(side_effect=RuntimeError("returns down"))
    service, session = _service(factory, settings, erp, id_factory=lambda: "p1-2")
    try:
        record = service.run_profit_bridge(skus=["SKU-A"], start=START, end=END, actor="buyer")
        result = record.result
        penetration = result["reportPenetration"]
        assert penetration["available"] is False
        assert "RuntimeError" in penetration["message"]
        assert penetration["missingEconomicsCount"] == 1
        assert penetration["missingEconomicsRecordIds"] == ["m1"]
        assert penetration["requiredOrderScope"]["recordIds"] == ["m1"]
        assert result["feeDisputeEvidence"]["items"][0]["amount"] == "待补"
        refund_block = result["refundCostEvidence"]
        assert refund_block["status"] == "unavailable"
        assert "RuntimeError" in refund_block["message"]
        assert refund_block["autoReversedCost"] is False
        assert "missing_economics" in {issue["code"] for issue in result["issues"]}
    finally:
        session.close()


def test_reconciliation_includes_fee_dispute_and_refund_evidence(env) -> None:
    """对账差异行生成待核对证据清单，退款证据无记录时显式标注。"""
    _engine, factory, settings = env
    order = SalesOrder(
        "501",
        "SO-1",
        "USD",
        date(2026, 1, 5),
        OrderEconomics(2056, 308, 0, 1748, 7000),
    )
    erp = FakeProfitErpAdapter(
        orders=[order],
        fx_by_order={"501": FX},
        receivables=[AccountReceivable("9001", "SO-1", "USD", Decimal("20.50"), "sales-orders")],
    )
    service, session = _service(factory, settings, erp, id_factory=lambda: "p1-3")
    try:
        record = service.run_reconciliation(skus=["SKU-A"], start=START, end=END, actor="finance")
        result = record.result
        fee_block = result["feeDisputeEvidence"]
        assert fee_block["status"] == "pending_verification"
        assert len(fee_block["items"]) == 1
        item = fee_block["items"][0]
        assert item["transactionId"] == "501,9001"
        assert item["orderSn"] == "SO-1"
        assert item["calculatedDifference"] == "0.06"
        assert item["feeRateVersion"] == "待补"
        assert "不认定平台多收费" in item["note"]
        refund_block = result["refundCostEvidence"]
        assert refund_block["status"] == "no_returns"
        assert refund_block["items"] == [] and refund_block["missingEvidenceCount"] == 0
        assert refund_block["autoReversedCost"] is False
    finally:
        session.close()


def test_run_sensitivity_defaults_actions_and_refresh(env) -> None:
    """FR-053：默认三因素、自定义变动方向、回刷生成新版本。"""
    _engine, factory, settings = env
    order = SalesOrder(
        "501",
        "SO-1",
        "USD",
        date(2026, 1, 5),
        OrderEconomics(2056, 308, 0, 1748, 7000),
    )
    erp = FakeProfitErpAdapter(orders=[order], fx_by_order={"501": FX})
    ids = iter(["s-1", "s-2", "s-3"])
    service, session = _service(factory, settings, erp, id_factory=lambda: next(ids))
    try:
        first = service.run_sensitivity(skus=["SKU-A"], start=START, end=END, actor="finance")
        assert first.analysis_type == "sensitivity" and first.caliber_version == "sensitivity-v1"
        assert first.result["baseline"]["contributionProfit"] == "7.48"
        assert first.result["baseline"]["netSales"] == "20.56"
        assert [row["factor"] for row in first.result["rows"]] == [
            "advertising",
            "refund",
            "cost",
        ]
        assert all(row["delta"] == "50" for row in first.result["rows"])
        assert all(row["adjustedProfit"] == "-42.52" for row in first.result["rows"])
        assert all(row["profitChange"] == "-50" for row in first.result["rows"])
        assert all(row["direction"] == "increase" for row in first.result["rows"])
        assert len({row["responsibleAction"] for row in first.result["rows"]}) == 3
        assert first.params["adjustments"] == [
            {"factor": "advertising", "delta": "50"},
            {"factor": "refund", "delta": "50"},
            {"factor": "cost", "delta": "50"},
        ]

        custom = service.run_sensitivity(
            skus=["SKU-A"],
            start=START,
            end=END,
            adjustments=[SensitivityAdjustment("refund", Decimal("-20"))],
            actor="finance",
        )
        row = custom.result["rows"][0]
        assert row["factor"] == "refund" and row["delta"] == "-20"
        assert row["direction"] == "decrease" and row["adjustedProfit"] == "27.48"
        assert custom.params["adjustments"] == [{"factor": "refund", "delta": "-20"}]

        erp.fx_by_order = {
            "501": HistoricalFx(Decimal("8.75"), date(2026, 1, 5), "order_economics")
        }
        refreshed = service.refresh_analysis(first.id, actor="finance")
        assert refreshed.version_no == 2 and refreshed.parent_id == first.id
        assert refreshed.result["refreshComparison"]["previous"]["contributionProfit"] == "7.48"
        assert refreshed.result["refreshComparison"]["current"]["contributionProfit"] == "9.48"
    finally:
        session.close()


def test_sensitivity_invalid_adjustments_rejected_before_fetch(env) -> None:
    """非法因素/非有限变动量在取数前拒绝；基准不完整时不输出金额。"""
    _engine, factory, settings = env
    erp = FakeProfitErpAdapter(orders=[ORDER_A], fx_by_order={"501": FX})
    service, session = _service(factory, settings, erp)
    try:
        for adjustments in (
            [SensitivityAdjustment("unknown", Decimal("1"))],
            [SensitivityAdjustment("refund", Decimal("NaN"))],
            [SensitivityAdjustment("refund", Decimal("1"))] * 21,
        ):
            with pytest.raises(ProfitReconValidationError):
                service.run_sensitivity(
                    skus=["SKU-A"], start=START, end=END, adjustments=adjustments, actor="buyer"
                )
        assert erp.calls == []

        broken = FakeProfitErpAdapter(orders=[ORDER_A], fx_by_order={})
        svc2, session2 = _service(factory, settings, broken)
        record = svc2.run_sensitivity(skus=["SKU-A"], start=START, end=END, actor="buyer")
        assert record.result["baseline"]["contributionProfit"] is None
        assert record.result["rows"][0]["adjustedProfit"] is None
        assert "incomplete_baseline" in {issue["code"] for issue in record.result["issues"]}
        session2.close()
    finally:
        session.close()


def test_bridge_skips_fx_lookup_for_orders_missing_economics(env) -> None:
    """缺经济明细的订单不查询历史汇率，保留缺失问题，避免无效调用。"""
    _engine, factory, settings = env
    missing = SalesOrder("m1", "SO-M1", "USD", date(2026, 1, 5), None, sku="SKU-A")
    erp = FakeProfitErpAdapter(
        orders=[missing, ORDER_A],
        fx_by_order={"501": FX},
    )
    service, session = _service(factory, settings, erp, id_factory=lambda: "p1-skip-fx")
    try:
        record = service.run_profit_bridge(
            skus=["SKU-A"], start=START, end=END, actor="finance"
        )
        fx_calls = [call for call in erp.calls if call[0] == "fetch_order_fx"]
        assert fx_calls == [("fetch_order_fx", ("501", "SO-1"), {})]
        assert "missing_economics" in {issue["code"] for issue in record.result["issues"]}
        assert "m1" in record.result["reportPenetration"]["missingEconomicsRecordIds"]
    finally:
        session.close()


def test_g5_and_g6_reconciliation_serializes_evidence_status_and_fx_limitation(
    env, monkeypatch
) -> None:
    """G5/G6：对账行序列化证据状态与 mismatch 待核实语义；非 USD 说明汇率来源限制。"""
    from contexts.profit_recon.application import service as service_module

    _engine, factory, settings = env
    usd_order = SalesOrder(
        "501",
        "SO-1",
        "USD",
        date(2026, 1, 5),
        OrderEconomics(2056, 308, 0, 1748, 7000),
    )
    cny_order = SalesOrder(
        "502",
        "SO-CNY",
        "CNY",
        date(2026, 1, 6),
        OrderEconomics(10000, 1000, 0, 9000, 0),
    )
    erp = FakeProfitErpAdapter(
        orders=[usd_order, cny_order],
        fx_by_order={"501": FX},
        receivables=[
            AccountReceivable(
                "9001",
                "SO-1",
                "USD",
                Decimal("20.56"),
                "sales-orders",
                evidence_status="mismatch",
            ),
            AccountReceivable(
                "9002",
                "SO-CNY",
                "CNY",
                Decimal("100.00"),
                "sales-orders",
                evidence_status="matched",
            ),
        ],
    )
    captured: list[object] = []
    original = service_module.reconcile_receivables

    def spy(orders, receivables, period, usd_fx_rates=None):
        captured.append(usd_fx_rates)
        return original(orders, receivables, period, usd_fx_rates=usd_fx_rates)

    monkeypatch.setattr(service_module, "reconcile_receivables", spy)
    service, session = _service(factory, settings, erp, id_factory=lambda: "p1-g56")
    try:
        record = service.run_reconciliation(skus=["SKU-A"], start=START, end=END, actor="finance")
        rows = {row["key"]["orderSn"]: row for row in record.result["rows"]}

        usd_row = rows["SO-1"]
        assert usd_row["status"] == "matched"
        assert usd_row["evidenceStatus"] == "mismatch"
        assert usd_row["difference"] == "0"
        assert "应收证据状态 mismatch，待核实" in usd_row["hypothesis"]
        assert "应收证据状态 mismatch，待核实" in usd_row["confirmedCause"]

        cny_row = rows["SO-CNY"]
        assert cny_row["status"] == "incomplete"
        assert cny_row["evidenceStatus"] == "matched"
        assert "缺少该币种相对 USD 的历史汇率来源" in cny_row["hypothesis"]

        # G6：服务层留 usd_fx_rates 传参口，目前无合规来源为空，不伪造汇率
        assert captured and all(rates is None for rates in captured)
    finally:
        session.close()
