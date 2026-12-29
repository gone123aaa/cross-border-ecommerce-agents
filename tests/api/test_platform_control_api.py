"""平台控制台 API 测试：仅 planner 可访问、路由判定、策略修改与全局账本。"""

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
    assert [a["key"] for a in data["modules"][0]["actions"]] == [
        "create_purchase_order",
        "submit_purchase_order",
        "place_purchase_order",
        "payment",
    ]
    assert data["modules"][0]["actions"][0] == {
        "key": "create_purchase_order",
        "label": "创建采购单",
        "description": "生成采购草稿或采购单",
        "kind": "write",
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
            {"module": "supply_chain", "action": "create_purchase_order", "amount": 0},
        ),
        ("get", "/api/v1/platform/control-plane/ledger", None),
        ("get", "/api/v1/platform/control-plane/policy-versions", None),
        ("delete", "/api/v1/platform/control-plane/policy-versions/v1", None),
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
        {"module": "unknown", "action": "create_purchase_order", "amount": 0},
        {"module": "supply_chain", "action": "unknown", "amount": 0},
        {"module": "supply_chain", "action": "read", "amount": 0},
        {"module": "advertising", "action": "create_purchase_order", "amount": 0},
        {"module": "profit_recon", "action": "confirm_analysis", "amount": 0},
        {"module": "product_research", "action": "run_research", "amount": 0},
        {"module": "supply_chain", "action": "create_purchase_order", "amount": -1},
        {
            "module": "supply_chain",
            "action": "create_purchase_order",
            "amount": 0,
            "autonomyLevel": "bad",
        },
        {"module": "supply_chain", "action": "create_purchase_order", "amount": 0, "extra": 1},
        {
            "module": "supply_chain",
            "action": "create_purchase_order",
            "amount": 0,
            "agent": "x" * 65,
        },
        {
            "module": "supply_chain",
            "action": "create_purchase_order",
            "amount": 0,
            "target": "x" * 129,
        },
    ]
    for payload in invalid_cases:
        bad = api.client.post(
            "/api/v1/platform/control-plane/route", headers=headers, json=payload
        )
        assert bad.status_code == 400, (payload, bad.status_code, bad.text)


def test_ledger_query_validation(api: ApiHarness):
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


