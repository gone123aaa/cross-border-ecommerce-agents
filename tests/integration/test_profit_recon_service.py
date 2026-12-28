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


def test_g9_profit_bridge_fx_settings_reference_without_changing_numbers(env) -> None:
    """G9 用途1：利润桥附带未来生效汇率配置参考区，注记不改变历史订单；利润数字与无配置一致。"""
    _engine, factory, settings = env
    erp = FakeProfitErpAdapter(
        orders=[ORDER],
        fx_by_order={"501": FX},
        exchange_rates=[
            {
                "base_currency": "USD",
                "quote_currency": "CNY",
                "rate": "7.35",
                "effective_date": "2026-02-01",
                "version": "v2",
                "reason": "future configuration",
            }
        ],
    )
    baseline_erp = FakeProfitErpAdapter(orders=[ORDER], fx_by_order={"501": FX})
    service, session = _service(factory, settings, erp, id_factory=lambda: "g9-fx-1")
    baseline_service, baseline_session = _service(
        factory, settings, baseline_erp, id_factory=lambda: "g9-fx-2"
    )
    try:
        record = service.run_profit_bridge(
            skus=["SKU-A"], start=START, end=END, actor="finance"
        )
        baseline = baseline_service.run_profit_bridge(
            skus=["SKU-A"], start=START, end=END, actor="finance"
        )
        result = record.result
        fx_settings = result["fxSettings"]
        assert fx_settings["available"] is True
        assert fx_settings["items"] == [
            {
                "baseCurrency": "USD",
                "quoteCurrency": "CNY",
                "rate": "7.35",
                "effectiveDate": "2026-02-01",
                "version": "v2",
                "reason": "future configuration",
            }
        ]
        assert "不改变历史订单" in fx_settings["note"]
        assert [call[0] for call in erp.calls].count("fetch_exchange_rates") == 1

        # 回归：所有利润数字与扣费行金额/状态与无配置时完全一致
        for key in (
            "calendarVersion",
            "currency",
            "orderAmount",
            "netSales",
            "contributionProfit",
            "contributionRate",
            "settlement",
        ):
            if key == "calendarVersion":
                continue
            assert result[key] == baseline.result[key]
        assert [
            (line["key"], line["amount"], line["status"], line["label"])
            for line in result["deductions"]
        ] == [
            (line["key"], line["amount"], line["status"], line["label"])
            for line in baseline.result["deductions"]
        ]

        # 仅利润桥增加 fxSettings；对账与敏感性结果不含该区且不调用该接口
        recon_erp = FakeProfitErpAdapter(
            orders=[ORDER],
            fx_by_order={"501": FX},
            receivables=[AR],
            exchange_rates=[{"base_currency": "USD", "quote_currency": "CNY", "rate": "7.35"}],
            ad_traffic=[{"currency": "USD", "spend": "1"}],
        )
        other_ids = iter(["g9-fx-3", "g9-fx-4"])
        other_service, other_session = _service(
            factory, settings, recon_erp, id_factory=lambda: next(other_ids)
        )
        try:
            recon = other_service.run_reconciliation(
                skus=["SKU-A"], start=START, end=END, actor="finance"
            )
            assert "fxSettings" not in recon.result
            sensitivity = other_service.run_sensitivity(
                skus=["SKU-A"], start=START, end=END, actor="finance", adjustments=None
            )
            assert "fxSettings" not in sensitivity.result
            other_calls = [call[0] for call in recon_erp.calls]
            assert "fetch_exchange_rates" not in other_calls
            assert "fetch_ad_traffic" not in other_calls
        finally:
            other_session.close()
    finally:
        session.close()
        baseline_session.close()


