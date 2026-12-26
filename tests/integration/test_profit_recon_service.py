"""利润与对账应用层服务测试（Fake ERP + 临时 SQLite，不触网）。"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from contexts.profit_recon.application.errors import (
    ProfitReconLimitError,
    ProfitReconNotFoundError,
    ProfitReconValidationError,
)
from contexts.profit_recon.application.service import ProfitReconService
from contexts.profit_recon.domain.models import (
    AccountingPeriod,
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
PERIOD = AccountingPeriod(START, END)
FX = HistoricalFx(Decimal("7"), date(2026, 1, 5), "order_economics")
ORDER = SalesOrder(
    "501",
    "SO-1",
    "USD",
    date(2026, 1, 5),
    OrderEconomics(2056, 308, 0, 1748, 7000),
)
AR = AccountReceivable("9001", "SO-1", "USD", Decimal("20.50"), "sales-orders")


class FakeLLM:
    def __init__(self, responses=None, error=None):
        self.responses = list(responses or [])
        self.error = error
        self.calls = []

    def chat(self, system_prompt: str, user_prompt: str) -> str:
        self.calls.append((system_prompt, user_prompt))
        if self.error is not None:
            raise self.error
        return self.responses.pop(0) if self.responses else "默认解释"


@pytest.fixture
def env(tmp_path: Path):
    engine, factory = prepare_session_factory(f"sqlite:///{tmp_path / 'service.db'}")
    settings = make_settings(
        tmp_path,
        profit_max_orders=2,
        profit_max_skus=2,
        profit_bridge_max_days=31,
        profit_reconciliation_max_days=31,
    )
    try:
        yield engine, factory, settings
    finally:
        engine.dispose()


def _service(factory, settings, erp, llm=None, id_factory=None, clock=None):
    session = factory()
    repo = SqlProfitAnalysisRepository(session)
    kwargs = {}
    if id_factory is not None:
        kwargs["id_factory"] = id_factory
    if clock is not None:
        kwargs["clock"] = clock
    service = ProfitReconService(settings=settings, erp=erp, repository=repo, llm=llm, **kwargs)
    return service, session


def test_run_profit_bridge_saves_snapshot_and_reads_back(env) -> None:
    _engine, factory, settings = env
    erp = FakeProfitErpAdapter(orders=[ORDER], fx_by_order={"501": FX})
    ids = iter(["an-1"])

    def clock():
        return datetime(2026, 12, 25, 9, 0, tzinfo=UTC)

    service, session = _service(factory, settings, erp, id_factory=lambda: next(ids), clock=clock)
    try:
        record = service.run_profit_bridge(skus=["SKU-A"], start=START, end=END, actor="finance")
        assert record.id == "an-1" and record.analysis_type == "profit_bridge"
        assert record.params == {"skus": ["SKU-A"], "start": "2026-01-01", "end": "2026-01-31"}
        assert record.business_date == END and record.as_of_date == END
        assert record.caliber_version == "real-v1" and record.version_no == 1
        assert record.parent_id is None and record.created_by == "finance"
        assert record.result["netSales"] == "20.56"
        assert record.result["contributionProfit"] == "7.48"
        assert record.result["settlement"] == "17.48"
        assert record.result["currency"] == "USD"
        lines = {line["key"]: line for line in record.result["deductions"]}
        assert lines["combined_fee"]["status"] == "deducted"
        assert lines["advertising_fee"]["status"] == "not_deducted"
        assert record.result["fxEvidence"][0]["rate"] == "7"
        assert service.get_analysis("an-1") == record
        assert erp.calls[0][0] == "fetch_sales_orders" and erp.calls[1][0] == "fetch_order_fx"
    finally:
        session.close()


def test_query_bounds_are_validated_before_external_calls(env) -> None:
    _engine, factory, settings = env
    erp = FakeProfitErpAdapter(orders=[ORDER], fx_by_order={"501": FX})
    service, session = _service(factory, settings, erp)
    try:
        for kwargs in (
            {"skus": [], "start": START, "end": END},
            {"skus": ["A", "B", "C"], "start": START, "end": END},
            {"skus": ["A"], "start": END, "end": START},
            {"skus": ["A"], "start": date(2026, 1, 1), "end": date(2026, 2, 2)},
        ):
            with pytest.raises(ProfitReconValidationError):
                service.run_profit_bridge(actor="finance", **kwargs)
        assert erp.calls == []
        orders = [ORDER] * 3
        for i, o in enumerate(orders):
            orders[i] = SalesOrder(str(500 + i), f"SO-{i}", "USD", o.order_date, o.economics)
        big = FakeProfitErpAdapter(orders=orders, fx_by_order={})
        s2, session2 = _service(factory, settings, big)
        with pytest.raises(ProfitReconLimitError):
            s2.run_profit_bridge(skus=["A"], start=START, end=END, actor="finance")
        assert big.calls and big.calls[0][0] == "fetch_sales_orders"
        session2.close()
        with pytest.raises(ProfitReconValidationError):
            service.list_analyses(page=0)
        with pytest.raises(ProfitReconValidationError):
            service.list_analyses(page_size=101)
        with pytest.raises(ProfitReconNotFoundError):
            service.get_analysis("missing")
    finally:
        session.close()


def test_run_reconciliation_fetches_receivables_per_order_sn(env) -> None:
    _engine, factory, settings = env
    erp = FakeProfitErpAdapter(
        orders=[ORDER],
        fx_by_order={"501": FX},
        receivables=[AR, AccountReceivable("9002", "OTHER", "USD", Decimal("1"), "sales-orders")],
    )
    service, session = _service(factory, settings, erp, id_factory=lambda: "rec-1")
    try:
        record = service.run_reconciliation(skus=["SKU-A"], start=START, end=END, actor="buyer")
        assert record.analysis_type == "reconciliation" and record.caliber_version == "recon-v1"
        assert record.params == {"skus": ["SKU-A"], "start": "2026-01-01", "end": "2026-01-31"}
        assert record.result["period"] == {"start": "2026-01-01", "end": "2026-01-31"}
        assert (
            record.result["summary"]["difference"] == 1 and record.result["summary"]["total"] == 1
        )
        row = record.result["rows"][0]
        assert row["status"] == "difference" and row["expected"] == "20.56"
        assert row["actual"] == "20.50" and row["difference"] == "0.06"
        assert row["orderRecordIds"] == ["501"] and row["receivableRecordIds"] == ["9001"]
        ar_calls = [c for c in erp.calls if c[0] == "fetch_receivables"]
        assert ar_calls == [("fetch_receivables", (PERIOD, "SO-1"), {})]
    finally:
        session.close()


def test_reconciliation_rejects_more_than_100_orders_and_overlong_period(env) -> None:
    _engine, factory, settings = env
    orders = [SalesOrder(str(i), f"SO-{i}", "USD", date(2026, 1, 5)) for i in range(101)]
    erp = FakeProfitErpAdapter(orders=orders)
    service, session = _service(factory, settings, erp)
    try:
        with pytest.raises(ProfitReconLimitError):
            service.run_reconciliation(skus=["A"], start=START, end=END, actor="finance")
        assert not [c for c in erp.calls if c[0] == "fetch_receivables"]
        settings2 = make_settings(Path("."), profit_reconciliation_max_days=5)
        svc2, session2 = _service(factory, settings2, erp)
        with pytest.raises(ProfitReconValidationError):
            svc2.run_reconciliation(skus=["A"], start=START, end=date(2026, 1, 6), actor="finance")
        session2.close()
    finally:
        session.close()


def test_refresh_creates_new_immutable_version_with_summary_diff(env) -> None:
    _engine, factory, settings = env
    erp = FakeProfitErpAdapter(orders=[ORDER], fx_by_order={"501": FX})
    ids = iter(["v1-id", "v2-id", "v3-id"])
    service, session = _service(factory, settings, erp, id_factory=lambda: next(ids))
    try:
        first = service.run_profit_bridge(skus=["A"], start=START, end=END, actor="finance")
        erp.fx_by_order = {"501": replace_fx(FX, Decimal("8.75"))}
        second = service.refresh_analysis(first.id, actor="finance")
        assert second.id == "v2-id" and second.version_no == 2 and second.parent_id == first.id
        assert second.result["refreshComparison"]["previous"]["netSales"] == "20.56"
        assert second.result["refreshComparison"]["current"]["netSales"] == first.result["netSales"]
        assert second.result["refreshComparison"]["previous"]["contributionProfit"] == "7.48"
        assert second.result["refreshComparison"]["current"]["contributionProfit"] == "9.48"
        old = service.get_analysis(first.id)
        assert old.result == first.result and old.version_no == 1
        third = service.refresh_analysis(second.id, actor="finance")
        assert third.version_no == 3 and third.parent_id == second.id and third.id == "v3-id"
        with pytest.raises(ProfitReconNotFoundError):
            service.refresh_analysis("missing", actor="finance")
    finally:
        session.close()


def replace_fx(fx: HistoricalFx, rate: Decimal) -> HistoricalFx:
    return HistoricalFx(
        rate=rate,
        fx_date=fx.fx_date,
        source=fx.source,
        base_currency=fx.base_currency,
        quote_currency=fx.quote_currency,
    )


def test_confirm_marks_snapshot_and_rejects_unknown(env) -> None:
    _engine, factory, settings = env
    erp = FakeProfitErpAdapter(orders=[ORDER], fx_by_order={"501": FX})
    service, session = _service(factory, settings, erp, id_factory=lambda: "c-1")
    try:
        record = service.run_profit_bridge(skus=["A"], start=START, end=END, actor="finance")
        confirmed = service.confirm_analysis(record.id, actor="planner", note="财务已核对")
        assert confirmed.result["confirmation"]["status"] == "confirmed"
        assert confirmed.result["confirmation"]["confirmedBy"] == "planner"
        assert confirmed.result["confirmation"]["note"] == "财务已核对"
        assert confirmed.result["confirmation"]["confirmedAt"]
        assert confirmed.result["netSales"] == "20.56"
        with pytest.raises(ProfitReconNotFoundError):
            service.confirm_analysis("missing", actor="planner")
    finally:
        session.close()


def test_explain_uses_llm_or_deterministic_fallback(env) -> None:
    _engine, factory, settings = env
    erp = FakeProfitErpAdapter(orders=[ORDER], fx_by_order={"501": FX})
    llm = FakeLLM(responses=["这是基于已算事实的解释。"])
    ids = iter(["e1", "e2", "e3", "e4"])
    service, session = _service(factory, settings, erp, llm=llm, id_factory=lambda: next(ids))
    try:
        r1 = service.run_profit_bridge(skus=["A"], start=START, end=END, actor="finance")
        explained = service.explain_analysis(r1.id, actor="finance")
        assert explained.result["explanation"]["mode"] == "llm"
        assert explained.result["explanation"]["text"] == "这是基于已算事实的解释。"
        assert llm.calls and "7.48" in llm.calls[0][1]

        r2 = service.run_profit_bridge(skus=["A"], start=START, end=END, actor="finance")
        no_llm, session2 = _service(factory, settings, erp, id_factory=lambda: "x")
        det = no_llm.explain_analysis(r2.id, actor="finance")
        assert det.result["explanation"]["mode"] == "deterministic"
        assert "7.48" in det.result["explanation"]["text"]
        assert "贡献利润" in det.result["explanation"]["text"]
        session2.close()

        failing = FakeLLM(error=RuntimeError("llm timeout"))
        fallback_svc, session3 = _service(factory, settings, erp, llm=failing)
        r3 = fallback_svc.run_profit_bridge(skus=["A"], start=START, end=END, actor="finance")
        fb = fallback_svc.explain_analysis(r3.id, actor="finance")
        assert fb.result["explanation"]["mode"] == "deterministic"
        assert fb.result["explanation"]["message"]
        session3.close()
        with pytest.raises(ProfitReconNotFoundError):
            service.explain_analysis("missing", actor="finance")
    finally:
        session.close()


def test_list_analyses_filters_and_returns_page(env) -> None:
    _engine, factory, settings = env
    erp = FakeProfitErpAdapter(orders=[ORDER], fx_by_order={"501": FX}, receivables=[AR])
    ids = iter(["l1", "l2"])
    service, session = _service(factory, settings, erp, id_factory=lambda: next(ids))
    try:
        service.run_profit_bridge(skus=["A"], start=START, end=END, actor="finance")
        service.run_reconciliation(skus=["A"], start=START, end=END, actor="finance")
        page = service.list_analyses(page=1, page_size=10)
        assert page.total == 2 and len(page.items) == 2
        filtered = service.list_analyses(analysis_type="reconciliation")
        assert filtered.total == 1 and filtered.items[0].analysis_type == "reconciliation"
        with pytest.raises(ProfitReconValidationError):
            service.list_analyses(analysis_type="unknown")
    finally:
        session.close()


def test_profit_bridge_prefers_economics_fx_and_skips_history_queries(env) -> None:
    """economics.fx_cny_per_usd 有效时直接使用，不再逐单调用历史汇率接口。"""
    _engine, factory, settings = env
    order = SalesOrder(
        "501",
        "SO-1",
        "USD",
        date(2026, 1, 5),
        OrderEconomics(2056, 308, 0, 1748, 7000, Decimal("7")),
    )
    erp = FakeProfitErpAdapter(orders=[order], fx_by_order={})
    service, session = _service(factory, settings, erp)
    try:
        record = service.run_profit_bridge(
            skus=["SKU-A"], start=START, end=END, actor="finance"
        )
        assert record.result["netSales"] == "20.56"
        assert record.result["contributionProfit"] == "7.48"
        call_names = [call[0] for call in erp.calls]
        assert "fetch_order_fx" not in call_names
        evidence = record.result["fxEvidence"]
        assert evidence == [
            {
                "recordId": "501",
                "rate": "7",
                "fxDate": "2026-01-05",
                "source": "sales-orders.economics",
                "baseCurrency": "USD",
                "quoteCurrency": "CNY",
            }
        ]
    finally:
        session.close()


def test_profit_bridge_falls_back_to_history_when_economics_fx_missing_or_invalid(env) -> None:
    """economics 无有效汇率（缺失/非正）时回退逐单历史汇率查询。"""
    _engine, factory, settings = env
    for bad_fx in (None, Decimal("0"), Decimal("-1")):
        order = SalesOrder(
            "501",
            "SO-1",
            "USD",
            date(2026, 1, 5),
            OrderEconomics(2056, 308, 0, 1748, 7000, bad_fx),
        )
        erp = FakeProfitErpAdapter(orders=[order], fx_by_order={"501": FX})
        service, session = _service(factory, settings, erp)
        try:
            record = service.run_profit_bridge(
                skus=["SKU-A"], start=START, end=END, actor="finance"
            )
            assert record.result["contributionProfit"] == "7.48"
            assert "fetch_order_fx" in [call[0] for call in erp.calls]
            assert record.result["fxEvidence"][0]["source"] == "order_economics"
        finally:
            session.close()


def test_sensitivity_uses_economics_fx_without_history_queries(env) -> None:
    _engine, factory, settings = env
    order = SalesOrder(
        "501",
        "SO-1",
        "USD",
        date(2026, 1, 5),
        OrderEconomics(2056, 308, 0, 1748, 7000, Decimal("7")),
    )
    erp = FakeProfitErpAdapter(orders=[order], fx_by_order={})
    service, session = _service(factory, settings, erp)
    try:
        record = service.run_sensitivity(
            skus=["SKU-A"], start=START, end=END, actor="finance", adjustments=None
        )
        assert record.result["baseline"]["contributionProfit"] == "7.48"
        assert "fetch_order_fx" not in [call[0] for call in erp.calls]
    finally:
        session.close()
