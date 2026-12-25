"""利润与对账 P2 应用层测试（FR-054/055/056，Fake ERP + 临时 SQLite）。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from contexts.profit_recon.application.errors import ProfitReconValidationError
from contexts.profit_recon.application.service import ProfitReconService
from contexts.profit_recon.domain.models import (
    AccountReceivable,
    HistoricalFx,
    OrderEconomics,
    SalesOrder,
)
from contexts.profit_recon.infrastructure.fake_data_adapter import FakeProfitErpAdapter
from contexts.profit_recon.infrastructure.repositories import SqlProfitAnalysisRepository
from tests.api.api_support import make_settings, prepare_session_factory

START = date(2026, 1, 1)
END = date(2026, 1, 31)
FX = HistoricalFx(Decimal("7"), date(2026, 1, 5), "order_economics")
ORDER = SalesOrder(
    "501",
    "SO-1",
    "USD",
    date(2026, 1, 5),
    OrderEconomics(2056, 308, 0, 1748, 7000),
)


class FakeLLM:
    def __init__(self, text="默认解释", error=None):
        self.text = text
        self.error = error
        self.calls = []

    def chat(self, system_prompt: str, user_prompt: str) -> str:
        self.calls.append((system_prompt, user_prompt))
        if self.error is not None:
            raise self.error
        return self.text


@pytest.fixture
def env(tmp_path: Path):
    engine, factory = prepare_session_factory(f"sqlite:///{tmp_path / 'p2.db'}")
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


def _service(factory, settings, erp, llm=None, id_factory=None):
    session = factory()
    repo = SqlProfitAnalysisRepository(session)
    kwargs = {}
    if id_factory is not None:
        kwargs["id_factory"] = id_factory
    return ProfitReconService(
        settings=settings, erp=erp, repository=repo, llm=llm, **kwargs
    ), session


def _erp_with_difference():
    return FakeProfitErpAdapter(
        orders=[ORDER],
        fx_by_order={"501": FX},
        receivables=[AccountReceivable("9001", "SO-1", "USD", Decimal("20.50"), "sales-orders")],
    )


def test_explain_guards_llm_output_and_saves_evidence(env) -> None:
    """FR-055：模型无证据因果句被替换，并保存证据定位与假设键。"""
    _engine, factory, settings = env
    unsafe = FakeLLM(text="差异 0.06 美元。由于平台错误导致应收偏低，平台多收费。")
    ids = iter(["p2-e1", "p2-e2"])
    service, session = _service(
        factory, settings, _erp_with_difference(), llm=unsafe, id_factory=lambda: next(ids)
    )
    try:
        record = service.run_reconciliation(skus=["SKU-A"], start=START, end=END, actor="finance")
        assert record.result["modelBoundary"]["readOnly"] is True
        assert record.result["modelBoundary"]["canModifyLedger"] is False
        assert len(record.result["assumptions"]) == 1
        assumption_key = record.result["assumptions"][0]["assumptionKey"]
        assert record.result["assumptions"][0]["status"] == "pending_confirmation"

        explained = service.explain_analysis(record.id, actor="finance")
        explanation = explained.result["explanation"]
        assert explanation["mode"] == "llm" and explanation["guarded"] is True
        assert "差异 0.06 美元。" in explanation["text"]
        assert "平台错误" not in explanation["text"] and "平台多收费" not in explanation["text"]
        assert "平台错误" in explanation["replacedClaims"]
        assert "platform" not in explanation["text"].lower()
        assert "orderSn:SO-1" in explanation["evidenceRefs"]
        assert "order:501" in explanation["evidenceRefs"]
        assert "receivable:9001" in explanation["evidenceRefs"]
        assert explanation["assumptionKeys"] == [assumption_key]
        assert "待验证假设" in explanation["text"]

        safe_llm = FakeLLM(text="订单 SO-1 预期 20.56，实际 20.50，差额 0.06，原因待核实。")
        safe_service, session2 = _service(factory, settings, _erp_with_difference(), llm=safe_llm)
        second = service.run_reconciliation(skus=["SKU-A"], start=START, end=END, actor="finance")
        safe_explained = safe_service.explain_analysis(second.id, actor="finance")
        safe = safe_explained.result["explanation"]
        assert safe["mode"] == "llm" and safe["guarded"] is False
        assert safe["replacedClaims"] == []
        assert safe["text"] == safe_llm.text
        session2.close()
    finally:
        session.close()


def test_deterministic_explanation_locates_differences_and_assumptions(env) -> None:
    """无模型时确定性解释包含差异定位与待验证假设，不冒充已证实原因。"""
    _engine, factory, settings = env
    service, session = _service(
        factory, settings, _erp_with_difference(), id_factory=lambda: "p2-e3"
    )
    try:
        record = service.run_reconciliation(skus=["SKU-A"], start=START, end=END, actor="buyer")
        explained = service.explain_analysis(record.id, actor="buyer")
        explanation = explained.result["explanation"]
        assert explanation["mode"] == "deterministic" and explanation["guarded"] is False
        assert "SO-1" in explanation["text"]
        assert "待验证假设" in explanation["text"]
        assert "orderSn:SO-1" in explanation["evidenceRefs"]
        assert explanation["replacedClaims"] == []
    finally:
        session.close()


def test_confirm_assumptions_by_key_and_rejects_unknown(env) -> None:
    """FR-056：按假设键财务确认后形成业务结论状态，未知键拒绝。"""
    _engine, factory, settings = env
    ids = iter(["p2-c1", "p2-c2"])
    service, session = _service(
        factory, settings, _erp_with_difference(), id_factory=lambda: next(ids)
    )
    try:
        record = service.run_reconciliation(skus=["SKU-A"], start=START, end=END, actor="finance")
        key = record.result["assumptions"][0]["assumptionKey"]
        with pytest.raises(ProfitReconValidationError):
            service.confirm_analysis(
                record.id, actor="finance", confirmed_hypothesis_keys=[key, "missing"]
            )
        with pytest.raises(ProfitReconValidationError):
            service.confirm_analysis(record.id, actor="finance", confirmed_hypothesis_keys="bad")
        confirmed = service.confirm_analysis(
            record.id, actor="finance", note="已核实差异原因", confirmed_hypothesis_keys=[key, key]
        )
        assumption = confirmed.result["assumptions"][0]
        assert assumption["status"] == "confirmed"
        assert assumption["confirmedBy"] == "finance" and assumption["confirmedAt"]
        confirmation = confirmed.result["confirmation"]
        assert confirmation["status"] == "confirmed"
        assert confirmation["confirmedHypothesisKeys"] == [key]
        assert confirmation["confirmedHypotheses"][0]["hypothesis"]
        assert confirmation["confirmedHypotheses"][0]["nextEvidence"]

        second = service.run_reconciliation(skus=["SKU-A"], start=START, end=END, actor="finance")
        plain = service.confirm_analysis(second.id, actor="finance", note="整体确认")
        assert plain.result["assumptions"][0]["status"] == "pending_confirmation"
        assert plain.result["confirmation"]["confirmedHypothesisKeys"] == []
        assert plain.result["confirmation"]["confirmedHypotheses"] == []
    finally:
        session.close()


def test_refresh_comparison_contains_detailed_changes(env) -> None:
    """FR-054：回刷返回口径/日期与指标差值、对账行增删改。"""
    _engine, factory, settings = env
    erp = _erp_with_difference()
    ids = iter(["p2-r1", "p2-r2", "p2-r3", "p2-r4"])
    service, session = _service(factory, settings, erp, id_factory=lambda: next(ids))
    try:
        bridge = service.run_profit_bridge(skus=["SKU-A"], start=START, end=END, actor="finance")
        assert bridge.result["modelBoundary"]["canInitiateDispute"] is False
        assert bridge.result["assumptions"] == []
        erp.fx_by_order = {
            "501": HistoricalFx(Decimal("8.75"), date(2026, 1, 5), "order_economics")
        }
        new_bridge = service.refresh_analysis(bridge.id, actor="finance")
        comparison = new_bridge.result["refreshComparison"]
        assert comparison["caliberVersion"] == "real-v1"
        assert comparison["businessDate"] == "2026-01-31"
        assert comparison["asOfDate"] == "2026-01-31"
        changes = {item["key"]: item for item in comparison["changes"]}
        assert changes["contributionProfit"]["previous"] == "7.48"
        assert changes["contributionProfit"]["current"] == "9.48"
        assert changes["contributionProfit"]["delta"] == "2.00"

        recon = service.run_reconciliation(skus=["SKU-A"], start=START, end=END, actor="finance")
        erp.receivables = [
            AccountReceivable("9001", "SO-1", "USD", Decimal("20.56"), "sales-orders")
        ]
        new_recon = service.refresh_analysis(recon.id, actor="finance")
        comparison = new_recon.result["refreshComparison"]
        changed = comparison["rowsChanged"][0]
        assert changed["orderSn"] == "SO-1"
        assert changed["previousStatus"] == "difference" and changed["currentStatus"] == "matched"
        summary = {item["key"]: item for item in comparison["changes"]}
        assert summary["difference"]["delta"] == "-1"
        assert "rowsAdded" in comparison and "rowsRemoved" in comparison
    finally:
        session.close()