def test_g9_profit_bridge_fx_settings_failure_degrades_without_blocking(env) -> None:
    """G9 用途1：汇率配置接口失败时利润桥正常产出，fxSettings 标记降级且不阻断。"""

    class FailingRatesAdapter(FakeProfitErpAdapter):
        def fetch_exchange_rates(self, **filters):
            self.calls.append(("fetch_exchange_rates", (), dict(filters)))
            raise RuntimeError("rate endpoint down")

    _engine, factory, settings = env
    erp = FailingRatesAdapter(orders=[ORDER], fx_by_order={"501": FX})
    service, session = _service(factory, settings, erp, id_factory=lambda: "g9-fx-err")
    try:
        record = service.run_profit_bridge(
            skus=["SKU-A"], start=START, end=END, actor="finance"
        )
        result = record.result
        assert result["netSales"] == "20.56"
        assert result["contributionProfit"] == "7.48"
        fx_settings = result["fxSettings"]
        assert fx_settings["available"] is False
        assert fx_settings["items"] == []
        assert "RuntimeError" in fx_settings["message"]
        assert "不改变历史订单" in fx_settings["note"]
    finally:
        session.close()


def test_g9_ad_fee_reason_summarizes_store_spend_by_currency(env) -> None:
    """G9 用途4①：广告费行备注按币种汇总店铺级 spend（跨币种不合并），金额仍 None/not_deducted。"""
    _engine, factory, settings = env
    erp = FakeProfitErpAdapter(
        orders=[ORDER],
        fx_by_order={"501": FX},
        ad_traffic=[
            {"currency": "USD", "spend": "12.34"},
            {"currency": "usd", "spend_cents": 1000},
            {"currency": "CNY", "spend": "88.00"},
            {"currency": "", "spend": "5.00"},
        ],
    )
    baseline_erp = FakeProfitErpAdapter(orders=[ORDER], fx_by_order={"501": FX})
    service, session = _service(factory, settings, erp, id_factory=lambda: "g9-ad-1")
    baseline_service, baseline_session = _service(
        factory, settings, baseline_erp, id_factory=lambda: "g9-ad-2"
    )
    try:
        record = service.run_profit_bridge(
            skus=["SKU-A"], start=START, end=END, actor="finance"
        )
        baseline = baseline_service.run_profit_bridge(
            skus=["SKU-A"], start=START, end=END, actor="finance"
        )
        lines = {line["key"]: line for line in record.result["deductions"]}
        ad_line = lines["advertising_fee"]
        assert ad_line["amount"] is None
        assert ad_line["status"] == "not_deducted"
        assert "店铺级本期广告费合计 22.34 USD（未分摊）" in ad_line["reason"]
        assert "店铺级本期广告费合计 88.00 CNY（未分摊）" in ad_line["reason"]
        assert "2026-01-01" in ad_line["reason"]
        assert "2026-01-31" in ad_line["reason"]
        assert "110.34" not in ad_line["reason"]
        assert "未分摊" in ad_line["reason"]

        ad_calls = [call for call in erp.calls if call[0] == "fetch_ad_traffic"]
        assert len(ad_calls) == 1
        assert ad_calls[0][2] == {"date_from": START, "date_to": END}

        # 报表穿透费用覆盖同步增强
        coverage = {
            item["key"]: item for item in record.result["reportPenetration"]["feeCoverage"]
        }
        assert coverage["advertising_fee"]["reason"] == ad_line["reason"]

        # 数字回归：贡献利润等与无广告数据时一致
        for key in ("orderAmount", "netSales", "contributionProfit", "contributionRate"):
            assert record.result[key] == baseline.result[key]
        baseline_line = {line["key"]: line for line in baseline.result["deductions"]}[
            "advertising_fee"
        ]
        assert baseline_line["reason"] == "店铺/活动级，不摊入单订单"
    finally:
        session.close()
        baseline_session.close()


