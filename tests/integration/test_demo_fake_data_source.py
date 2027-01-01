"""演示模拟数据源测试：模拟适配器确定性输出、服务标记与容器开关装配。"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from contexts.ads_operations.application.service import AdsOperationsService
from contexts.ads_operations.domain.models import (
    AdDimension,
    AdsRole,
    AdTrafficQuery,
    AnalysisKind,
    OperatingMode,
)
from contexts.ads_operations.infrastructure.demo_fake_adapter import (
    DemoFakeAdTrafficRepository,
)
from contexts.ads_operations.infrastructure.repositories import (
    SqlAdsAnalysisRepository,
    SqlAdsExperimentRepository,
)
from contexts.ads_operations.interface.dependencies import AdsOperationsContainer
from contexts.profit_recon.application.service import ProfitReconService
from contexts.profit_recon.domain.models import AccountingPeriod
from contexts.profit_recon.infrastructure.demo_fake_adapter import (
    DEMO_SPECIAL_RECON_SKU,
    ProfitReconDemoAdapter,
)
from contexts.profit_recon.infrastructure.repositories import SqlProfitAnalysisRepository
from contexts.profit_recon.interface.dependencies import ProfitReconContainer
from shared.infrastructure.config import Settings
from tests.api.api_support import make_settings, prepare_session_factory


@pytest.fixture
def session_factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    settings = make_settings(tmp_path)
    engine, factory = prepare_session_factory(settings.database_url)
    try:
        yield factory
    finally:
        engine.dispose()


def _settings(**overrides: object) -> Settings:
    params: dict[str, object] = {
        "jwt_secret": "demo-test-only-jwt-secret-0123456789abcdef",
        "_env_file": None,
    }
    params.update(overrides)
    return Settings(**params)


def test_profit_demo_adapter_provides_complete_and_deterministic_data() -> None:
    adapter = ProfitReconDemoAdapter()
    start, end = date(2025, 12, 2), date(2025, 12, 8)
    orders = adapter.fetch_sales_orders(["TEE-RD-XL"], start, end)
    assert len(orders) == 3
    assert [o.order_date for o in orders] == [start, date(2025, 12, 3), date(2025, 12, 4)]
    assert orders[0].economics is not None
    assert orders[0].economics.gross_minor == 10000
    assert orders[0].received_minor == 9000
    assert orders[2].economics is not None and orders[2].economics.refund_minor == 2000

    # 与再次调用保持一致（确定性）
    again = adapter.fetch_sales_orders(["TEE-RD-XL"], start, end)
    assert [o.record_id for o in again] == [o.record_id for o in orders]

    first = orders[0]
    receivables = adapter.fetch_receivables(
        AccountingPeriod(start, end), order_sn=first.order_sn
    )
    assert len(receivables) == 1
    assert receivables[0].due_amount == Decimal("100.00")
    assert receivables[0].recorded_paid == Decimal("100.00")
    assert receivables[0].evidence_status == "matched"
    assert receivables[0].voucher_ids == ("DEMO-V-0",)

    returns = adapter.fetch_return_evidence([orders[2].record_id])
    assert len(returns) == 1
    assert returns[0].requested == "20.00"
    assert returns[0].actual == "20.00"
    assert returns[0].evidence_status == "matched"

    invoices = adapter.fetch_commercial_invoices()
    assert invoices[0]["direction"] == "purchase"
    assert invoices[0]["issue_date"] == end.isoformat()
    assert invoices[0]["item_list"] == [{"sku": "TEE-RD-XL", "amount": "155.00"}]
    rates = adapter.fetch_exchange_rates()
    assert rates[0]["rate"] == "7.12"
    ad_rows = adapter.fetch_ad_traffic()
    assert sum(row["spend_cents"] for row in ad_rows) == 16912


def test_profit_demo_adapter_special_sku_covers_recon_states() -> None:
    adapter = ProfitReconDemoAdapter()
    start, end = date(2026, 1, 1), date(2026, 1, 31)
    period = AccountingPeriod(start, end)
    orders = adapter.fetch_sales_orders([DEMO_SPECIAL_RECON_SKU], start, end)
    assert len(orders) == 6
    assert orders[5].economics is None

    by_index: dict[int, list] = {}
    for order in orders:
        by_index[int(order.order_sn.split("-")[3])] = adapter.fetch_receivables(
            period, order_sn=order.order_sn
        )
    assert len(by_index[0]) == 2  # 一条本单应收 + 一条孤儿应收（有应收无预期）
    assert by_index[0][0].recorded_paid == Decimal("90.00")
    assert by_index[0][0].balance == Decimal("10.00")
    assert by_index[1][0].due_amount == Decimal("95.00")
    assert by_index[1][0].evidence_status == "mismatch"
    assert by_index[2] == []  # 有预期无应收
    assert len(by_index[3]) == 2  # 一单多结算
    assert by_index[4][0].due_amount == Decimal("80.00")
    assert by_index[5][0].due_amount is None  # 数据不完整


def test_profit_service_marks_demo_and_fills_missing_evidence(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        service = ProfitReconService(
            settings=_settings(),
            erp=ProfitReconDemoAdapter(),
            repository=SqlProfitAnalysisRepository(session),
            demo_simulation=True,
        )
        record = service.run_profit_bridge(
            skus=["TEE-RD-XL"],
            start=date(2025, 12, 2),
            end=date(2025, 12, 31),
            actor="planner",
        )
        result = record.result
        assert result["demoSimulation"] is True
        assert result["demoSimulationNote"] == "演示模拟数据（非真实 ERP，仅用于演示）"
        assert result["netSales"] is not None
        assert result["netCashReceived"] is not None
        assert result["fxSettings"]["available"] is True
        assert result["reportPenetration"]["available"] is True
        assert result["feeDisputeEvidence"]["items"]
        first_fee_row = result["feeDisputeEvidence"]["items"][0]
        assert first_fee_row["region"] == "美国站"
        assert first_fee_row["productSpec"] == "标准件"
        assert first_fee_row["feeRateVersion"] == "DEMO-RATE-v1"
        assert first_fee_row["attachments"] == "演示附件 DEMO-PDF-001"
        assert first_fee_row["owner"] == "演示运营"
        assert first_fee_row["calculatedDifference"] == "0.00"
        assert result["refundCostEvidence"]["status"] == "evidence_complete"
        refund_row = result["refundCostEvidence"]["items"][0]
        assert refund_row["actual"] == "20.00"
        assert refund_row["inspectionRecord"].startswith("已检验")
        assert refund_row["inventoryDisposal"].startswith("已入可售库存")
        assert refund_row["costReversal"].startswith("已确认回转")
        invoice_rows = result["invoiceEvidence"]["rows"]
        assert invoice_rows[0]["status"] == "invoiced"
        assert invoice_rows[0]["invoiceAmountTotal"] == [
            {"currency": "CNY", "amount": "155.00"}
        ]
        assert "店铺级本期广告费合计" in json_dumps(result["deductions"])

        recon = service.run_reconciliation(
            skus=[DEMO_SPECIAL_RECON_SKU],
            start=date(2026, 1, 1),
            end=date(2026, 1, 31),
            actor="planner",
        )
        recon_result = recon.result
        assert recon_result["demoSimulation"] is True
        summary = recon_result["summary"]
        assert summary["matched"] >= 1
        assert summary["difference"] >= 1
        assert summary["unmatchedExpected"] >= 1
        assert summary["unmatchedActual"] >= 1
        assert summary["rowExpansion"] >= 1
        assert summary["refund"] >= 1
        assert summary["incomplete"] >= 1
        recon_fee_rows = recon_result["feeDisputeEvidence"]["items"]
        assert recon_fee_rows
        assert recon_fee_rows[0]["region"] == "美国站"
        assert recon_fee_rows[0]["feeRateVersion"] == "DEMO-RATE-v1"
        assert recon_fee_rows[0]["attachments"].startswith("演示附件")
        assert recon_fee_rows[0]["owner"] == "演示运营"


def json_dumps(value: object) -> str:
    """辅助断言：把结果片段转为文本以检查备注内容。"""
    import json

    return json.dumps(value, ensure_ascii=False)


def test_ads_demo_adapter_covers_dimensions_filters_and_comparison() -> None:
    adapter = DemoFakeAdTrafficRepository()
    query = AdTrafficQuery(
        dimension=AdDimension.KEYWORDS,
        date_from=date(2025, 11, 1),
        date_to=date(2025, 11, 30),
    )
    result = adapter.fetch_traffic(query)
    assert len(result.rows) == 9
    assert any(row.impressions == 0 for row in result.rows)
    assert any(row.clicks == 0 and row.impressions > 0 for row in result.rows)
    assert any(row.currency is None for row in result.rows)
    assert any(row.attribution_window_days is None for row in result.rows)
    assert result.rows[0].store_name == "演示店铺 A"
    assert result.rows[0].business_date == date(2025, 11, 1)

    filtered = adapter.fetch_traffic(
        AdTrafficQuery(
            dimension=AdDimension.KEYWORDS,
            date_from=date(2025, 11, 1),
            date_to=date(2025, 11, 30),
            currency="USD",
            attribution_window_days=7,
        )
    )
    assert {row.currency for row in filtered.rows} == {"USD"}
    assert {row.attribution_window_days for row in filtered.rows} == {7}
    assert filtered.dropped_by_currency >= 1
    assert filtered.dropped_by_window >= 1

    previous = adapter.fetch_traffic(
        AdTrafficQuery(
            dimension=AdDimension.KEYWORDS,
            date_from=date(2025, 10, 2),
            date_to=date(2025, 10, 31),
        )
    )
    current_spend = sum(row.spend_cents for row in result.rows if row.spend_cents > 0)
    previous_spend = sum(row.spend_cents for row in previous.rows)
    assert previous_spend < current_spend
    report = adapter.fetch_report("month")
    assert report.granularity == "month"
    assert report.source_count == 3
    assert report.rows


def test_ads_demo_missing_field_samples_isolated_in_campaign_103() -> None:
    """缺字段样例只在活动 103；活动 101 保持干净，仅保留正常与零曝光/零点击样例。"""
    adapter = DemoFakeAdTrafficRepository()
    dates = {"date_from": date(2025, 11, 1), "date_to": date(2025, 11, 30)}

    clean = adapter.fetch_traffic(
        AdTrafficQuery(dimension=AdDimension.KEYWORDS, campaign_id="101", **dates)
    )
    assert clean.rows
    assert all(row.currency is not None for row in clean.rows)
    assert all(row.attribution_window_days is not None for row in clean.rows)
    assert any(row.impressions == 0 for row in clean.rows)
    assert any(row.clicks == 0 and row.impressions > 0 for row in clean.rows)

    missing = adapter.fetch_traffic(
        AdTrafficQuery(dimension=AdDimension.KEYWORDS, campaign_id="103", **dates)
    )
    assert {row.campaign_name for row in missing.rows} == {"演示活动-数据缺失样例"}
    assert any(row.currency is None for row in missing.rows)
    assert any(row.attribution_window_days is None for row in missing.rows)

    campaigns = adapter.fetch_campaigns(limit=100)
    assert [(item.campaign_id, item.campaign_name) for item in campaigns] == [
        (101, "演示活动-宠物饮水机"),
        (102, "演示活动-猫砂盆"),
        (103, "演示活动-数据缺失样例"),
    ]


def test_ads_service_marks_demo_and_saves_complete_snapshot(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        service = AdsOperationsService(
            traffic=DemoFakeAdTrafficRepository(),
            analyses=SqlAdsAnalysisRepository(session),
            experiments=SqlAdsExperimentRepository(session),
            demo_simulation=True,
        )
        run = service.analyze(
            AdTrafficQuery(
                dimension=AdDimension.KEYWORDS,
                date_from=date(2025, 11, 1),
                date_to=date(2025, 11, 30),
            ),
            role=AdsRole.PLANNER,
        )
        import json

        payload = json.loads(run.result_json)
        assert payload["demoSimulation"] is True
        assert payload["demoSimulationNote"] == "演示模拟数据（非真实 ERP，仅用于演示）"
        assert len(payload["weightedAggregates"]) >= 2
        assert payload["blockedRecords"]
        assert payload["refusals"]
        assert payload["report"]["sourceCount"] == 3
        first_group = payload["groups"][0]
        assert first_group["storeNames"] == ["演示店铺 A"]
        assert first_group["skus"]
        assert first_group["businessDates"] == ["2025-11-01"]
        assert first_group["factIds"]
        assert "演示模拟数据" in payload["fieldLimits"][0]
        assert payload["spendPeriodComparison"]["available"] is True
        comparison_rows = payload["spendPeriodComparison"]["rows"]
        assert any(row["spendChangePct"] == 38.0 for row in comparison_rows)

        decision = service.build_decision(
            run.analysis_id,
            operating_mode=OperatingMode.BRAND,
            role=AdsRole.PLANNER,
        )
        decision_payload = json.loads(decision.result_json)
        assert decision_payload["demoSimulation"] is True
        assert decision_payload["kind"] == AnalysisKind.DECISION.value


def test_ads_container_uses_demo_adapter_when_switch_enabled(
    session_factory: sessionmaker[Session],
) -> None:
    container = AdsOperationsContainer(
        _settings(demo_fake_data_enabled=True), session_factory
    )
    assert isinstance(container._resolve_traffic(), DemoFakeAdTrafficRepository)
    with session_factory() as session:
        run = container.service(session).analyze(
            AdTrafficQuery(
                dimension=AdDimension.KEYWORDS,
                date_from=date(2025, 11, 1),
                date_to=date(2025, 11, 30),
            ),
            role=AdsRole.PLANNER,
        )
    assert '"demoSimulation": true' in run.result_json


def test_profit_container_uses_demo_adapter_when_switch_enabled(
    session_factory: sessionmaker[Session],
) -> None:
    container = ProfitReconContainer(
        _settings(demo_fake_data_enabled=True), session_factory
    )
    with container.service() as service:
        record = service.run_profit_bridge(
            skus=["TEE-RD-XL"],
            start=date(2025, 12, 2),
            end=date(2025, 12, 31),
            actor="planner",
        )
    assert record.result["demoSimulation"] is True
    assert record.result["netSales"] is not None


def test_profit_container_request_override_enables_demo_even_when_config_off(
    session_factory: sessionmaker[Session],
) -> None:
    container = ProfitReconContainer(
        _settings(demo_fake_data_enabled=False), session_factory
    )
    with container.service(demo_simulation=True) as service:
        record = service.run_profit_bridge(
            skus=["TEE-RD-XL"],
            start=date(2025, 12, 2),
            end=date(2025, 12, 31),
            actor="planner",
        )
    assert record.result["demoSimulation"] is True


def test_ads_container_request_override_enables_demo_even_when_config_off(
    session_factory: sessionmaker[Session],
) -> None:
    container = AdsOperationsContainer(
        _settings(demo_fake_data_enabled=False), session_factory
    )
    with session_factory() as session:
        run = container.service(session, demo_simulation=True).analyze(
            AdTrafficQuery(
                dimension=AdDimension.KEYWORDS,
                date_from=date(2025, 11, 1),
                date_to=date(2025, 11, 30),
            ),
            role=AdsRole.PLANNER,
        )
    assert '"demoSimulation": true' in run.result_json
