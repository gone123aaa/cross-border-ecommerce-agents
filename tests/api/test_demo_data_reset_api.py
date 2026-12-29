"""供应链演示数据一键重置 API 测试（Fake ERP，不触网）。

覆盖：仅 planner 可调用（401/403）；清空运行链路数据并复位 Fake ERP 序号；
保留补货扫描批次、策略版本、定时配置、平台控制台动作账本与其他模块数据；
运行中扫描批次返回 409。
"""

from __future__ import annotations

import pytest

from contexts.supply_chain.domain.models import Role
from tests.api.api_support import ApiHarness
from tests.integration.orchestration_support import AS_OF, SKU

BASE = "/api/v1/supply-chain"
RESET_URL = f"{BASE}/demo-data/reset"
PLATFORM_ROUTE_URL = "/api/v1/platform/control-plane/route"
PLATFORM_LEDGER_URL = "/api/v1/platform/control-plane/ledger"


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


def _prepare_pipeline(api: ApiHarness, planner: dict[str, str]) -> dict:
    """创建扫描批次与一条自动路由运行（生成草稿/采购单/账本/幂等键）。"""
    scan = api.client.post(
        f"{BASE}/replenishment-scans", json={"asOf": "2026-03-31"}, headers=planner
    )
    assert scan.status_code == 200, scan.text
    scan_id = scan.json()["data"]["scanId"]
    run = api.client.post(
        f"{BASE}/replenishment-scans/{scan_id}/runs",
        json={"sku": SKU, "idempotencyKey": "idem-reset-api"},
        headers=planner,
    )
    assert run.status_code == 200, run.text
    return run.json()["data"]


def test_reset_endpoint_permissions_and_clears_only_pipeline(
    api: ApiHarness,
    planner: dict[str, str],
    buyer: dict[str, str],
    viewer: dict[str, str],
    finance: dict[str, str],
) -> None:
    """重置接口：仅 planner；清空链路数据并保留扫描/平台账本/策略；重置后序号复位。"""
    run = _prepare_pipeline(api, planner)
    assert "PO-2026-0001" in run["explanation"]

    # 平台控制台账本（应保留）
    platform = api.client.post(
        PLATFORM_ROUTE_URL,
        headers=planner,
        json={
            "module": "supply_chain",
            "action": "create_purchase_order",
            "amount": 4800,
            "agent": "platform_console",
        },
    )
    assert platform.status_code == 200, platform.text
    platform_ledger_before = api.client.get(
        PLATFORM_LEDGER_URL, headers=planner
    ).json()["data"]["total"]
    assert platform_ledger_before == 1

    # 平台策略版本（应保留）
    versions_before = api.client.get(
        "/api/v1/platform/control-plane/policy-versions", headers=planner
    ).json()["data"]

    assert api.client.post(RESET_URL).status_code == 401
    for headers in (buyer, viewer, finance):
        denied = api.client.post(RESET_URL, headers=headers)
        assert denied.status_code == 403, denied.text
        assert denied.json()["code"] == 40300
    # 越权请求不改变数据
    assert (
        api.client.get(f"{BASE}/runs", headers=planner).json()["data"]["total"] == 1
    )

    reset = api.client.post(RESET_URL, headers=planner)
    assert reset.status_code == 200, reset.text
    data = reset.json()["data"]
    assert data["cleared"] == {
        "runs": 1,
        "runCheckpoints": data["cleared"]["runCheckpoints"],
        "drafts": 1,
        "approvals": 0,
        "purchaseOrders": 1,
        "actionLedger": data["cleared"]["actionLedger"],
        "idempotencyKeys": 1,
    }
    assert data["cleared"]["runCheckpoints"] >= 1
    assert data["cleared"]["actionLedger"] >= 1
    assert data["erpSequenceReset"] is True
    assert data["total"] == sum(data["cleared"].values())

    for path in ("runs", "drafts", "approvals", "purchase-orders", "ledger"):
        listed = api.client.get(f"{BASE}/{path}", headers=planner).json()["data"]
        assert listed["total"] == 0, (path, listed)

    # 保留：扫描批次与推荐候选、平台账本、平台策略版本、定时配置
    scans = api.client.get(f"{BASE}/replenishment-scans", headers=planner).json()["data"]
    assert scans["total"] == 1
    candidates = api.client.get(
        f"{BASE}/replenishment-candidates", headers=planner
    ).json()["data"]
    assert candidates["scan"] is not None and candidates["total"] == 1
    platform_ledger_after = api.client.get(
        PLATFORM_LEDGER_URL, headers=planner
    ).json()["data"]["total"]
    assert platform_ledger_after == 1
    versions_after = api.client.get(
        "/api/v1/platform/control-plane/policy-versions", headers=planner
    ).json()["data"]
    assert versions_after == versions_before
    schedule = api.client.get(
        f"{BASE}/replenishment-scan-schedule", headers=planner
    ).json()["data"]
    assert schedule["enabled"] is False

    # Fake ERP 序号复位：再次运行同 SKU 重新得到 PO-2026-0001
    scan_id = scans["items"][0]["scanId"]
    rerun = api.client.post(
        f"{BASE}/replenishment-scans/{scan_id}/runs",
        json={"sku": SKU, "idempotencyKey": "idem-reset-api-2"},
        headers=planner,
    )
    assert rerun.status_code == 200, rerun.text
    rerun_data = rerun.json()["data"]
    assert "PO-2026-0001" in rerun_data["explanation"]
    orders = api.client.get(f"{BASE}/purchase-orders", headers=planner).json()["data"]
    assert orders["total"] == 1
    assert orders["items"][0]["poNo"] == "PO-2026-0001"


def test_reset_endpoint_rejects_running_scan(
    api: ApiHarness, planner: dict[str, str]
) -> None:
    """存在运行中的补货扫描批次时返回 409，已有链路数据不被清空。"""
    _prepare_pipeline(api, planner)
    with api.service() as service:
        running = service.start_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)

    conflict = api.client.post(RESET_URL, headers=planner)
    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["code"] == 40900
    assert (
        api.client.get(f"{BASE}/runs", headers=planner).json()["data"]["total"] == 1
    )
    assert (
        api.client.get(f"{BASE}/purchase-orders", headers=planner).json()["data"]["total"]
        == 1
    )
    assert (
        api.client.get(
            f"{BASE}/replenishment-scans/{running.scan_id}", headers=planner
        ).json()["data"]["status"]
        == "running"
    )