def test_g9_ad_fee_reason_falls_back_when_ad_traffic_fails_or_empty(env) -> None:
    """G9 用途4①：ad-traffic 失败或无数据时广告费备注回退现有文案，不阻断。"""

    class FailingAdAdapter(FakeProfitErpAdapter):
        def fetch_ad_traffic(self, **filters):
            self.calls.append(("fetch_ad_traffic", (), dict(filters)))
            raise RuntimeError("ad endpoint down")

    _engine, factory, settings = env
    for erp, suffix in (
        (FailingAdAdapter(orders=[ORDER], fx_by_order={"501": FX}), "err"),
        (FakeProfitErpAdapter(orders=[ORDER], fx_by_order={"501": FX}), "empty"),
    ):
        service, session = _service(
            factory, settings, erp, id_factory=lambda suffix=suffix: f"g9-ad-{suffix}"
        )
        try:
            record = service.run_profit_bridge(
                skus=["SKU-A"], start=START, end=END, actor="finance"
            )
            ad_line = {
                line["key"]: line for line in record.result["deductions"]
            }["advertising_fee"]
            assert ad_line["reason"] == "店铺/活动级，不摊入单订单"
            assert ad_line["amount"] is None
            assert ad_line["status"] == "not_deducted"
            assert record.result["contributionProfit"] == "7.48"
            if suffix == "err":
                assert "fetch_ad_traffic" in [call[0] for call in erp.calls]
        finally:
            session.close()


def _invoice_orders():
    from contexts.profit_recon.domain.models import OrderEconomics, SalesOrder

    return [
        SalesOrder(
            "501",
            "SO-1",
            "USD",
            date(2026, 1, 5),
            OrderEconomics(2056, 308, 0, 1748, 7000),
            sku="SKU-A",
        ),
        SalesOrder(
            "502",
            "SO-2",
            "USD",
            date(2026, 1, 6),
            OrderEconomics(10000, 1000, 0, 9000, 10000),
            sku="SKU-B",
        ),
    ]


