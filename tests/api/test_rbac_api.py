"""阶段 4.5 Step4：供应链写路由、RBAC 越权矩阵（ACC-017）与端到端 HTTP 流程测试。"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from contexts.supply_chain.domain.models import (
    AutonomyLevel,
    Draft,
    DraftStatus,
    PolicyThresholds,
    PolicyVersion,
    Role,
)
from contexts.supply_chain.infrastructure.fake_erp_write import FakeErpWriteAdapter
from contexts.supply_chain.infrastructure.repositories import (
    SqlDraftRepository,
    SqlPolicyVersionRepository,
)
from tests.api.api_support import ApiHarness
from tests.integration.orchestration_support import AS_OF, SKU

BASE = "/api/v1/supply-chain"
AS_OF_TEXT = AS_OF.isoformat()


def _create_draft(
    api: ApiHarness,
    *,
    draft_id: str = "drf-rbac-standalone",
    idempotency_key: str = "idem-draft-rbac",
    status: DraftStatus = DraftStatus.DRAFT,
) -> str:
    """直接写入一条独立草稿（不关联运行），用于草稿生成采购单用例。"""
    with api.session_factory() as session:
        SqlDraftRepository(session).save(
            Draft(
                draft_id=draft_id,
                sku=SKU,
                supplier_id="SUP-B",
                quantity=72,
                unit_cost=Decimal("39"),
                cargo_value=Decimal("2808"),
                currency="CNY",
                status=status,
                idempotency_key=idempotency_key,
                created_by=Role.PLANNER.value,
            )
        )
    return draft_id


def _post_run(
    api: ApiHarness,
    headers: dict[str, str],
    key: str,
    *,
    sku: str = SKU,
    as_of: str = AS_OF_TEXT,
    autonomy: str | None = None,
) -> dict:
    """调用 POST /runs 并返回 data 部分（断言 200）。"""
    body: dict[str, object] = {"sku": sku, "asOf": as_of, "idempotencyKey": key}
    if autonomy is not None:
        body["autonomyLevel"] = autonomy
    resp = api.client.post(f"{BASE}/runs", json=body, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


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


def _seed_pending(api: ApiHarness, headers: dict[str, str], key: str) -> dict:
    """以半自动自治档运行一次，得到待审批的运行/草稿/采购单/审批单。"""
    run = _post_run(api, headers, key, autonomy="semi_auto")
    assert run["status"] == "pending_approval"
    assert run["checkpoint"] is not None
    payload = run["checkpoint"]["payload"]
    run["approvalId"] = payload["approval_id"]
    run["poId"] = payload["po_id"]
    drafts = api.client.get(f"{BASE}/drafts", headers=headers).json()["data"]["items"]
    run["draftId"] = next(item["draftId"] for item in drafts if item["runId"] == run["runId"])
    return run


@pytest.fixture
def pending(api: ApiHarness, planner: dict[str, str]) -> dict:
    """planner 创建的一条待审批运行记录。"""
    return _seed_pending(api, planner, "rbac-pending")


class TestWriteAuth:
    """写接口必须登录；缺少令牌返回 401/40100。"""

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("post", f"{BASE}/runs"),
            ("post", f"{BASE}/drafts/drf-x/purchase-orders"),
            ("post", f"{BASE}/approvals/apr-x/approve"),
            ("post", f"{BASE}/approvals/apr-x/reject"),
            ("post", f"{BASE}/runs/run-x/resume"),
            ("post", f"{BASE}/policy-versions/v1/rollback"),
        ],
    )
    def test_write_requires_bearer(self, api: ApiHarness, method: str, path: str) -> None:
        resp = api.client.request(method, path)
        assert resp.status_code == 401, resp.text
        assert resp.json()["code"] == 40100

    def test_unauthenticated_write_has_no_side_effects(
        self, api: ApiHarness, planner: dict[str, str]
    ) -> None:
        resp = api.client.post(
            f"{BASE}/runs",
            json={"sku": SKU, "asOf": AS_OF_TEXT, "idempotencyKey": "no-auth"},
        )
        assert resp.status_code == 401
        assert api.client.get(f"{BASE}/runs", headers=planner).json()["data"]["total"] == 0


class TestRbacMatrix:
    """ACC-017 / FR-036 越权矩阵：越权返回 403/40300 且无副作用。"""

    def test_viewer_denied_all_writes(
        self, api: ApiHarness, viewer: dict[str, str], pending: dict
    ) -> None:
        calls = [
            ("/runs", {"sku": SKU, "asOf": AS_OF_TEXT, "idempotencyKey": "viewer-run"}),
            (f"/drafts/{pending['draftId']}/purchase-orders", None),
            (f"/approvals/{pending['approvalId']}/approve", None),
            (f"/approvals/{pending['approvalId']}/reject", None),
            (f"/runs/{pending['runId']}/resume", {"asOf": "2026-04-01"}),
            ("/policy-versions/v1/rollback", None),
        ]
        for path, body in calls:
            resp = api.client.post(f"{BASE}{path}", json=body, headers=viewer)
            assert resp.status_code == 403, f"{path}: {resp.text}"
            assert resp.json()["code"] == 40300

        # 无副作用：运行仍待审批、审批仍 pending、无 ERP 写入。
        assert api.erp.list_purchase_orders(SKU) == []
        with api.service() as service:
            assert service.get_run(pending["runId"]).status.value == "pending_approval"
            assert service.get_approval(pending["approvalId"]).status.value == "pending"
            assert service.get_run("run-x") is None
        assert (
            api.client.get(f"{BASE}/runs", headers=viewer).json()["data"]["total"] == 1
        )

    def test_buyer_denied_planner_only_writes(
        self, api: ApiHarness, buyer: dict[str, str], pending: dict
    ) -> None:
        calls = [
            (f"/approvals/{pending['approvalId']}/approve", None),
            (f"/approvals/{pending['approvalId']}/reject", None),
            (f"/runs/{pending['runId']}/resume", {"asOf": "2026-04-01"}),
            ("/policy-versions/v1/rollback", None),
        ]
        for path, body in calls:
            resp = api.client.post(f"{BASE}{path}", json=body, headers=buyer)
            assert resp.status_code == 403, f"{path}: {resp.text}"
            assert resp.json()["code"] == 40300

        with api.service() as service:
            assert service.get_approval(pending["approvalId"]).status.value == "pending"
            assert service.get_run(pending["runId"]).status.value == "pending_approval"
            assert service.list_policy_versions().active.version == "v1"
        assert api.erp.list_purchase_orders(SKU) == []

    def test_buyer_can_run_and_create_purchase_order(
        self, api: ApiHarness, buyer: dict[str, str]
    ) -> None:
        run = _post_run(api, buyer, "buyer-auto")
        assert run["status"] == "completed"
        assert run["createdBy"] == "buyer"

        draft_id = _create_draft(api)
        resp = api.client.post(
            f"{BASE}/drafts/{draft_id}/purchase-orders", headers=buyer
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["code"] == 0
        po = body["data"]
        assert po["draftId"] == draft_id
        assert po["sku"] == SKU
        assert po["quantity"] == 72
        assert po["approvalRoute"] == "auto"
        assert po["status"] == "pending_approval"
        assert po["reversible"] is False
        assert po["poNo"] is None

        # 同一草稿重复调用幂等：返回同一采购单，不重复建单。
        repeat = api.client.post(
            f"{BASE}/drafts/{draft_id}/purchase-orders", headers=buyer
        )
        assert repeat.status_code == 200, repeat.text
        assert repeat.json()["data"]["poId"] == po["poId"]
        orders = api.client.get(
            f"{BASE}/purchase-orders", params={"sku": SKU}, headers=buyer
        ).json()["data"]
        assert orders["total"] == 2  # 自动运行 1 单 + 独立草稿 1 单

    def test_planner_allowed_all_writes(
        self, api: ApiHarness, planner: dict[str, str], pending: dict
    ) -> None:
        approve = api.client.post(
            f"{BASE}/approvals/{pending['approvalId']}/approve", headers=planner
        )
        assert approve.status_code == 200, approve.text
        assert approve.json()["data"]["status"] == "approved"

        resume = api.client.post(
            f"{BASE}/runs/{pending['runId']}/resume",
            json={"asOf": "2026-04-01"},
            headers=planner,
        )
        assert resume.status_code == 200, resume.text
        assert resume.json()["data"]["status"] == "completed"

        rollback = api.client.post(
            f"{BASE}/policy-versions/v1/rollback", headers=planner
        )
        assert rollback.status_code == 200, rollback.text
        assert rollback.json()["data"]["version"] == "v1"

    def test_token_role_claim_cannot_escalate(
        self, api: ApiHarness, pending: dict
    ) -> None:
        # 账号表角色为准：viewer 令牌即使声明 planner 也不能运行或审批。
        forged_viewer = api.auth_headers("viewer", role="planner")
        resp = api.client.post(
            f"{BASE}/runs",
            json={"sku": SKU, "asOf": AS_OF_TEXT, "idempotencyKey": "forged"},
            headers=forged_viewer,
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["code"] == 40300

        # buyer 令牌声明 planner 也不能审批/续跑/回滚。
        forged_buyer = api.auth_headers("buyer", role="planner")
        for path in (
            f"/approvals/{pending['approvalId']}/approve",
            f"/runs/{pending['runId']}/resume",
            "/policy-versions/v1/rollback",
        ):
            denied = api.client.post(f"{BASE}{path}", headers=forged_buyer)
            assert denied.status_code == 403, f"{path}: {denied.text}"
            assert denied.json()["code"] == 40300


class TestRunWriteFlow:
    """POST /runs 端到端：自动路由、幂等、冲突、停止条件与失败兜底。"""

    def test_auto_run_end_to_end(
        self, api: ApiHarness, planner: dict[str, str]
    ) -> None:
        body = api.client.post(
            f"{BASE}/runs",
            json={"sku": SKU, "asOf": AS_OF_TEXT, "idempotencyKey": "auto-e2e"},
            headers=planner,
        )
        assert body.status_code == 200, body.text
        payload = body.json()
        assert payload["code"] == 0
        assert payload["message"] == "success"
        assert payload["traceId"]
        run = payload["data"]
        assert run["runId"].startswith("run-")
        assert run["status"] == "completed"
        assert run["stopReason"] is None
        assert run["approvalRoute"] == "auto"
        assert run["createdBy"] == "planner"
        assert run["asOf"] == AS_OF_TEXT
        assert run["decision"]["suggestedQty"] == 72
        assert run["decision"]["cargoValue"] == 2808
        assert run["decision"]["riskLevel"] == "low"
        assert run["supplier"]["recommended"] == "SUP-B"
        assert run["checkpoint"] is not None
        assert run["explanation"]

        detail = api.client.get(
            f"{BASE}/runs/{run['runId']}", headers=planner
        ).json()["data"]
        assert detail["runId"] == run["runId"]

        drafts = api.client.get(f"{BASE}/drafts", headers=planner).json()["data"]
        assert drafts["total"] == 1
        draft = drafts["items"][0]
        assert draft["runId"] == run["runId"]
        assert draft["status"] == "po_created"

        orders = api.client.get(f"{BASE}/purchase-orders", headers=planner).json()["data"]
        assert orders["total"] == 1
        po = orders["items"][0]
        assert po["poNo"] == "PO-2026-0001"
        assert po["status"] == "confirmed"
        assert po["reversible"] is False
        assert po["eta"] == "2026-04-18"
        assert po["arrivalStatus"] == "scheduled"

        ledger = api.client.get(f"{BASE}/ledger", headers=planner).json()["data"]
        assert ledger["total"] >= 3
        assert ledger["aggregate"]["total"] == ledger["total"]
        assert len(api.erp.list_purchase_orders(SKU)) == 1

        overview = api.client.get(
            f"{BASE}/dashboard/overview", headers=planner
        ).json()["data"]
        assert overview["draftCount"] == 1
        assert overview["pendingApprovalCount"] == 0

    def test_idempotent_replay_and_payload_conflict(
        self, api: ApiHarness, planner: dict[str, str]
    ) -> None:
        first = _post_run(api, planner, "idem-e2e")
        assert first["status"] == "completed"

        replay = _post_run(api, planner, "idem-e2e")
        assert replay["runId"] == first["runId"]
        assert replay["status"] == "completed"
        orders = api.client.get(f"{BASE}/purchase-orders", headers=planner).json()["data"]
        assert orders["total"] == 1
        assert len(api.erp.list_purchase_orders(SKU)) == 1

        # 同键不同载荷：返回 STOPPED/idempotency_conflict 运行，不改写原记录。
        conflict = _post_run(api, planner, "idem-e2e", as_of="2026-04-01")
        assert conflict["runId"] != first["runId"]
        assert conflict["status"] == "stopped"
        assert conflict["stopReason"] == "idempotency_conflict"
        assert conflict["explanation"]
        assert (
            api.client.get(f"{BASE}/runs/{first['runId']}", headers=planner)
            .json()["data"]["status"]
            == "completed"
        )

    def test_stop_condition_returns_stopped_run(
        self, api: ApiHarness, planner: dict[str, str]
    ) -> None:
        resp = api.client.post(
            f"{BASE}/runs",
            json={"sku": "NO-SALES-SKU", "asOf": AS_OF_TEXT, "idempotencyKey": "stop"},
            headers=planner,
        )
        assert resp.status_code == 200, resp.text
        run = resp.json()["data"]
        assert run["status"] == "stopped"
        assert run["stopReason"] == "missing_sales"
        assert "缺少销量数据" in run["explanation"]
        assert run["decision"] is None
        assert run["supplier"] is None
        assert api.client.get(f"{BASE}/drafts", headers=planner).json()["data"][
            "total"
        ] == 0

    def test_blank_sku_and_validation_errors(
        self, api: ApiHarness, planner: dict[str, str]
    ) -> None:
        cases = [
            {"asOf": AS_OF_TEXT, "idempotencyKey": "missing-sku"},
            {"sku": SKU, "asOf": AS_OF_TEXT},
            {"sku": SKU, "asOf": "not-a-date", "idempotencyKey": "bad-date"},
            {
                "sku": SKU,
                "asOf": AS_OF_TEXT,
                "idempotencyKey": "bad-autonomy",
                "autonomyLevel": "turbo",
            },
            {"sku": SKU, "asOf": AS_OF_TEXT, "idempotencyKey": "", "extra": 1},
        ]
        for body in cases:
            resp = api.client.post(f"{BASE}/runs", json=body, headers=planner)
            assert resp.status_code == 400, f"{body}: {resp.text}"
            payload = resp.json()
            assert payload["code"] == 40000
            assert "errors" in payload["data"]

        blank = api.client.post(
            f"{BASE}/runs",
            json={"sku": "   ", "asOf": AS_OF_TEXT, "idempotencyKey": "blank-sku"},
            headers=planner,
        )
        assert blank.status_code == 400, blank.text
        assert blank.json()["code"] == 40000

    def test_erp_failure_marks_run_failed_without_500(self, tmp_path: Path) -> None:
        class _RaisingErp(FakeErpWriteAdapter):
            def create_purchase_order(self, request):  # type: ignore[override]
                raise RuntimeError("erp unavailable")

        workdir = tmp_path / "raising-erp"
        workdir.mkdir()
        api = ApiHarness(workdir, erp=_RaisingErp())
        try:
            headers = api.login_headers("planner")
            resp = api.client.post(
                f"{BASE}/runs",
                json={"sku": SKU, "asOf": AS_OF_TEXT, "idempotencyKey": "erp-down"},
                headers=headers,
            )
            assert resp.status_code == 200, resp.text
            run = resp.json()["data"]
            assert run["status"] == "failed"
            assert run["checkpoint"]["step"] == "failed"
            # 失败运行落库可查，resume 不重试、不抛 500。
            detail = api.client.get(
                f"{BASE}/runs/{run['runId']}", headers=headers
            ).json()["data"]
            assert detail["status"] == "failed"
            replay = api.client.post(
                f"{BASE}/runs/{run['runId']}/resume",
                json={"asOf": "2026-04-01"},
                headers=headers,
            )
            assert replay.status_code == 200, replay.text
            assert replay.json()["data"]["status"] == "failed"
            assert api.erp.list_purchase_orders(SKU) == []
        finally:
            api.close()


class TestApprovalWriteFlow:
    """审批批准/驳回与续跑端到端 HTTP 流程。"""

    def test_approve_then_resume_completes_run(
        self, api: ApiHarness, planner: dict[str, str]
    ) -> None:
        run = _seed_pending(api, planner, "approval-e2e")
        approval_id = run["approvalId"]
        assert run["approvalRoute"] == "approval"
        assert "待审批" in run["explanation"]

        approvals = api.client.get(
            f"{BASE}/approvals", params={"status": "pending"}, headers=planner
        ).json()["data"]
        assert approvals["total"] == 1
        approval = approvals["items"][0]
        assert approval["approvalId"] == approval_id
        assert approval["route"] == "approval"
        assert approval["requiredApprovers"] == ["采购经理"]
        assert approval["status"] == "pending"
        assert approval["runId"] == run["runId"]

        po_before = api.client.get(
            f"{BASE}/purchase-orders/{run['poId']}", headers=planner
        ).json()["data"]
        assert po_before["status"] == "pending_approval"
        assert po_before["poNo"] is None

        # 审批未完成时 resume：保持 PENDING_APPROVAL，不写 ERP。
        still_pending = api.client.post(
            f"{BASE}/runs/{run['runId']}/resume",
            json={"asOf": "2026-04-01"},
            headers=planner,
        )
        assert still_pending.status_code == 200, still_pending.text
        assert still_pending.json()["data"]["status"] == "pending_approval"
        assert api.erp.list_purchase_orders(SKU) == []

        approved = api.client.post(
            f"{BASE}/approvals/{approval_id}/approve", headers=planner
        )
        assert approved.status_code == 200, approved.text
        approved_data = approved.json()["data"]
        assert approved_data["status"] == "approved"
        assert approved_data["decidedBy"] == "planner"
        assert approved_data["decidedAt"]
        assert approved_data["runId"] == run["runId"]

        po_confirmed = api.client.get(
            f"{BASE}/purchase-orders/{run['poId']}", headers=planner
        ).json()["data"]
        assert po_confirmed["status"] == "confirmed"

        resumed = api.client.post(
            f"{BASE}/runs/{run['runId']}/resume",
            json={"asOf": "2026-04-01"},
            headers=planner,
        )
        assert resumed.status_code == 200, resumed.text
        resumed_data = resumed.json()["data"]
        assert resumed_data["status"] == "completed"
        assert "PO-2026-0001" in resumed_data["explanation"]
        assert resumed_data["checkpoint"] is not None

        po_after = api.client.get(
            f"{BASE}/purchase-orders/{run['poId']}", headers=planner
        ).json()["data"]
        assert po_after["status"] == "confirmed"
        assert po_after["poNo"] == "PO-2026-0001"
        assert po_after["eta"] == "2026-04-18"
        assert po_after["arrivalStatus"] == "scheduled"
        executed = api.client.get(
            f"{BASE}/approvals", params={"status": "executed"}, headers=planner
        ).json()["data"]
        assert executed["total"] == 1
        assert executed["items"][0]["approvalId"] == approval_id

        # 重复 resume（空请求体，默认当天）：已完成直接返回，不重复写 ERP。
        ledger_count = api.client.get(f"{BASE}/ledger", headers=planner).json()[
            "data"
        ]["total"]
        repeated = api.client.post(f"{BASE}/runs/{run['runId']}/resume", headers=planner)
        assert repeated.status_code == 200, repeated.text
        assert repeated.json()["data"]["status"] == "completed"
        assert len(api.erp.list_purchase_orders(SKU)) == 1
        assert (
            api.client.get(f"{BASE}/ledger", headers=planner).json()["data"]["total"]
            == ledger_count
        )

        # 已执行审批单再次批准：非法状态迁移 409/40900。
        again = api.client.post(
            f"{BASE}/approvals/{approval_id}/approve", headers=planner
        )
        assert again.status_code == 409, again.text
        assert again.json()["code"] == 40900

    def test_reject_stops_run_and_blocks_resume(
        self, api: ApiHarness, planner: dict[str, str]
    ) -> None:
        run = _seed_pending(api, planner, "reject-e2e")
        approval_id = run["approvalId"]

        rejected = api.client.post(
            f"{BASE}/approvals/{approval_id}/reject", headers=planner
        )
        assert rejected.status_code == 200, rejected.text
        data = rejected.json()["data"]
        assert data["status"] == "rejected"
        assert data["decidedBy"] == "planner"

        po = api.client.get(
            f"{BASE}/purchase-orders/{run['poId']}", headers=planner
        ).json()["data"]
        assert po["status"] == "rejected"
        run_after = api.client.get(
            f"{BASE}/runs/{run['runId']}", headers=planner
        ).json()["data"]
        assert run_after["status"] == "stopped"
        assert "审批已驳回" in run_after["explanation"]
        assert run_after["checkpoint"]["step"] == "rejected"

        resumed = api.client.post(
            f"{BASE}/runs/{run['runId']}/resume",
            json={"asOf": "2026-04-01"},
            headers=planner,
        )
        assert resumed.status_code == 200, resumed.text
        assert resumed.json()["data"]["status"] == "stopped"
        assert api.erp.list_purchase_orders(SKU) == []

        # 已驳回审批单再次批准/驳回：非法状态迁移 409/40900。
        for action in ("approve", "reject"):
            conflict = api.client.post(
                f"{BASE}/approvals/{approval_id}/{action}", headers=planner
            )
            assert conflict.status_code == 409, f"{action}: {conflict.text}"
            assert conflict.json()["code"] == 40900


class TestNotFoundAndBusinessErrors:
    """不存在资源 404/40400；业务前置条件不满足 400/40000。"""

    def test_missing_resources_return_404(
        self, api: ApiHarness, planner: dict[str, str]
    ) -> None:
        calls = [
            ("/drafts/drf-missing/purchase-orders", None),
            ("/approvals/apr-missing/approve", None),
            ("/approvals/apr-missing/reject", None),
            ("/runs/run-missing/resume", {"asOf": "2026-04-01"}),
            ("/policy-versions/v999/rollback", None),
        ]
        for path, body in calls:
            resp = api.client.post(f"{BASE}{path}", json=body, headers=planner)
            assert resp.status_code == 404, f"{path}: {resp.text}"
            assert resp.json()["code"] == 40400

    def test_discarded_draft_returns_400(
        self, api: ApiHarness, planner: dict[str, str]
    ) -> None:
        draft_id = _create_draft(
            api,
            draft_id="drf-discarded",
            idempotency_key="idem-discarded",
            status=DraftStatus.DISCARDED,
        )
        resp = api.client.post(
            f"{BASE}/drafts/{draft_id}/purchase-orders", headers=planner
        )
        assert resp.status_code == 400, resp.text
        assert resp.json()["code"] == 40000

    def test_resume_invalid_body_returns_400(
        self, api: ApiHarness, planner: dict[str, str], pending: dict
    ) -> None:
        resp = api.client.post(
            f"{BASE}/runs/{pending['runId']}/resume",
            json={"asOf": "not-a-date"},
            headers=planner,
        )
        assert resp.status_code == 400, resp.text
        assert resp.json()["code"] == 40000
        extra = api.client.post(
            f"{BASE}/runs/{pending['runId']}/resume",
            json={"asOf": "2026-04-01", "unknown": True},
            headers=planner,
        )
        assert extra.status_code == 400, extra.text


class TestPolicyRollback:
    """POST /policy-versions/{version}/rollback：切回已登记版本并恢复其自身配置。"""

    def test_rollback_switches_active_version(
        self, api: ApiHarness, planner: dict[str, str], viewer: dict[str, str]
    ) -> None:
        with api.session_factory() as session:
            repo = SqlPolicyVersionRepository(session)
            repo.register(
                PolicyVersion(
                    version="v2",
                    thresholds=PolicyThresholds(
                        auto_limit=Decimal("20000"), approval_limit=Decimal("600000")
                    ),
                    autonomy_level=AutonomyLevel.SEMI_AUTO,
                )
            )
            repo.activate("v2", role=Role.PLANNER)

        listed = api.client.get(f"{BASE}/policy-versions", headers=planner).json()[
            "data"
        ]
        assert listed["activeVersion"] == "v2"

        denied = api.client.post(
            f"{BASE}/policy-versions/v1/rollback", headers=viewer
        )
        assert denied.status_code == 403, denied.text
        assert denied.json()["code"] == 40300

        resp = api.client.post(f"{BASE}/policy-versions/v1/rollback", headers=planner)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["version"] == "v1"
        assert data["active"] is True
        assert data["thresholds"] == {"autoLimit": 10000, "approvalLimit": 500000}
        assert data["autonomyLevel"] == "auto"

        after = api.client.get(f"{BASE}/policy-versions", headers=planner).json()[
            "data"
        ]
        assert after["activeVersion"] == "v1"
        by_version = {item["version"]: item for item in after["items"]}
        assert by_version["v1"]["active"] is True
        assert by_version["v2"]["active"] is False
        assert by_version["v2"]["autonomyLevel"] == "semi_auto"


def test_finance_role_cannot_access_supply_chain_or_product_research(
    api: ApiHarness,
) -> None:
    """finance 为利润与对账专属角色：可登录读取 /me，但访问供应链/选品调研接口返回 403。"""
    headers = api.login_headers("finance")

    me = api.client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200, me.text
    assert me.json()["data"]["role"] == "finance"
    assert me.json()["data"]["displayName"] == "财务"

    for path in (
        f"{BASE}/runs",
        f"{BASE}/policy-versions",
        "/api/v1/product-research/runs",
    ):
        resp = api.client.get(path, headers=headers)
        assert resp.status_code == 403, f"{path}: {resp.text}"
        assert resp.json()["code"] == 40300
