"""广告经营总览与活动列表的领域解析、服务与适配器集成测试（不触网）。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from alembic.config import Config
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from contexts.ads_operations.application.service import AdsOperationsService
from contexts.ads_operations.domain.models import (
    AdReportSummary,
    AdsDataSourceError,
    AdsPermissionDenied,
    AdsRole,
)
from contexts.ads_operations.domain.rules import extract_report_metrics
from contexts.ads_operations.infrastructure.demo_fake_adapter import (
    DemoFakeAdTrafficRepository,
)
from contexts.ads_operations.infrastructure.erp_ad_adapter import ErpAdTrafficAdapter
from contexts.ads_operations.infrastructure.fake_ad_adapter import (
    FakeAdTrafficRepository,
    sample_ad_rows,
)
from contexts.ads_operations.infrastructure.repositories import SqlAdsAnalysisRepository
from shared.infrastructure.db.session import create_db_engine, create_session_factory

REPO_ROOT = Path(__file__).resolve().parents[2]


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture
def session_factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    url = f"sqlite:///{tmp_path / 'ads_overview.db'}"
    command.upgrade(_alembic_config(url), "head")
    engine = create_db_engine(url)
    try:
        yield create_session_factory(engine)
    finally:
        engine.dispose()


def test_extract_report_metrics_parses_label_value_note():
    """解析 ad-report.metrics 的 [标签, 值, 说明] 列表；缺项跳过不伪造。"""
    report = AdReportSummary(
        granularity="month",
        source_count=22333,
        metrics=[
            ["广告花费", "$5,531,217.81", "USD，当前筛选"],
            ["广告销售额", "$23,050,749.15", "USD，归因销售"],
            ["整体 ACOS", "24.00%", "花费 / 归因销售"],
            ["ROAS", "4.17"],
            ["", "ignored"],
            None,
        ],
    )
    assert extract_report_metrics(report) == [
        {"label": "广告花费", "value": "$5,531,217.81", "note": "USD，当前筛选"},
        {"label": "广告销售额", "value": "$23,050,749.15", "note": "USD，归因销售"},
        {"label": "整体 ACOS", "value": "24.00%", "note": "花费 / 归因销售"},
        {"label": "ROAS", "value": "4.17", "note": ""},
    ]
    assert extract_report_metrics(AdReportSummary(granularity="month")) == []


def test_service_overview_and_campaigns_permissions_and_degrade(
    session_factory: sessionmaker[Session],
) -> None:
    rows = sample_ad_rows()
    report = AdReportSummary(
        granularity="month",
        source_count=2,
        metrics=[
            ["广告花费", "$100.00", "USD，当前筛选"],
            ["整体 ACOS", "25.00%", "花费 / 归因销售"],
        ],
        headers=["期间", "记录数", "归因销售额（USD）", "店铺"],
        rows=[["2025-11", "2", "400.00", "演示店铺 A"]],
    )
    traffic = FakeAdTrafficRepository(rows=rows, report=report)
    with session_factory() as session:
        service = AdsOperationsService(
            traffic=traffic, analyses=SqlAdsAnalysisRepository(session)
        )
        for role in (AdsRole.FINANCE,):
            with pytest.raises(AdsPermissionDenied):
                service.get_overview(role=role)
            with pytest.raises(AdsPermissionDenied):
                service.list_campaigns(role=role)

        overview = service.get_overview(role=AdsRole.VIEWER)
        assert overview["sourceCount"] == 2
        assert overview["metrics"] == [
            {"label": "曝光量", "value": "157,596,045", "note": ""},
            {"label": "点击量", "value": "6,529,494", "note": ""},
            {"label": "整体 CTR", "value": "4.14%", "note": ""},
            {"label": "广告花费", "value": "$100.00", "note": "USD，当前筛选"},
            {"label": "整体 ACOS", "value": "25.00%", "note": "花费 / 归因销售"},
        ]
        assert overview["reportAvailable"] is True
        assert overview["periodNote"] == "统计期间未标明"
        assert any("未提供月份、币种和归因窗口" in item for item in overview["warnings"])

        campaigns = service.list_campaigns(role=AdsRole.BUYER)
        assert [item["campaignId"] for item in campaigns["items"]] == [1001, 1002]
        assert campaigns["items"][0]["label"] == "1001 · DEMO-US-TEE"

        traffic.errors["fetch_report"] = AdsDataSourceError("report down")
        degraded = service.get_overview(role=AdsRole.PLANNER)
        assert [item["label"] for item in degraded["metrics"]] == ["曝光量", "点击量", "整体 CTR"]
        assert degraded["reportAvailable"] is False
        assert any("汇总报表读取失败" in item for item in degraded["warnings"])


def test_demo_adapter_supports_overview_and_campaigns() -> None:
    """演示模拟适配器支持总览与活动列表。"""
    traffic = DemoFakeAdTrafficRepository()
    assert traffic.count_traffic_records() > 0
    campaigns = traffic.fetch_campaigns(limit=100)
    assert campaigns
    assert campaigns[0].campaign_id > 0
    assert campaigns[0].campaign_name
    report = traffic.fetch_report("month")
    metrics = extract_report_metrics(report)
    assert [item["label"] for item in metrics] == ["广告花费", "广告销售额", "整体 ACOS", "ROAS"]


def test_erp_adapter_count_traffic_records_and_fetch_campaigns_request_shape():
    """ERP 适配器 count/fetch_campaigns 只发送已验证参数，并按 campaign_id 去重。"""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/auth-server/oauth/access-token":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "message": "ok",
                    "data": {"access_token": "tok-1", "expires_in": 7200},
                },
            )
        assert request.url.path == "/api/v1/ad-traffic"
        assert request.url.params.get("dimension") == "keywords"
        assert request.url.params.get("offset") == "0"
        limit = request.url.params.get("limit")
        if limit == "1":
            return httpx.Response(200, json={"total": 43920, "items": [{}]})
        return httpx.Response(
            200,
            json={
                "total": 43920,
                "items": [
                    {"campaign_id": 11071, "campaign_name": "活动 A", "keyword_text": "k1"},
                    {"campaign_id": 11072, "campaign_name": "活动 B", "keyword_text": "k2"},
                    {"campaign_id": 11071, "campaign_name": "活动 A", "keyword_text": "k3"},
                    {"campaign_id": None, "campaign_name": "无 ID"},
                ],
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = ErpAdTrafficAdapter("https://erp.test", "admin", "secret", client=client)
    try:
        assert adapter.count_traffic_records() == 43920
        campaigns = adapter.fetch_campaigns(limit=100)
        assert [(item.campaign_id, item.campaign_name) for item in campaigns] == [
            (11071, "活动 A"),
            (11072, "活动 B"),
        ]
    finally:
        adapter.close()