def test_policy_update_creates_versions_lists_deletes_and_rollback_syncs(api: ApiHarness):
    headers = _planner(api)
    policy_url = "/api/v1/platform/control-plane/policy"
    versions_url = "/api/v1/platform/control-plane/policy-versions"

    assert api.client.get(versions_url).status_code == 401
    assert api.client.delete(f"{versions_url}/v1").status_code == 401

    created = api.client.put(
        policy_url,
        headers=headers,
        json={"autoLimit": "5000", "approvalLimit": "100000", "autonomyLevel": "assisted"},
    )
    assert created.status_code == 200, created.text
    data = created.json()["data"]
    assert data["moduleKey"] == "supply_chain"
    assert data["version"] == "v2"
    assert data["autonomyLevel"] == "assisted"
    assert data["isActive"] is True
    assert data["createdBy"] == "planner"
    assert data["createdAt"]

    # 同参数保存不新建版本。
    same = api.client.put(
        policy_url,
        headers=headers,
        json={"autoLimit": "5000", "approvalLimit": "100000", "autonomyLevel": "assisted"},
    )
    assert same.status_code == 200, same.text
    assert same.json()["data"]["version"] == "v2"

    listed = api.client.get(versions_url, headers=headers)
    assert listed.status_code == 200, listed.text
    listed_data = listed.json()["data"]
    assert listed_data["activeVersion"] == "v2"
    assert [item["version"] for item in listed_data["items"]] == ["v2", "v1"]
    assert listed_data["items"][0] == {
        "moduleKey": "supply_chain",
        "version": "v2",
        "autoLimit": "5000",
        "approvalLimit": "100000",
        "autonomyLevel": "assisted",
        "isActive": True,
        "createdAt": data["createdAt"],
        "createdBy": "planner",
    }
    assert listed_data["items"][1]["isActive"] is False
    assert listed_data["items"][1]["createdBy"] == "system"

    route_resp = api.client.post(
        "/api/v1/platform/control-plane/route",
        headers=headers,
        json={"module": "supply_chain", "action": "create_purchase_order", "amount": 4000},
    )
    assert route_resp.status_code == 200, route_resp.text
    assert route_resp.json()["data"]["decision"] == "deny"
    assert route_resp.json()["data"]["policyVersion"] == "v2"

    # 当前生效版本不可删除。
    delete_active = api.client.delete(f"{versions_url}/v2", headers=headers)
    assert delete_active.status_code == 409, delete_active.text
    assert delete_active.json()["code"] == 40900
    assert "生效" in delete_active.json()["message"]

    # 再保存生成 v3；v2 已被上面的路由判定账本引用，仍禁止删除。
    third = api.client.put(
        policy_url,
        headers=headers,
        json={"autoLimit": "6000", "approvalLimit": "100000", "autonomyLevel": "assisted"},
    )
    assert third.status_code == 200, third.text
    assert third.json()["data"]["version"] == "v3"
    referenced = api.client.delete(f"{versions_url}/v2", headers=headers)
    assert referenced.status_code == 409, referenced.text
    assert referenced.json()["code"] == 40900
    assert "引用" in referenced.json()["message"]
    # 当前生效版本不可删除。
    delete_active_v3 = api.client.delete(f"{versions_url}/v3", headers=headers)
    assert delete_active_v3.status_code == 409, delete_active_v3.text

    # 再保存生成 v4；v3 非生效且未被引用，可删除。
    fourth = api.client.put(
        policy_url,
        headers=headers,
        json={"autoLimit": "7000", "approvalLimit": "100000", "autonomyLevel": "assisted"},
    )
    assert fourth.status_code == 200, fourth.text
    assert fourth.json()["data"]["version"] == "v4"
    deleted = api.client.delete(f"{versions_url}/v3", headers=headers)
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["data"] == {"version": "v3", "deleted": True}
    again = api.client.delete(f"{versions_url}/v3", headers=headers)
    assert again.status_code == 404, again.text
    assert again.json()["code"] == 40400
    after_delete = api.client.get(versions_url, headers=headers).json()["data"]
    assert [item["version"] for item in after_delete["items"]] == ["v4", "v2", "v1"]

    # 看板侧供应链回滚同步平台生效版本。
    rollback = api.client.post(
        "/api/v1/supply-chain/policy-versions/v1/rollback", headers=headers
    )
    assert rollback.status_code == 200, rollback.text
    after_rollback = api.client.get(versions_url, headers=headers).json()["data"]
    assert after_rollback["activeVersion"] == "v1"
    flags = {item["version"]: item["isActive"] for item in after_rollback["items"]}
    assert flags == {"v1": True, "v4": False, "v2": False}
    route_after = api.client.post(
        "/api/v1/platform/control-plane/route",
        headers=headers,
        json={"module": "supply_chain", "action": "create_purchase_order", "amount": 4000},
    ).json()["data"]
    assert route_after["policyVersion"] == "v1"
    assert route_after["decision"] == "auto"
    supply_versions = api.client.get(
        "/api/v1/supply-chain/policy-versions", headers=headers
    ).json()["data"]
    assert supply_versions["activeVersion"] == "v1"


def test_delete_policy_version_referenced_returns_conflict(api: ApiHarness):
    from shared.infrastructure.db.models.supply_chain import ApprovalModel

    headers = _planner(api)
    policy_url = "/api/v1/platform/control-plane/policy"
    for auto_limit, approval_limit in (("5000", "100000"), ("6000", "100000")):
        resp = api.client.put(
            policy_url,
            headers=headers,
            json={
                "autoLimit": auto_limit,
                "approvalLimit": approval_limit,
                "autonomyLevel": "assisted",
            },
        )
        assert resp.status_code == 200, resp.text
    with api.session_factory() as session:
        session.add(
            ApprovalModel(
                id="apr-policy-ref",
                po_id=None,
                route="approval",
                policy_version="v2",
                status="pending",
            )
        )
        session.commit()
    blocked = api.client.delete(
        "/api/v1/platform/control-plane/policy-versions/v2", headers=headers
    )
    assert blocked.status_code == 409, blocked.text
    assert blocked.json()["code"] == 40900
    assert "引用" in blocked.json()["message"]
