"""平台控制台 API 测试：仅 planner 可访问、路由判定、全局账本与账号只读。"""

from __future__ import annotations

import pytest

from tests.api.api_support import ApiHarness


@pytest.fixture
def api(tmp_path):
    harness = ApiHarness(tmp_path, erp_write_enabled=False, llm_model="", llm_api_key="")
    try:
        yield harness
    finally:
        harness.close()


def _planner(api: ApiHarness) -> dict[str, str]:
    return api.login_headers("planner")


def test_overview_requires_planner_and_returns_modules_and_flags(api: ApiHarness):
    resp = api.client.get("/api/v1/platform/console/overview")
    assert resp.status_code == 401

    resp = api.client.get(
        "/api/v1/platform/console/overview", headers=_planner(api)
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert [m["key"] for m in data["modules"]] == ["supply_chain"]
    assert data["modules"][0]["policy"]["version"] == "v1"
    assert data["modules"][0]["actions"][0] == {
        "key": "read",
        "label": "只读查询",
        "description": "查看库存、决策与看板（只读始终自动放行）",
        "kind": "read",
    }
    assert data["ledgerStats"] == {"total": 0, "platform": 0, "legacy": 0}
    assert data["recentLedger"] == []
    assert data["systemFlags"] == {"erpWriteEnabled": False, "llmConfigured": False}


def test_overview_flags_reflect_settings_without_exposing_secrets(tmp_path):
    harness = ApiHarness(
        tmp_path,
        erp_write_enabled=True,
        llm_base_url="https://llm.test/v1",
        llm_model="test-model",
        llm_api_key="secret-key",
    )
    try:
        resp = harness.client.get(
            "/api/v1/platform/console/overview", headers=harness.login_headers("planner")
        )
        assert resp.status_code == 200
        body = resp.text
        assert "secret-key" not in body
        flags = resp.json()["data"]["systemFlags"]
        assert flags == {"erpWriteEnabled": True, "llmConfigured": True}
    finally:
        harness.close()


@pytest.mark.parametrize("username", ["buyer", "viewer", "finance"])
def test_non_planner_roles_are_forbidden_on_all_platform_routes(api: ApiHarness, username: str):
    headers = api.login_headers(username)
    requests = [
        ("get", "/api/v1/platform/console/overview", None),
        (
            "post",
            "/api/v1/platform/control-plane/route",
            {"module": "supply_chain", "action": "read", "amount": 0},
        ),
        ("get", "/api/v1/platform/control-plane/ledger", None),
        ("get", "/api/v1/platform/users", None),
    ]
    for method, url, payload in requests:
        kwargs = {"json": payload} if payload else {}
        resp = getattr(api.client, method)(url, headers=headers, **kwargs)
        assert resp.status_code == 403, (username, url, resp.text)


def test_route_action_writes_ledger_and_ledger_lists_it(api: ApiHarness):
    headers = _planner(api)
    resp = api.client.post(
        "/api/v1/platform/control-plane/route",
        headers=headers,
        json={
            "module": "supply_chain",
            "action": "create_purchase_order",
            "amount": 4800,
            "agent": "procurement_agent",
            "target": "白T恤",
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["module"] == "supply_chain"
    assert data["action"] == "create_purchase_order"
    assert data["actionLabel"] == "创建采购单"
    assert data["amount"] == "4800"
    assert data["riskLevel"] == "low"
    assert data["decision"] == "auto"
    assert data["approvalRequired"] is False
    assert data["requiredApprovers"] == []
    assert data["autonomyLevel"] == "auto"
    assert data["policyAutonomyLevel"] == "auto"
    assert data["autonomyOverridden"] is False
    assert data["policyVersion"] == "v1"
    assert data["ledgerRecordId"] >= 1
    assert data["ledgerObjectId"] == f"platform-{data['ledgerRecordId']}"
    assert "4800" in data["explanation"]

    ledger = api.client.get(
        "/api/v1/platform/control-plane/ledger", headers=headers, params={"module": "supply_chain"}
    )
    assert ledger.status_code == 200, ledger.text
    page = ledger.json()["data"]
    assert page["total"] == 1
    assert page["page"] == 1
    assert page["pageSize"] == 20
    item = page["items"][0]
    assert item["recordId"] == data["ledgerRecordId"]
    assert item["source"] == "platform"
    assert item["module"] == "supply_chain"
    assert item["action"] == "create_purchase_order"
    assert item["amount"] == "4800"
    assert item["riskLevel"] == "low"
    assert item["decision"] == "auto"
    assert item["createdAt"].endswith("+00:00") or item["createdAt"].endswith("Z")


def test_route_action_simulation_and_validation_errors(api: ApiHarness):
    headers = _planner(api)
    resp = api.client.post(
        "/api/v1/platform/control-plane/route",
        headers=headers,
        json={
            "module": "supply_chain",
            "action": "create_purchase_order",
            "amount": 800000,
            "autonomyLevel": "semi_auto",
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["decision"] == "multi_approval"
    assert data["autonomyLevel"] == "semi_auto"
    assert data["policyAutonomyLevel"] == "auto"
    assert data["autonomyOverridden"] is True
    assert data["requiredApprovers"] == ["采购经理", "财务", "负责人"]
    assert data["agent"] == "platform_console"

    invalid_cases = [
        {"module": "unknown", "action": "read", "amount": 0},
        {"module": "supply_chain", "action": "unknown", "amount": 0},
        {"module": "advertising", "action": "read", "amount": 0},
        {"module": "profit_recon", "action": "confirm_analysis", "amount": 0},
        {"module": "product_research", "action": "run_research", "amount": 0},
        {"module": "supply_chain", "action": "read", "amount": -1},
        {"module": "supply_chain", "action": "read", "amount": 0, "autonomyLevel": "bad"},
        {"module": "supply_chain", "action": "read", "amount": 0, "extra": 1},
        {"module": "supply_chain", "action": "read", "amount": 0, "agent": "x" * 65},
        {"module": "supply_chain", "action": "read", "amount": 0, "target": "x" * 129},
    ]
    for payload in invalid_cases:
        bad = api.client.post(
            "/api/v1/platform/control-plane/route", headers=headers, json=payload
        )
        assert bad.status_code == 400, (payload, bad.status_code, bad.text)


def test_ledger_query_validation_and_users_directory(api: ApiHarness):
    headers = _planner(api)
    bad_queries = [
        {"page": 0},
        {"pageSize": 0},
        {"pageSize": 101},
        {"page": "x"},
        {"start": "2026-12-26", "end": "2026-12-25"},
    ]
    for params in bad_queries:
        resp = api.client.get(
            "/api/v1/platform/control-plane/ledger", headers=headers, params=params
        )
        assert resp.status_code == 400, (params, resp.text)

    users = api.client.get("/api/v1/platform/users", headers=headers)
    assert users.status_code == 200, users.text
    items = users.json()["data"]["items"]
    assert [(u["username"], u["role"], u["displayName"]) for u in items] == [
        ("planner", "planner", "计划员"),
        ("buyer", "buyer", "采购员"),
        ("viewer", "viewer", "查看者"),
        ("finance", "finance", "财务"),
    ]
    assert all(set(u) == {"username", "role", "displayName", "createdAt"} for u in items)
    assert "hash" not in users.text.lower() or "$2b$" not in users.text
    assert "$2b$" not in users.text


def test_update_policy_is_planner_only_and_validated(api: ApiHarness):
    headers = _planner(api)
    url = "/api/v1/platform/control-plane/policy"

    denied = api.client.put(
        url,
        headers=api.login_headers("buyer"),
        json={"autoLimit": 20000, "approvalLimit": 800000, "autonomyLevel": "semi_auto"},
    )
    assert denied.status_code == 403

    invalid_cases = [
        {"autoLimit": 20000, "approvalLimit": 10000, "autonomyLevel": "auto"},
        {"autoLimit": -1, "approvalLimit": 10000, "autonomyLevel": "auto"},
        {"autoLimit": 10000, "approvalLimit": 500000, "autonomyLevel": "bad"},
        {"autoLimit": 10000, "approvalLimit": 500000},
        {"autoLimit": 10000, "approvalLimit": 500000, "autonomyLevel": "auto", "extra": 1},
    ]
    for payload in invalid_cases:
        bad = api.client.put(url, headers=headers, json=payload)
        assert bad.status_code == 400, (payload, bad.status_code, bad.text)

    resp = api.client.put(
        url,
        headers=headers,
        json={"autoLimit": 20000, "approvalLimit": 800000, "autonomyLevel": "semi_auto"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["moduleKey"] == "supply_chain"
    assert data["version"] == "v1"
    assert data["autoLimit"] == "20000"
    assert data["approvalLimit"] == "800000"
    assert data["autonomyLevel"] == "semi_auto"
    assert data["isActive"] is True

    overview = api.client.get("/api/v1/platform/console/overview", headers=headers).json()["data"]
    policy = overview["modules"][0]["policy"]
    assert policy["autoLimit"] == "20000"
    assert policy["approvalLimit"] == "800000"
    assert policy["autonomyLevel"] == "semi_auto"

    route = api.client.post(
        "/api/v1/platform/control-plane/route",
        headers=headers,
        json={"module": "supply_chain", "action": "create_purchase_order", "amount": 15000},
    )
    assert route.status_code == 200, route.text
    result = route.json()["data"]
    assert result["riskLevel"] == "low"
    assert result["decision"] == "approval"
    assert result["autonomyLevel"] == "semi_auto"
    assert result["policyAutonomyLevel"] == "semi_auto"