def test_g9_round2_profit_bridge_invoice_evidence_rows_dropped_and_regression(env) -> None:
    """199 用途2：利润桥发票佐证逐 SKU 对照（有发票/待补）、跨币种不合并、丢弃计数、数字不变。"""
    _engine, factory, settings = env
    orders = _invoice_orders()
    invoices = [
        {
            "invoice_no": "INV-1",
            "direction": "purchase",
            "currency": "CNY",
            "amount": "120.50",
            "issue_date": "2026-01-10",
            "item_list": [{"sku": "SKU-A", "quantity": 10, "amount": "120.50"}],
        },
        {
            "invoice_no": "INV-2",
            "direction": "purchase",
            "currency": "usd",
            "amount": "12.00",
            "issue_date": "2026-01-11",
            "item_list": [{"sku": "sku-a", "amount": "12.00"}],
        },
        {
            "invoice_no": "INV-3",
            "direction": "sales",
            "currency": "CNY",
            "amount": "999.00",
            "issue_date": "2026-01-10",
            "item_list": [{"sku": "SKU-A", "amount": "999.00"}],
        },
        {
            "invoice_no": "INV-4",
            "direction": "purchase",
            "currency": "CNY",
            "amount": "50.00",
            "issue_date": "2026-01-10",
            "item_list": [{"sku": "OTHER", "amount": "50.00"}],
        },
        {
            "invoice_no": "INV-5",
            "direction": "purchase",
            "currency": "CNY",
            "amount": "30.00",
            "issue_date": "2026-01-12",
            "item_list": [{"sku": "SKU-A", "amount": "30.00"}],
        },
        {
            "invoice_no": "INV-6",
            "direction": "purchase",
            "currency": "",
            "amount": "10.00",
            "issue_date": "2026-01-10",
            "item_list": [{"sku": "SKU-A", "amount": "10.00"}],
        },
    ]
    fx = {"501": FX, "502": FX}
    erp = FakeProfitErpAdapter(
        orders=orders, fx_by_order=fx, commercial_invoices=invoices
    )
    baseline_erp = FakeProfitErpAdapter(orders=orders, fx_by_order=fx)
    bridge_ids = iter(["i-1", "i-sens"])
    service, session = _service(factory, settings, erp, id_factory=lambda: next(bridge_ids))
    baseline_service, baseline_session = _service(
        factory, settings, baseline_erp, id_factory=lambda: "i-2"
    )
    try:
        record = service.run_profit_bridge(
            skus=["SKU-A", "SKU-B"], start=START, end=END, actor="finance"
        )
        baseline = baseline_service.run_profit_bridge(
            skus=["SKU-A", "SKU-B"], start=START, end=END, actor="finance"
        )
        evidence = record.result["invoiceEvidence"]
        assert evidence["available"] is True
        assert evidence["droppedInvoiceCount"] == 3
        assert "不认定" in evidence["note"]
        rows = {row["sku"]: row for row in evidence["rows"]}
        assert rows["SKU-A"]["status"] == "invoiced"
        assert rows["SKU-A"]["invoiceAmountTotal"] == [
            {"currency": "CNY", "amount": "150.50"},
            {"currency": "USD", "amount": "12.00"},
        ]
        assert rows["SKU-A"]["orderCostTotal"] == {"currency": "CNY", "amount": "70.00"}
        assert rows["SKU-B"]["status"] == "pending_invoice"
        assert rows["SKU-B"]["invoiceAmountTotal"] == []
        assert rows["SKU-B"]["orderCostTotal"] == {"currency": "CNY", "amount": "100.00"}

        invoice_calls = [call for call in erp.calls if call[0] == "fetch_commercial_invoices"]
        assert len(invoice_calls) == 1
        assert invoice_calls[0][2] == {"page_size": 100}
        assert "direction" not in invoice_calls[0][2]
        assert "date_from" not in invoice_calls[0][2]
        assert "date_to" not in invoice_calls[0][2]

        # shape 仅增不改：既有键保持不变，仅新增行级丢弃计数
        assert set(evidence) == {
            "available",
            "message",
            "note",
            "droppedInvoiceCount",
            "droppedInvoiceLineCount",
            "rows",
        }
        assert evidence["droppedInvoiceLineCount"] == 0
        for row in evidence["rows"]:
            assert set(row) == {"sku", "invoiceAmountTotal", "orderCostTotal", "status"}

        # 数字回归锁：与无发票数据基线一致
        for key in (
            "currency",
            "orderAmount",
            "netSales",
            "contributionProfit",
            "contributionRate",
            "settlement",
        ):
            assert record.result[key] == baseline.result[key]
        assert [
            (line["key"], line["amount"], line["status"], line["label"])
            for line in record.result["deductions"]
        ] == [
            (line["key"], line["amount"], line["status"], line["label"])
            for line in baseline.result["deductions"]
        ]

        # 敏感性不含该区且不调用发票接口
        sensitivity = service.run_sensitivity(
            skus=["SKU-A"], start=START, end=END, actor="finance", adjustments=None
        )
        assert "invoiceEvidence" not in sensitivity.result
        assert len([c for c in erp.calls if c[0] == "fetch_commercial_invoices"]) == 1
    finally:
        session.close()
        baseline_session.close()


def test_g9_round2_invoice_evidence_degrades_on_failure_or_empty(env) -> None:
    """199 用途2：发票接口失败/空返回降级 available=false + message，不阻断且数字不变。"""

    class FailingInvoiceAdapter(FakeProfitErpAdapter):
        def fetch_commercial_invoices(self, **filters):
            self.calls.append(("fetch_commercial_invoices", (), dict(filters)))
            raise RuntimeError("invoice endpoint down")

    _engine, factory, settings = env
    for erp, suffix in (
        (FailingInvoiceAdapter(orders=[ORDER], fx_by_order={"501": FX}), "err"),
        (FakeProfitErpAdapter(orders=[ORDER], fx_by_order={"501": FX}), "empty"),
    ):
        service, session = _service(
            factory, settings, erp, id_factory=lambda suffix=suffix: f"inv-{suffix}"
        )
        try:
            record = service.run_profit_bridge(
                skus=["SKU-A"], start=START, end=END, actor="finance"
            )
            evidence = record.result["invoiceEvidence"]
            assert evidence["available"] is False
            assert evidence["rows"] == []
            assert evidence["message"]
            if suffix == "err":
                assert "RuntimeError" in evidence["message"]
                assert "fetch_commercial_invoices" in [call[0] for call in erp.calls]
            assert record.result["netSales"] == "20.56"
            assert record.result["contributionProfit"] == "7.48"
        finally:
            session.close()


