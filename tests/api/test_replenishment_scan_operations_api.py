"""补货扫描历史、明细、失败重试与定时配置 API 测试（假 ERP，不触网）。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from contexts.supply_chain.domain.models import DataSourceError, Role
from tests.api.api_support import ApiHarness
from tests.integration.orchestration_support import AS_OF

BASE = "/api/v1/supply-chain"


@pytest.fixture
def planner(api: ApiHarness) -> dict[str, str]:
    """planner 登录态请求头。"""
    return api.login_headers("planner")


@pytest.fixture
def buyer(api: ApiHarness) -> dict[str, str]:
    """buyer 登录态请求头。"""
    return api.login_headers("buyer")


@pytest.fixture
def viewer(api: ApiHarness) -> dict[str, str]:
    """viewer 登录态请求头。"""
    return api.login_headers("viewer")


@pytest.fixture
def finance(api: ApiHarness) -> dict[str, str]:
    """finance 登录态请求头。"""
    return api.login_headers("finance")


def _create_scan(api: ApiHarness, headers: dict[str, str]) -> str:
    """手动触发一次扫描（TestClient 下后台任务同步执行完成），返回 scanId。"""
    resp = api.client.post(
        f"{BASE}/replenishment-scans", json={"asOf": "2026-03-31"}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]["scanId"]


def test_scan_history_and_items_pagination_and_auth(
    api: ApiHarness,
    planner: dict[str, str],
    viewer: dict[str, str],
    finance: dict[str, str],
) -> None:
    """历史分页列表与明细接口：计数/字段、状态筛选、404、参数校验与角色权限。"""
    ok_scan_id = _create_scan(api, planner)
    api.master.errors["daily_avg"] = DataSourceError("sales timeout")
    failed_scan_id = _create_scan(api, planner)
    api.master.errors.pop("daily_avg", None)

    history = api.client.get(f"{BASE}/replenishment-scans", headers=planner)
    assert history.status_code == 200, history.text
    data = history.json()["data"]
    assert data["total"] == 2
    assert data["page"] == 1
    assert data["pageSize"] == 20
    assert {item["scanId"] for item in data["items"]} == {ok_scan_id, failed_scan_id}
    item_keys = set(data["items"][0])
    assert {
        "scanId",
        "asOf",
        "status",
        "trigger",
        "triggeredBy",
        "scannedCount",
        "suggestedCount",
        "noReplenishmentCount",
        "stoppedCount",
        "failedCount",
        "errorMessage",
        "startedAt",
        "finishedAt",
    }.issubset(item_keys)

    page_two = api.client.get(
        f"{BASE}/replenishment-scans",
        params={"page": 2, "pageSize": 1},
        headers=planner,
    )
    assert page_two.status_code == 200, page_two.text
    assert page_two.json()["data"]["total"] == 2
    assert len(page_two.json()["data"]["items"]) == 1
    assert page_two.json()["data"]["pageSize"] == 1

    assert api.client.get(f"{BASE}/replenishment-scans", headers=viewer).status_code == 200
    assert api.client.get(f"{BASE}/replenishment-scans", headers=finance).status_code == 403
    assert api.client.get(f"{BASE}/replenishment-scans").status_code == 401

    for params in ({"page": 0}, {"pageSize": 101}, {"page": "abc"}):
        resp = api.client.get(
            f"{BASE}/replenishment-scans", params=params, headers=planner
        )
        assert resp.status_code == 400, (params, resp.text)
        assert resp.json()["code"] == 40000

    suggested_items = api.client.get(
        f"{BASE}/replenishment-scans/{ok_scan_id}/items",
        params={"status": "suggested"},
        headers=viewer,
    )
    assert suggested_items.status_code == 200, suggested_items.text
    suggested_body = suggested_items.json()["data"]
    assert suggested_body["total"] == 1
    assert suggested_body["page"] == 1
    assert suggested_body["pageSize"] == 100
    suggested = suggested_body["items"][0]
    assert suggested["sku"] == "TEE-RD-S"
    assert suggested["status"] == "suggested"
    assert suggested["stopReason"] is None
    assert suggested["errorMessage"] is None
    assert suggested["suggestedQty"] == 72
    assert suggested["dailyAvg"] == 4
    assert suggested["recommendedSupplier"] == "SUP-B"

    failed_items = api.client.get(
        f"{BASE}/replenishment-scans/{failed_scan_id}/items",
        params={"status": "failed"},
        headers=planner,
    )
    assert failed_items.status_code == 200, failed_items.text
    failed_body = failed_items.json()["data"]
    assert failed_body["total"] == 1
    assert failed_body["items"][0]["status"] == "failed"
    assert "sales timeout" in failed_body["items"][0]["errorMessage"]
    assert failed_body["items"][0]["stopReason"] is None

    missing = api.client.get(
        f"{BASE}/replenishment-scans/scan-missing/items", headers=planner
    )
    assert missing.status_code == 404
    assert missing.json()["code"] == 40400
    for params in ({"status": "bogus"}, {"page": 0}, {"pageSize": 201}):
        resp = api.client.get(
            f"{BASE}/replenishment-scans/{ok_scan_id}/items",
            params=params,
            headers=planner,
        )
        assert resp.status_code == 400, (params, resp.text)
        assert resp.json()["code"] == 40000
    assert (
        api.client.get(
            f"{BASE}/replenishment-scans/{ok_scan_id}/items", headers=finance
        ).status_code
        == 403
    )
    assert (
        api.client.get(f"{BASE}/replenishment-scans/{ok_scan_id}/items").status_code
        == 401
    )


def test_retry_failed_endpoint_creates_new_batch(
    api: ApiHarness,
    planner: dict[str, str],
    buyer: dict[str, str],
    viewer: dict[str, str],
) -> None:
    """重试失败项：新建 retry 批次并后台执行；无失败项 400、不存在 404、冲突 409、权限。"""
    api.master.errors["daily_avg"] = DataSourceError("sales timeout")
    source_id = _create_scan(api, planner)
    api.master.errors.pop("daily_avg", None)
    source_detail = api.client.get(
        f"{BASE}/replenishment-scans/{source_id}", headers=planner
    ).json()["data"]
    assert source_detail["status"] == "failed"
    assert source_detail["failedCount"] == 1

    assert (
        api.client.post(
            f"{BASE}/replenishment-scans/{source_id}/retry-failed", headers=viewer
        ).status_code
        == 403
    )
    assert (
        api.client.post(
            f"{BASE}/replenishment-scans/{source_id}/retry-failed"
        ).status_code
        == 401
    )
    missing = api.client.post(
        f"{BASE}/replenishment-scans/scan-missing/retry-failed", headers=planner
    )
    assert missing.status_code == 404
    assert missing.json()["code"] == 40400

    retry = api.client.post(
        f"{BASE}/replenishment-scans/{source_id}/retry-failed", headers=buyer
    )
    assert retry.status_code == 200, retry.text
    created = retry.json()["data"]
    assert created["status"] == "running"
    assert created["trigger"] == "retry"
    assert created["triggeredBy"] == "buyer"
    assert created["asOf"] == "2026-03-31"
    assert created["scanId"] != source_id

    finished = api.client.get(
        f"{BASE}/replenishment-scans/{created['scanId']}", headers=planner
    ).json()["data"]
    assert finished["status"] == "completed"
    assert finished["scannedCount"] == 1
    assert finished["suggestedCount"] == 1

    source_after = api.client.get(
        f"{BASE}/replenishment-scans/{source_id}", headers=planner
    ).json()["data"]
    assert source_after["status"] == "failed"
    assert source_after["failedCount"] == 1

    # 无失败项的批次重试返回 400。
    ok_scan_id = _create_scan(api, planner)
    no_failed = api.client.post(
        f"{BASE}/replenishment-scans/{ok_scan_id}/retry-failed", headers=planner
    )
    assert no_failed.status_code == 400
    assert no_failed.json()["code"] == 40000
    assert "没有失败" in no_failed.json()["message"]

    # 已有运行中扫描时冲突 409。
    with api.service() as service:
        service.start_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
    conflict = api.client.post(
        f"{BASE}/replenishment-scans/{source_id}/retry-failed", headers=planner
    )
    assert conflict.status_code == 409
    assert conflict.json()["code"] == 40900


def test_scan_schedule_api_defaults_update_permissions_and_validation(
    api: ApiHarness,
    planner: dict[str, str],
    buyer: dict[str, str],
    viewer: dict[str, str],
    finance: dict[str, str],
) -> None:
    """定时配置接口：默认暂停/08:00；仅 planner 可改；展示下次执行时间并校验请求。"""
    initial = api.client.get(f"{BASE}/replenishment-scan-schedule", headers=viewer)
    assert initial.status_code == 200, initial.text
    data = initial.json()["data"]
    assert data["enabled"] is False
    assert data["dailyTime"] == "08:00"
    assert data["asOf"] is None
    assert data["updatedBy"] == "system"
    assert data["updatedAt"]
    assert data["nextRunAt"] is None

    assert (
        api.client.get(
            f"{BASE}/replenishment-scan-schedule", headers=finance
        ).status_code
        == 403
    )
    assert (
        api.client.get(f"{BASE}/replenishment-scan-schedule").status_code == 401
    )
    for headers in (buyer, viewer, finance):
        forbidden = api.client.put(
            f"{BASE}/replenishment-scan-schedule",
            json={"enabled": True, "dailyTime": "09:30"},
            headers=headers,
        )
        assert forbidden.status_code == 403
        assert forbidden.json()["code"] == 40300
    assert (
        api.client.put(
            f"{BASE}/replenishment-scan-schedule",
            json={"enabled": True, "dailyTime": "09:30"},
        ).status_code
        == 401
    )

    for payload in (
        {"enabled": True, "dailyTime": "25:00"},
        {"enabled": True, "dailyTime": "8:00"},
        {"enabled": True, "dailyTime": "09:30", "extra": 1},
        {"enabled": True, "dailyTime": "09:30", "asOf": "not-a-date"},
        {"dailyTime": "09:30"},
        {"enabled": True},
    ):
        resp = api.client.put(
            f"{BASE}/replenishment-scan-schedule", json=payload, headers=planner
        )
        assert resp.status_code == 400, (payload, resp.text)
        assert resp.json()["code"] == 40000

    updated = api.client.put(
        f"{BASE}/replenishment-scan-schedule",
        json={"enabled": True, "dailyTime": "09:30", "asOf": "2026-11-19"},
        headers=planner,
    )
    assert updated.status_code == 200, updated.text
    updated_data = updated.json()["data"]
    assert updated_data["enabled"] is True
    assert updated_data["dailyTime"] == "09:30"
    assert updated_data["asOf"] == "2026-11-19"
    assert updated_data["updatedBy"] == "planner"
    assert updated_data["nextRunAt"] is not None

    fetched = api.client.get(f"{BASE}/replenishment-scan-schedule", headers=buyer)
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["data"]["enabled"] is True
    assert fetched.json()["data"]["asOf"] == "2026-11-19"
    assert fetched.json()["data"]["nextRunAt"] == updated_data["nextRunAt"]

    paused = api.client.put(
        f"{BASE}/replenishment-scan-schedule",
        json={"enabled": False, "dailyTime": "09:30", "asOf": None},
        headers=planner,
    )
    assert paused.status_code == 200, paused.text
    paused_data = paused.json()["data"]
    assert paused_data["enabled"] is False
    assert paused_data["asOf"] is None
    assert paused_data["nextRunAt"] is None


def test_lifespan_starts_and_stops_scan_scheduler(tmp_path: Path) -> None:
    """应用生命周期：配置开启时启动调度器线程，退出时停止（默认配置暂停不触发扫描）。"""
    api = ApiHarness(tmp_path, replenishment_scheduler_enabled=True)
    try:
        with TestClient(api.app):
            scheduler = getattr(api.app.state, "scan_scheduler", None)
            assert scheduler is not None
            assert scheduler.is_running is True
        assert scheduler.is_running is False
        assert api.master.scan_context_calls == 0
    finally:
        api.close()
