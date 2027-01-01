"""广告经营总览与 ERP 活动列表 API 测试（Fake ERP，不触网）。"""

from __future__ import annotations

import dataclasses

import pytest

from contexts.ads_operations.domain.models import AdReportSummary, AdsDataSourceError
from contexts.ads_operations.infrastructure.fake_ad_adapter import sample_ad_rows
from tests.api.api_support import ApiHarness

BASE = "/api/v1/ads-operations"


@pytest.fixture
def api(tmp_path) -> ApiHarness:
    harness = ApiHarness(tmp_path, _env_file=None, llm_api_key="", llm_model="")
    rows = sample_ad_rows()
    # 重复活动行用于验证活动下拉去重
    rows.append(dataclasses.replace(rows[0], keyword_text="second tees"))
    harness.ads_traffic.rows = rows
    harness.ads_traffic.report = AdReportSummary(
        granularity="month",
        source_count=2,
        metrics=[
            ["广告花费", "$100.00", "USD，当前筛选"],
            ["广告销售额", "$400.00", "USD，归因销售"],
            ["整体 ACOS", "25.00%", "花费 / 归因销售"],
            ["ROAS", "4.00", "归因销售 / 花费"],
        ],
        headers=["期间", "记录数", "归因销售额（USD）", "店铺"],
        rows=[["2025-11", "2", "400.00", "演示店铺 A"]],
    )
    try:
        yield harness
    finally:
        harness.close()


@pytest.fixture
def planner(api: ApiHarness) -> dict[str, str]:
    return api.login_headers("planner")


@pytest.fixture
def viewer(api: ApiHarness) -> dict[str, str]:
    return api.login_headers("viewer")


@pytest.fixture
def finance(api: ApiHarness) -> dict[str, str]:
    return api.login_headers("finance")


def test_overview_api_returns_global_report_totals_and_warning(
    api: ApiHarness, planner: dict[str, str], viewer: dict[str, str], finance: dict[str, str]
) -> None:
    """总览：曝光/点击/CTR 来自 ad-report 汇总行求和 + ad-traffic 总记录数；只读不落库。"""
    assert api.client.get(f"{BASE}/overview").status_code == 401
    denied = api.client.get(f"{BASE}/overview", headers=finance)
    assert denied.status_code == 403 and denied.json()["code"] == 40300

    resp = api.client.get(f"{BASE}/overview", headers=viewer)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["sourceCount"] == 3
    assert data["metrics"] == [
        {"label": "曝光量", "value": "157,596,045", "note": ""},
        {"label": "点击量", "value": "6,529,494", "note": ""},
        {"label": "整体 CTR", "value": "4.14%", "note": ""},
        {"label": "广告花费", "value": "$100.00", "note": "USD，当前筛选"},
        {"label": "广告销售额", "value": "$400.00", "note": "USD，归因销售"},
        {"label": "整体 ACOS", "value": "25.00%", "note": "花费 / 归因销售"},
        {"label": "ROAS", "value": "4.00", "note": "归因销售 / 花费"},
    ]
    assert data["periodNote"] == "统计期间未标明"
    assert any("未提供月份、币种和归因窗口" in item for item in data["warnings"])
    assert any("活动分析" in item for item in data["warnings"])
    assert data["reportAvailable"] is True
    # 查询总览不写分析历史
    history = api.client.get(f"{BASE}/analyses", headers=planner).json()["data"]
    assert history["total"] == 0
    # 调用新端口方法各一次
    assert ("count_traffic_records", {}) in api.ads_traffic.calls
    assert any(name == "fetch_report" for name, _ in api.ads_traffic.calls)


def test_overview_api_degrades_when_report_fails(
    api: ApiHarness, planner: dict[str, str], viewer: dict[str, str]
) -> None:
    """ad-report 失败时仍返回来源记录数并给出降级提示，不抛 500。"""
    api.ads_traffic.errors["fetch_report"] = AdsDataSourceError("report down")
    resp = api.client.get(f"{BASE}/overview", headers=planner)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["sourceCount"] == 3
    assert [item["label"] for item in data["metrics"]] == ["曝光量", "点击量", "整体 CTR"]
    assert data["reportAvailable"] is False
    assert any("汇总报表读取失败" in item for item in data["warnings"])


def test_campaigns_api_dedupes_first_page_and_checks_permissions(
    api: ApiHarness, planner: dict[str, str], viewer: dict[str, str], finance: dict[str, str]
) -> None:
    """活动列表：返回 campaignId + campaignName + label；去重保序；只读权限。"""
    assert api.client.get(f"{BASE}/campaigns").status_code == 401
    assert api.client.get(f"{BASE}/campaigns", headers=finance).status_code == 403

    resp = api.client.get(f"{BASE}/campaigns", headers=viewer)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["items"] == [
        {"campaignId": 1001, "campaignName": "DEMO-US-TEE", "label": "1001 · DEMO-US-TEE"},
        {"campaignId": 1002, "campaignName": "DEMO-US-HOODIE", "label": "1002 · DEMO-US-HOODIE"},
    ]
    assert data["total"] == 2
    assert ("fetch_campaigns", {"limit": 100}) in api.ads_traffic.calls
    # limit 参数透传与校验
    limited = api.client.get(f"{BASE}/campaigns", params={"limit": 1}, headers=planner)
    assert limited.status_code == 200
    assert len(limited.json()["data"]["items"]) == 1
    bad = api.client.get(f"{BASE}/campaigns", params={"limit": 0}, headers=planner)
    assert bad.status_code == 400


def test_campaigns_api_maps_erp_failure(api: ApiHarness, planner: dict[str, str]) -> None:
    """ERP 活动读取失败时统一 500 脱敏错误。"""
    api.ads_traffic.errors["fetch_campaigns"] = AdsDataSourceError("erp down")
    resp = api.client.get(f"{BASE}/campaigns", headers=planner)
    assert resp.status_code == 500
    assert "erp down" not in resp.text