def test_g9_round2_reconciliation_includes_invoice_evidence_without_changing_rows(env) -> None:
    """199 用途2：对账结果附发票佐证（有发票/待补），不改变对账行与差额，敏感性不含。"""
    _engine, factory, settings = env
    order_a = SalesOrder(
        "501",
        "SO-1",
        "USD",
        date(2026, 1, 5),
        OrderEconomics(2056, 308, 0, 1748, 7000),
        sku="SKU-A",
    )
    order_b = SalesOrder(
        "502",
        "SO-2",
        "USD",
        date(2026, 1, 6),
        OrderEconomics(10000, 1000, 0, 9000, 10000),
        sku="SKU-B",
    )
    receivables = [
        AccountReceivable("9001", "SO-1", "USD", Decimal("20.56"), "sales-orders"),
        AccountReceivable("9002", "SO-2", "USD", Decimal("100.00"), "sales-orders"),
    ]
    invoices = [
        {
            "invoice_no": "INV-R1",
            "direction": "purchase",
            "currency": "CNY",
            "amount": "70.00",
            "issue_date": "2026-01-10",
            "item_list": [{"sku": "SKU-A", "amount": "70.00"}],
        },
        {
            "invoice_no": "INV-R2",
            "direction": "purchase",
            "currency": "CNY",
            "amount": "20.00",
            "issue_date": "2026-01-10",
            "item_list": [{"sku": "OTHER", "amount": "20.00"}],
        },
    ]
    fx = {"501": FX, "502": FX}
    erp = FakeProfitErpAdapter(
        orders=[order_a, order_b],
        fx_by_order=fx,
        receivables=receivables,
        commercial_invoices=invoices,
    )
    baseline_erp = FakeProfitErpAdapter(
        orders=[order_a, order_b], fx_by_order=fx, receivables=receivables
    )
    recon_ids = iter(["rec-inv-1", "rec-inv-3"])
    service, session = _service(factory, settings, erp, id_factory=lambda: next(recon_ids))
    baseline_service, baseline_session = _service(
        factory, settings, baseline_erp, id_factory=lambda: "rec-inv-2"
    )
    try:
        record = service.run_reconciliation(
            skus=["SKU-A", "SKU-B"], start=START, end=END, actor="finance"
        )
        baseline = baseline_service.run_reconciliation(
            skus=["SKU-A", "SKU-B"], start=START, end=END, actor="finance"
        )
        evidence = record.result["invoiceEvidence"]
        assert evidence["available"] is True
        assert evidence["droppedInvoiceCount"] == 1
        rows = {row["sku"]: row for row in evidence["rows"]}
        assert rows["SKU-A"]["status"] == "invoiced"
        assert rows["SKU-A"]["invoiceAmountTotal"] == [{"currency": "CNY", "amount": "70.00"}]
        assert rows["SKU-A"]["orderCostTotal"] == {"currency": "CNY", "amount": "70.00"}
        assert rows["SKU-B"]["status"] == "pending_invoice"
        assert rows["SKU-B"]["invoiceAmountTotal"] == []
        assert rows["SKU-B"]["orderCostTotal"] == {"currency": "CNY", "amount": "100.00"}

        # 对账行与汇总数字完全不变
        assert record.result["rows"] == baseline.result["rows"]
        assert record.result["summary"] == baseline.result["summary"]
        assert record.result["feeDisputeEvidence"] == baseline.result["feeDisputeEvidence"]

        invoice_calls = [call for call in erp.calls if call[0] == "fetch_commercial_invoices"]
        assert len(invoice_calls) == 1
        assert invoice_calls[0][2] == {"page_size": 100}
        assert "direction" not in invoice_calls[0][2]
        assert "date_from" not in invoice_calls[0][2]
        assert "date_to" not in invoice_calls[0][2]

        sensitivity = service.run_sensitivity(
            skus=["SKU-A"], start=START, end=END, actor="finance", adjustments=None
        )
        assert "invoiceEvidence" not in sensitivity.result
        assert len([c for c in erp.calls if c[0] == "fetch_commercial_invoices"]) == 1
    finally:
        session.close()
        baseline_session.close()


