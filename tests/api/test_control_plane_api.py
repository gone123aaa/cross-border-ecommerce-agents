"""控制面板（控制面路由判定）接口测试：策略矩阵、风险阈值、账本记录、校验与 RBAC。"""

from __future__ import annotations

import pytest

from tests.api.api_support import ApiHarness

BASE = "/api/v1/supply-chain/control-plane/route"


@pytest.fixture
def leader(api: ApiHarness) -> dict[str, str]:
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


def _route(api: ApiHarness, headers: dict[str, str], **body):
    """调用控制面路由判定接口。"""
    return api.client.post(BASE, headers=headers, json=body)


class TestControlPlaneRoute:
    """POST /api/v1/supply-chain/control-plane/route。"""

    def test_auto_policy_low_risk_create_po_is_auto_and_written_to_ledger(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        resp = _route(api, leader, action="create_purchase_order", amount=4800)

        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["code"] == 0
        data = body["data"]
        assert data["module"] == "supply_chain"
        assert data["action"] == "create_purchase_order"
        assert data["amount"] == 4800
        assert data["agent"] == "procurement_agent"
        assert data["target"] == ""
        assert data["riskLevel"] == "low"
        assert data["decision"] == "auto"
        assert data["approvalRequired"] is False
        assert data["requiredApprovers"] == []
        assert data["policyVersion"] == "v1"
        assert data["autonomyLevel"] == "auto"
        assert data["policyAutonomyLevel"] == "auto"
        assert data["autonomyOverridden"] is False
        assert data["thresholds"] == {"autoLimit": 10000, "approvalLimit": 500000}
        assert isinstance(data["ledgerRecordId"], int)
        assert data["ledgerObjectId"].startswith("route-")
        assert data["explanation"]

        ledger_resp = api.client.get(
            "/api/v1/supply-chain/ledger",
            headers=leader,
            params={"object": f"control_plane:{data['ledgerObjectId']}"},
        )
        assert ledger_resp.status_code == 200, ledger_resp.text
        items = ledger_resp.json()["data"]["items"]
        assert len(items) == 1
        entry = items[0]
        assert entry["recordId"] == data["ledgerRecordId"]
        assert entry["actionType"] == "create_purchase_order"
        assert entry["objectType"] == "control_plane"
        assert entry["result"] == "auto"
        assert entry["riskLevel"] == "low"
        assert entry["policyVersion"] == "v1"
        assert entry["detail"]["module"] == "supply_chain"
        assert entry["detail"]["amount"] == "4800"
        assert entry["detail"]["agent"] == "procurement_agent"
        assert entry["detail"]["autonomyLevel"] == "auto"
        assert entry["detail"]["autonomyOverridden"] is False

    @pytest.mark.parametrize(
        ("amount", "risk", "decision", "approvers"),
        [
            (5000, "low", "auto", []),
            (10000, "medium", "approval", ["采购经理"]),
            (200000, "medium", "approval", ["采购经理"]),
            (500000, "medium", "approval", ["采购经理"]),
            (1000000, "high", "multi_approval", ["采购经理", "财务", "负责人"]),
        ],
    )
    def test_risk_thresholds_and_approval_routes(
        self,
        api: ApiHarness,
        leader: dict[str, str],
        amount: int,
        risk: str,
        decision: str,
        approvers: list[str],
    ) -> None:
        resp = _route(api, leader, action="create_purchase_order", amount=amount)

        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["riskLevel"] == risk
        assert data["decision"] == decision
        assert data["approvalRequired"] is (decision != "auto")
        assert data["requiredApprovers"] == approvers

    def test_payment_is_always_denied_even_for_low_amount(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        resp = _route(api, leader, action="payment", amount=4800)

        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["riskLevel"] == "low"
        assert data["decision"] == "deny"
        assert data["approvalRequired"] is False
        assert data["requiredApprovers"] == []

    def test_read_action_is_always_auto(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        resp = _route(api, leader, action="read", amount=1000000)

        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["riskLevel"] == "high"
        assert data["decision"] == "auto"

    @pytest.mark.parametrize(
        ("autonomy", "expected"),
        [
            ("assisted", "deny"),
            ("semi_auto", "approval"),
            ("auto", "auto"),
        ],
    )
    def test_autonomy_override_changes_decision_without_changing_policy(
        self,
        api: ApiHarness,
        leader: dict[str, str],
        autonomy: str,
        expected: str,
    ) -> None:
        resp = _route(
            api,
            leader,
            action="create_purchase_order",
            amount=4800,
            autonomyLevel=autonomy,
        )

        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["decision"] == expected
        assert data["autonomyLevel"] == autonomy
        assert data["policyAutonomyLevel"] == "auto"
        assert data["autonomyOverridden"] is (autonomy != "auto")

        versions = api.client.get(
            "/api/v1/supply-chain/policy-versions", headers=leader
        ).json()["data"]["items"]
        active = next(item for item in versions if item["active"])
        assert active["autonomyLevel"] == "auto"

    def test_semi_auto_low_risk_requires_approver(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        resp = _route(
            api,
            leader,
            action="create_purchase_order",
            amount=2640,
            autonomyLevel="semi_auto",
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["riskLevel"] == "low"
        assert data["decision"] == "approval"
        assert data["approvalRequired"] is True
        assert data["requiredApprovers"] == ["采购经理"]

    def test_agent_and_target_are_trimmed_and_recorded(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        resp = _route(
            api,
            leader,
            action="submit_purchase_order",
            amount="12000.50",
            agent="  procurement_agent  ",
            target="  白T恤  ",
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["amount"] == 12000.5
        assert data["agent"] == "procurement_agent"
        assert data["target"] == "白T恤"
        assert data["decision"] == "approval"

    def test_buyer_can_route_but_viewer_cannot(
        self,
        api: ApiHarness,
        buyer: dict[str, str],
        viewer: dict[str, str],
    ) -> None:
        buyer_resp = _route(api, buyer, action="read", amount=0)
        assert buyer_resp.status_code == 200, buyer_resp.text

        viewer_resp = _route(api, viewer, action="read", amount=0)
        assert viewer_resp.status_code == 403
        assert viewer_resp.json()["code"] == 40300

    def test_requires_bearer(self, api: ApiHarness) -> None:
        resp = api.client.post(BASE, json={"action": "read", "amount": 0})
        assert resp.status_code == 401

    @pytest.mark.parametrize(
        "body",
        [
            {"action": "create_purchase_order", "amount": -1},
            {"action": "unknown", "amount": 4800},
            {"action": "read", "amount": "NaN"},
            {"action": "read", "amount": "Infinity"},
            {"action": "read"},
            {"action": "read", "amount": 0, "extra": 1},
            {"action": "read", "amount": 0, "module": "   "},
            {"action": "read", "amount": 0, "module": "profit"},
        ],
    )
    def test_invalid_requests_return_400(
        self, api: ApiHarness, leader: dict[str, str], body: dict
    ) -> None:
        resp = api.client.post(BASE, headers=leader, json=body)
        assert resp.status_code == 400, resp.text