def test_round200_invoice_evidence_local_filters_line_amounts_and_bare_call(env) -> None:
    """第 200 轮：发票裸调用 + 本地过滤（direction/作废/日期窗口/SKU）+ 行级金额聚合与丢弃计数。"""
    _engine, factory, settings = env
    orders = _invoice_orders()
    invoices = [
        {
            "invoice_no": "I-1",
            "direction": "purchase",
            "currency": "cny",
            "amount": "999.99",
            "issue_date": "2026-01-10",
            "voided_at": None,
            "void_reason": "",
            "item_list": [
                {"sku": "sku-a", "amount": "100.00"},
                {"sku": "SKU-A", "amount": "20.50"},
                {"sku": "OTHER", "amount": "9.99"},
                {"sku": "SKU-A", "amount": "bad"},
                {"sku": "SKU-A"},
            ],
        },
        {
            "invoice_no": "I-2",
            "direction": "purchase",
            "currency": "USD",
            "amount": "50.00",
            "issue_date": "2026-01-11",
            "voided_at": "2026-01-12T00:00:00",
            "void_reason": None,
            "item_list": [{"sku": "SKU-A", "amount": "50.00"}],
        },
        {
            "invoice_no": "I-3",
            "direction": "sales",
            "currency": "CNY",
            "amount": "99.00",
            "issue_date": "2026-01-10",
            "item_list": [{"sku": "SKU-A", "amount": "99.00"}],
        },
        {
            "invoice_no": "I-4",
            "direction": "purchase",
            "currency": "CNY",
            "amount": "99.00",
            "item_list": [{"sku": "SKU-A", "amount": "99.00"}],
        },
        {
            "invoice_no": "I-5",
            "direction": "purchase",
            "currency": "CNY",
            "amount": "99.00",
            "issue_date": "2025-12-31",
            "item_list": [{"sku": "SKU-A", "amount": "99.00"}],
        },
        {
            "invoice_no": "I-6",
            "direction": "purchase",
            "currency": "CNY",
            "amount": "99.00",
            "issue_date": "not-a-date",
            "item_list": [{"sku": "SKU-A", "amount": "99.00"}],
        },
        {
            "invoice_no": "I-7",
            "direction": "purchase",
            "currency": "CNY",
            "amount": "99.00",
            "issue_date": "2026-01-10",
            "item_list": [{"sku": "OTHER", "amount": "99.00"}],
        },
        {
            "invoice_no": "I-8",
            "direction": "PURCHASE",
            "currency": "CNY",
            "amount": "99.00",
            "issue_date": "2026-01-10",
            "item_list": [],
        },
        {
            "invoice_no": "I-9",
            "direction": "purchase",
            "currency": "CNY",
            "amount": "5.00",
            "issue_date": "2026-01-01",
            "item_list": [{"sku": "SKU-A", "amount": "5.00"}],
        },
        {
            "invoice_no": "I-10",
            "direction": "purchase",
            "currency": "CNY",
            "amount": "10.00",
            "issue_date": "2026-01-10",
            "void_reason": "红冲作废",
            "item_list": [{"sku": "SKU-B", "amount": "10.00"}],
        },
    ]
    fx = {"501": FX, "502": FX}
    erp = FakeProfitErpAdapter(orders=orders, fx_by_order=fx, commercial_invoices=invoices)
    baseline_erp = FakeProfitErpAdapter(orders=orders, fx_by_order=fx)
    round200_ids = iter(["r200-1", "r200-sens"])
    service, session = _service(factory, settings, erp, id_factory=lambda: next(round200_ids))
    baseline_service, baseline_session = _service(
        factory, settings, baseline_erp, id_factory=lambda: "r200-2"
    )
    try:
        record = service.run_profit_bridge(
            skus=["SKU-A", "SKU-B"], start=START, end=END, actor="finance"
        )
        baseline = baseline_service.run_profit_bridge(
            skus=["SKU-A", "SKU-B"], start=START, end=END, actor="finance"
        )
        evidence = record.result["invoiceEvidence"]
        assert evidence["available"] is True
        # 整张排除：I-2 作废、I-3 销售、I-4 缺日期、I-5 窗口外、I-6 日期非法、
        # I-7 无 SKU 匹配、I-8 空 item_list、I-10 void_reason 非空
        assert evidence["droppedInvoiceCount"] == 8
        # 行级丢弃：I-1 中 SKU-A 的 "bad" 行与缺 amount 行各 1 行
        assert evidence["droppedInvoiceLineCount"] == 2
        rows = {row["sku"]: row for row in evidence["rows"]}
        assert rows["SKU-A"]["status"] == "invoiced"
        # 行级金额聚合：100.00 + 20.50 + 5.00 = 125.50 CNY（不用整张 amount 999.99；OTHER 行不计入）
        assert rows["SKU-A"]["invoiceAmountTotal"] == [
            {"currency": "CNY", "amount": "125.50"}
        ]
        assert rows["SKU-A"]["orderCostTotal"] == {"currency": "CNY", "amount": "70.00"}
        assert rows["SKU-B"]["status"] == "pending_invoice"
        assert rows["SKU-B"]["invoiceAmountTotal"] == []
        assert rows["SKU-B"]["orderCostTotal"] == {"currency": "CNY", "amount": "100.00"}
        assert "不认定" in evidence["note"]

        invoice_calls = [call for call in erp.calls if call[0] == "fetch_commercial_invoices"]
        assert len(invoice_calls) == 1
        assert invoice_calls[0][2] == {"page_size": 100}
        for forbidden in ("direction", "date_from", "date_to", "issue_date"):
            assert forbidden not in invoice_calls[0][2]

        # shape 仅增不改
        assert set(evidence) == {
            "available",
            "message",
            "note",
            "droppedInvoiceCount",
            "droppedInvoiceLineCount",
            "rows",
        }
        for row in evidence["rows"]:
            assert set(row) == {"sku", "invoiceAmountTotal", "orderCostTotal", "status"}

        # 数字回归锁
        for key in (
            "currency",
            "orderAmount",
            "netSales",
            "contributionProfit",
            "contributionRate",
            "settlement",
        ):
            assert record.result[key] == baseline.result[key]
        assert [
            (line["key"], line["amount"], line["status"], line["label"])
            for line in record.result["deductions"]
        ] == [
            (line["key"], line["amount"], line["status"], line["label"])
            for line in baseline.result["deductions"]
        ]

        # 敏感性隔离
        sensitivity = service.run_sensitivity(
            skus=["SKU-A"], start=START, end=END, actor="finance", adjustments=None
        )
        assert "invoiceEvidence" not in sensitivity.result
        assert len([c for c in erp.calls if c[0] == "fetch_commercial_invoices"]) == 1
    finally:
        session.close()
        baseline_session.close()
