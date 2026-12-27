"""阶段 4.5 Step3：供应链只读路由测试（预览、看板、列表/详情、分页、过滤、聚合、404）。"""

from __future__ import annotations

from decimal import Decimal

import pytest

from contexts.supply_chain.domain.models import (
    AutonomyLevel,
    PolicyThresholds,
    PolicyVersion,
    Role,
    Run,
)
from contexts.supply_chain.infrastructure.repositories import SqlPolicyVersionRepository
from tests.api.api_support import ApiHarness
from tests.integration.orchestration_support import AS_OF, SKU

BASE = "/api/v1/supply-chain"


def _run(
    api: ApiHarness,
    key: str,
    *,
    sku: str = SKU,
    as_of=AS_OF,
    role: Role = Role.PLANNER,
    autonomy: AutonomyLevel | None = None,
) -> Run:
    """通过应用服务直接构造一条运行记录（只读路由测试的数据准备）。"""
    with api.service() as service:
        return service.run_replenishment(
            sku=sku,
            as_of=as_of,
            idempotency_key=key,
            role=role,
            autonomy_level=autonomy,
        )


@pytest.fixture
def leader(api: ApiHarness) -> dict[str, str]:
    """planner 登录态请求头。"""
    return api.login_headers("planner")


@pytest.fixture
def viewer(api: ApiHarness) -> dict[str, str]:
    """viewer 登录态请求头。"""
    return api.login_headers("viewer")


class TestDecisionPreview:
    """GET /decisions/demo 只读试算预览。"""

    def test_defaults_use_configured_demo_sku_and_date(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        resp = api.client.get(f"{BASE}/decisions/demo", headers=leader)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["code"] == 0
        data = body["data"]
        assert data["sku"] == SKU
        assert data["asOf"] == "2026-03-31"
        assert data["dailyAvg"] == 4
        assert data["leadTimeDays"] == 20
        assert data["safetyDays"] == 14
        assert data["targetArrivalDate"] == "2026-04-20"
        assert data["targetQty"] == 136
        assert data["onHand"] == 15
        assert data["fba"] == 70
        assert data["effectiveInTransit"] == 0
        assert data["netGap"] == 51
        assert data["moq"] == 24
        assert data["cartonQty"] == 24
        assert data["suggestedQty"] == 72
        assert data["unitCost"] == 39
        assert data["cargoValue"] == 2808
        assert data["currency"] == "CNY"
        assert data["approvalRoute"] == "auto"
        assert data["riskLevel"] == "low"
        assert data["policyVersion"] == "v1"
        assert data["policyDecision"] == "auto"
        assert data["autonomyLevel"] == "auto"
        assert data["stopCondition"] is None
        assert data["recommendedSupplier"] == "SUP-B"
        assert data["supplierReason"]
        assert SKU in data["explanation"] and "72" in data["explanation"]

    def test_explicit_query_params_and_no_side_effects(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        resp = api.client.get(
            f"{BASE}/decisions/demo",
            params={"sku": SKU, "as_of": "2026-03-31"},
            headers=leader,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["data"]["suggestedQty"] == 72

        # 预览不落库：无运行、草稿、账本、幂等记录。
        assert api.client.get(f"{BASE}/runs", headers=leader).json()["data"]["total"] == 0
        assert api.client.get(f"{BASE}/drafts", headers=leader).json()["data"]["total"] == 0
        assert api.client.get(f"{BASE}/ledger", headers=leader).json()["data"]["total"] == 0
        with api.session_factory() as session:
            from contexts.supply_chain.infrastructure.repositories import (
                SqlIdempotencyKeyRepository,
            )

            assert SqlIdempotencyKeyRepository(session).get("preview-key") is None

    def test_stop_condition_returned_in_200_without_writes(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        resp = api.client.get(
            f"{BASE}/decisions/demo",
            params={"sku": "NO-SALES-SKU", "as_of": "2026-03-31"},
            headers=leader,
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["stopCondition"] == "missing_sales"
        assert data["suggestedQty"] is None
        assert data["approvalRoute"] is None
        assert data["recommendedSupplier"] is None
        assert "缺少销量数据" in data["explanation"]
        assert api.client.get(f"{BASE}/runs", headers=leader).json()["data"]["total"] == 0

    def test_no_compliant_supplier_stop_keeps_decision_numbers(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        api.master.suppliers[SKU] = []
        resp = api.client.get(f"{BASE}/decisions/demo", headers=leader)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["stopCondition"] == "no_compliant_supplier"
        assert data["suggestedQty"] == 72
        assert data["approvalRoute"] is None
        assert data["recommendedSupplier"] is None
        assert "没有合规供应商" in data["explanation"]

    def test_idempotency_key_echo_and_conflict_preview(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        # 先为同一幂等键落一条草稿（数量 72）。
        run = _run(api, "preview-existing")
        assert run.status.value == "completed"
        ok_resp = api.client.get(
            f"{BASE}/decisions/demo",
            params={"idempotency_key": "preview-existing"},
            headers=leader,
        )
        assert ok_resp.status_code == 200, ok_resp.text
        assert ok_resp.json()["data"]["idempotencyKey"] == "preview-existing"
        assert ok_resp.json()["data"]["stopCondition"] is None

        # 改变数量使同幂等键冲突（无销量例外：改日均销量改变建议量）。
        api.master.sales[(SKU, AS_OF)] = Decimal("5")
        conflict = api.client.get(
            f"{BASE}/decisions/demo",
            params={"idempotency_key": "preview-existing"},
            headers=leader,
        )
        assert conflict.status_code == 200, conflict.text
        assert conflict.json()["data"]["stopCondition"] == "idempotency_conflict"

    def test_invalid_as_of_returns_400(self, api: ApiHarness, leader: dict[str, str]) -> None:
        resp = api.client.get(
            f"{BASE}/decisions/demo", params={"as_of": "not-a-date"}, headers=leader
        )
        assert resp.status_code == 400
        assert resp.json()["code"] == 40000


class TestReplenishmentCandidates:
    """GET /replenishment-candidates：读取最近一次成功扫描批次的建议（纯 DB，不调用 ERP）。"""

    def test_no_completed_scan_returns_empty(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        api.master.errors["load_scan_context"] = RuntimeError("should not be called")
        resp = api.client.get(f"{BASE}/replenishment-candidates", headers=leader)
        assert resp.status_code == 200, resp.text
        assert resp.json()["data"] == {
            "scan": None,
            "total": 0,
            "page": 1,
            "pageSize": 50,
            "items": [],
        }
        assert api.master.scan_context_calls == 0

    def test_manual_scan_runs_in_background_and_candidates_read_db(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        resp = api.client.post(
            f"{BASE}/replenishment-scans",
            json={"asOf": "2026-03-31"},
            headers=leader,
        )
        assert resp.status_code == 200, resp.text
        created = resp.json()["data"]
        assert created["status"] == "running"
        assert created["asOf"] == "2026-03-31"
        assert created["trigger"] == "manual"
        assert created["triggeredBy"] == "planner"
        assert created["scanId"].startswith("scan-")
        assert created["scannedCount"] == 0
        assert created["finishedAt"] is None

        detail = api.client.get(
            f"{BASE}/replenishment-scans/{created['scanId']}", headers=leader
        )
        assert detail.status_code == 200, detail.text
        finished = detail.json()["data"]
        assert finished["status"] == "completed"
        assert finished["scannedCount"] == 1
        assert finished["suggestedCount"] == 1
        assert finished["stoppedCount"] == 0
        assert finished["failedCount"] == 0
        assert finished["finishedAt"] is not None

        # 后续 ERP 数据读取失败不影响读库接口。
        from contexts.supply_chain.domain.models import DataSourceError

        api.master.errors["load_scan_context"] = DataSourceError("erp down")
        api.master.errors["daily_avg"] = DataSourceError("erp down")
        candidates = api.client.get(
            f"{BASE}/replenishment-candidates",
            headers=leader,
        )
        assert candidates.status_code == 200, candidates.text
        data = candidates.json()["data"]
        assert data["scan"]["scanId"] == created["scanId"]
        assert data["scan"]["status"] == "completed"
        assert data["scan"]["suggestedCount"] == 1
        assert data["total"] == 1
        assert data["page"] == 1
        assert data["pageSize"] == 50
        assert data["items"] == [
            {
                "sku": SKU,
                "status": "suggested",
                "stopReason": None,
                "errorMessage": None,
                "suggestedQty": 72,
                "dailyAvg": 4,
                "netGap": 51,
                "cargoValue": 2808,
                "currency": "CNY",
                "riskLevel": "low",
                "approvalRoute": "auto",
                "recommendedSupplier": "SUP-B",
                "urgency": "中",
                "statusText": "待处理",
                "suggestedPurchaseDate": "2026-03-31",
            }
        ]
        # 不写运行/草稿/账本。
        assert api.client.get(f"{BASE}/runs", headers=leader).json()["data"]["total"] == 0
        assert api.client.get(f"{BASE}/drafts", headers=leader).json()["data"]["total"] == 0
        assert api.client.get(f"{BASE}/ledger", headers=leader).json()["data"]["total"] == 0

    def test_scan_request_validation_and_conflict(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        from contexts.supply_chain.domain.models import Role

        for payload in (
            {"limit": 0},
            {"limit": 501},
            {"asOf": "not-a-date"},
            {"skus": []},
            {"unknown": True},
        ):
            resp = api.client.post(
                f"{BASE}/replenishment-scans", json=payload, headers=leader
            )
            assert resp.status_code == 400, (payload, resp.text)
            assert resp.json()["code"] == 40000

        with api.service() as service:
            running = service.start_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        resp = api.client.post(
            f"{BASE}/replenishment-scans", json={}, headers=leader
        )
        assert resp.status_code == 409
        assert resp.json()["code"] == 40900
        assert resp.json()["message"] == "已有补货扫描正在执行"
        # 清理遗留 running 后不再冲突。
        with api.service() as service:
            service.mark_interrupted_scans_failed()
        retry = api.client.post(f"{BASE}/replenishment-scans", json={}, headers=leader)
        assert retry.status_code == 200, retry.text
        assert retry.json()["data"]["status"] == "running"
        assert api.client.get(
            f"{BASE}/replenishment-scans/{running.scan_id}", headers=leader
        ).json()["data"]["status"] == "failed"

    def test_scan_detail_not_found_and_auth(
        self, api: ApiHarness, leader: dict[str, str], viewer: dict[str, str]
    ) -> None:
        missing = api.client.get(
            f"{BASE}/replenishment-scans/scan-missing", headers=leader
        )
        assert missing.status_code == 404
        assert missing.json()["code"] == 40400

        assert (
            api.client.get(f"{BASE}/replenishment-scans/scan-missing").status_code == 401
        )
        assert (
            api.client.post(f"{BASE}/replenishment-scans", json={}).status_code == 401
        )
        # viewer 只读：不可触发扫描。
        forbidden = api.client.post(
            f"{BASE}/replenishment-scans", json={}, headers=viewer
        )
        assert forbidden.status_code == 403
        assert forbidden.json()["code"] == 40300
        # buyer 具备 run 权限：可触发扫描并读取详情。
        buyer = api.login_headers("buyer")
        created = api.client.post(
            f"{BASE}/replenishment-scans",
            json={"asOf": "2026-03-31", "limit": 1},
            headers=buyer,
        )
        assert created.status_code == 200, created.text
        scan_id = created.json()["data"]["scanId"]
        detail = api.client.get(
            f"{BASE}/replenishment-scans/{scan_id}", headers=viewer
        )
        assert detail.status_code == 200, detail.text
        assert detail.json()["data"]["status"] == "completed"

    def test_invalid_candidate_query_params_return_400(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        for params in (
            {"page": 0},
            {"pageSize": 0},
            {"pageSize": 201},
            {"page": "abc"},
            {"status": "bogus"},
        ):
            resp = api.client.get(
                f"{BASE}/replenishment-candidates", params=params, headers=leader
            )
            assert resp.status_code == 400, (params, resp.text)
            assert resp.json()["code"] == 40000


class TestReadAuth:
    """只读路由的鉴权与角色访问。"""

    READ_PATHS = [
        f"{BASE}/decisions/demo",
        f"{BASE}/replenishment-candidates",
        f"{BASE}/dashboard/overview",
        f"{BASE}/runs",
        f"{BASE}/drafts",
        f"{BASE}/approvals",
        f"{BASE}/purchase-orders",
        f"{BASE}/ledger",
        f"{BASE}/policy-versions",
    ]

    @pytest.mark.parametrize("path", READ_PATHS)
    def test_read_requires_bearer(self, api: ApiHarness, path: str) -> None:
        resp = api.client.get(path)
        assert resp.status_code == 401
        assert resp.json()["code"] == 40100

    @pytest.mark.parametrize("path", READ_PATHS)
    def test_viewer_can_read(
        self, api: ApiHarness, viewer: dict[str, str], path: str
    ) -> None:
        resp = api.client.get(path, headers=viewer)
        assert resp.status_code == 200, resp.text
        assert resp.json()["code"] == 0


class TestDashboardOverview:
    """GET /dashboard/overview。"""

    def test_empty_dashboard(self, api: ApiHarness, leader: dict[str, str]) -> None:
        resp = api.client.get(f"{BASE}/dashboard/overview", headers=leader)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["draftCount"] == 0
        assert data["approvalRouteDistribution"] == {
            "auto": 0,
            "approval": 0,
            "multi_approval": 0,
        }
        assert data["pendingApprovalCount"] == 0
        assert data["recentRuns"] == []

    def test_dashboard_reflects_runs_and_approvals(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        auto_run = _run(api, "dash-auto")
        approval_run = _run(api, "dash-approval", autonomy=AutonomyLevel.SEMI_AUTO)
        stopped_run = _run(api, "dash-stop", sku="NO-SALES-SKU")

        resp = api.client.get(f"{BASE}/dashboard/overview", headers=leader)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["draftCount"] == 2
        assert data["approvalRouteDistribution"] == {
            "auto": 1,
            "approval": 1,
            "multi_approval": 0,
        }
        assert data["pendingApprovalCount"] == 1
        recent = data["recentRuns"]
        assert len(recent) == 3
        assert recent[0]["runId"] == stopped_run.run_id
        assert {item["runId"] for item in recent} == {
            auto_run.run_id,
            approval_run.run_id,
            stopped_run.run_id,
        }
        # 概览里的运行摘要不包含检查点，但包含关键业务字段。
        first = recent[0]
        assert first["sku"] == "NO-SALES-SKU"
        assert first["status"] == "stopped"
        assert "checkpoint" not in first


class TestRunsApi:
    """GET /runs 与 GET /runs/{runId}。"""

    def test_list_pagination_newest_first(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        r1 = _run(api, "runs-1")
        r2 = _run(api, "runs-2")
        r3 = _run(api, "runs-3")

        resp = api.client.get(
            f"{BASE}/runs", params={"page": 1, "pageSize": 2}, headers=leader
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["total"] == 3
        assert data["page"] == 1
        assert data["pageSize"] == 2
        assert [item["runId"] for item in data["items"]] == [r3.run_id, r2.run_id]

        page2 = api.client.get(
            f"{BASE}/runs", params={"page": 2, "pageSize": 2}, headers=leader
        ).json()["data"]
        assert [item["runId"] for item in page2["items"]] == [r1.run_id]

        # 超出页范围返回空列表但保留 total。
        page9 = api.client.get(
            f"{BASE}/runs", params={"page": 9, "pageSize": 2}, headers=leader
        ).json()["data"]
        assert page9["items"] == []
        assert page9["total"] == 3

    @pytest.mark.parametrize(
        "params",
        [{"page": 0}, {"pageSize": 0}, {"pageSize": 101}, {"page": "abc"}],
    )
    def test_invalid_pagination_returns_400(
        self, api: ApiHarness, leader: dict[str, str], params: dict
    ) -> None:
        resp = api.client.get(f"{BASE}/runs", params=params, headers=leader)
        assert resp.status_code == 400
        assert resp.json()["code"] == 40000

    def test_detail_contains_decision_supplier_and_checkpoint(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        run = _run(api, "run-detail")
        resp = api.client.get(f"{BASE}/runs/{run.run_id}", headers=leader)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["runId"] == run.run_id
        assert data["sku"] == SKU
        assert data["asOf"] == "2026-03-31"
        assert data["status"] == "completed"
        assert data["approvalRoute"] == "auto"
        assert data["createdBy"] == "planner"
        assert "TEE-RD-S" in data["explanation"]
        assert data["decision"]["suggestedQty"] == 72
        assert data["decision"]["riskLevel"] == "low"
        assert data["supplier"]["recommended"] == "SUP-B"
        assert data["supplier"]["ranked"][0]["supplierId"] == "SUP-B"
        assert data["supplier"]["ranked"][0]["quote"]["unitPrice"] == 39
        checkpoint = data["checkpoint"]
        assert checkpoint["step"] == "completed"
        assert checkpoint["payload"]["po_no"] == "PO-2026-0001"
        assert checkpoint["createdAt"]

    def test_detail_not_found(self, api: ApiHarness, leader: dict[str, str]) -> None:
        resp = api.client.get(f"{BASE}/runs/run-missing", headers=leader)
        assert resp.status_code == 404
        assert resp.json()["code"] == 40400


class TestDraftsApi:
    """GET /drafts 与 GET /drafts/{draftId}。"""

    def test_list_filter_pagination_and_detail(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        _run(api, "draft-1")
        _run(api, "draft-2", autonomy=AutonomyLevel.SEMI_AUTO)

        resp = api.client.get(
            f"{BASE}/drafts",
            params={"status": "po_created", "page": 1, "pageSize": 1},
            headers=leader,
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["total"] == 2
        assert len(data["items"]) == 1
        assert data["items"][0]["status"] == "po_created"

        none = api.client.get(
            f"{BASE}/drafts", params={"status": "draft"}, headers=leader
        ).json()["data"]
        assert none["total"] == 0
        assert none["items"] == []

        draft_id = data["items"][0]["draftId"]
        detail = api.client.get(f"{BASE}/drafts/{draft_id}", headers=leader)
        assert detail.status_code == 200, detail.text
        d = detail.json()["data"]
        assert d["draftId"] == draft_id
        assert d["quantity"] == 72
        assert d["unitCost"] == 39
        assert d["cargoValue"] == 2808
        assert d["currency"] == "CNY"
        assert d["supplierId"] == "SUP-B"
        assert d["status"] == "po_created"
        assert d["decision"]["suggestedQty"] == 72
        assert d["supplier"]["recommended"] == "SUP-B"
        assert d["explanation"]

    def test_invalid_status_returns_400_and_missing_404(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        bad = api.client.get(
            f"{BASE}/drafts", params={"status": "bogus"}, headers=leader
        )
        assert bad.status_code == 400
        assert bad.json()["code"] == 40000

        missing = api.client.get(f"{BASE}/drafts/drf-missing", headers=leader)
        assert missing.status_code == 404
        assert missing.json()["code"] == 40400


class TestApprovalsApi:
    """GET /approvals 列表与状态过滤。"""

    def test_list_and_status_filter(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        run = _run(api, "approval-1", autonomy=AutonomyLevel.SEMI_AUTO)
        resp = api.client.get(f"{BASE}/approvals", headers=leader)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["total"] == 1
        item = data["items"][0]
        assert item["approvalId"]
        assert item["poId"]
        assert item["route"] == "approval"
        assert item["policyVersion"] == "v1"
        assert item["status"] == "pending"
        assert item["requiredApprovers"] == ["采购经理"]
        assert item["decidedBy"] is None
        assert item["createdAt"]
        assert run.status.value == "pending_approval"

        pending = api.client.get(
            f"{BASE}/approvals", params={"status": "pending"}, headers=leader
        ).json()["data"]
        assert pending["total"] == 1
        approved = api.client.get(
            f"{BASE}/approvals", params={"status": "approved"}, headers=leader
        ).json()["data"]
        assert approved["total"] == 0
        assert approved["items"] == []


class TestPurchaseOrdersApi:
    """GET /purchase-orders 与详情（状态、ERP 回执、PO 号、到货跟踪）。"""

    def test_list_and_detail_fields(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        _run(api, "po-auto")
        _run(api, "po-approval", autonomy=AutonomyLevel.SEMI_AUTO)

        resp = api.client.get(f"{BASE}/purchase-orders", headers=leader)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["total"] == 2
        items = data["items"]
        assert len(items) == 2
        # 最新创建的采购单排在最前（approval 路由）。
        pending = items[0]
        assert pending["status"] == "pending_approval"
        assert pending["approvalRoute"] == "approval"
        assert pending["poNo"] is None
        assert pending["eta"] is None
        assert pending["arrivalStatus"] is None
        assert pending["erpReceipts"] is None
        assert pending["reversible"] is False

        auto_item = items[1]
        assert auto_item["status"] == "confirmed"
        assert auto_item["approvalRoute"] == "auto"
        assert auto_item["poNo"] == "PO-2026-0001"
        assert auto_item["eta"] == "2026-04-18"
        assert auto_item["arrivalStatus"] == "scheduled"
        assert auto_item["reversible"] is False
        assert auto_item["erpReceipts"]["create"]["poNo"] == "PO-2026-0001"
        assert auto_item["erpReceipts"]["submit"]["poNo"] == "PO-2026-0001"
        assert auto_item["erpReceipts"]["place"]["poNo"] == "PO-2026-0001"

        detail = api.client.get(
            f"{BASE}/purchase-orders/{auto_item['poId']}", headers=leader
        )
        assert detail.status_code == 200, detail.text
        assert detail.json()["data"]["poNo"] == "PO-2026-0001"

    def test_missing_po_returns_404(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        resp = api.client.get(f"{BASE}/purchase-orders/po-missing", headers=leader)
        assert resp.status_code == 404
        assert resp.json()["code"] == 40400


class TestLedgerApi:
    """GET /ledger 过滤、分页与聚合。"""

    def test_filters_pagination_and_aggregate(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        _run(api, "ledger-auto")
        _run(api, "ledger-approval", autonomy=AutonomyLevel.SEMI_AUTO)

        full = api.client.get(
            f"{BASE}/ledger", params={"page": 1, "pageSize": 3}, headers=leader
        )
        assert full.status_code == 200, full.text
        data = full.json()["data"]
        assert len(data["items"]) == 3
        assert data["total"] > 3
        assert data["aggregate"]["total"] == data["total"]
        assert data["aggregate"]["byResult"]["success"] >= 1
        assert data["aggregate"]["byRisk"]["low"] >= 1
        sample_item = data["items"][0]
        for key in (
            "recordId",
            "actionType",
            "objectType",
            "objectId",
            "result",
            "createdAt",
        ):
            assert key in sample_item

        # 过滤：动作类型 + 风险。
        by_action = api.client.get(
            f"{BASE}/ledger",
            params={"actionType": "create_purchase_order", "risk": "low"},
            headers=leader,
        ).json()["data"]
        assert by_action["total"] > 0
        assert all(
            item["actionType"] == "create_purchase_order" for item in by_action["items"]
        )
        assert all(item["riskLevel"] == "low" for item in by_action["items"])
        assert by_action["aggregate"]["total"] == by_action["total"]

        # 过滤：结果。
        by_result = api.client.get(
            f"{BASE}/ledger", params={"result": "success"}, headers=leader
        ).json()["data"]
        assert by_result["total"] > 0
        assert all(item["result"] == "success" for item in by_result["items"])

        # 过滤：对象类型与对象类型:ID。
        po_entries = api.client.get(
            f"{BASE}/ledger", params={"object": "purchase_order"}, headers=leader
        ).json()["data"]
        assert po_entries["total"] > 0
        assert all(item["objectType"] == "purchase_order" for item in po_entries["items"])
        po_id = po_entries["items"][0]["objectId"]
        exact = api.client.get(
            f"{BASE}/ledger",
            params={"object": f"purchase_order:{po_id}"},
            headers=leader,
        ).json()["data"]
        assert exact["total"] > 0
        assert all(
            item["objectType"] == "purchase_order" and item["objectId"] == po_id
            for item in exact["items"]
        )

        # 过滤：日期闭区间（取任一记录所在 UTC 日期）。
        entry_date = sample_item["createdAt"][:10]
        by_date = api.client.get(
            f"{BASE}/ledger",
            params={"from": entry_date, "to": entry_date, "pageSize": 100},
            headers=leader,
        ).json()["data"]
        assert by_date["total"] == data["total"]
        future = api.client.get(
            f"{BASE}/ledger",
            params={"from": "2099-01-01", "to": "2099-01-02"},
            headers=leader,
        ).json()["data"]
        assert future["total"] == 0
        assert future["aggregate"]["total"] == 0

    def test_invalid_ledger_params_return_400(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        for params in (
            {"actionType": "nope"},
            {"risk": "nope"},
            {"from": "2026-04-02", "to": "2026-04-01"},
            {"from": "bad-date"},
        ):
            resp = api.client.get(f"{BASE}/ledger", params=params, headers=leader)
            assert resp.status_code == 400, params
            assert resp.json()["code"] == 40000


class TestPolicyVersionsApi:
    """GET /policy-versions 策略版本列表与当前版本。"""

    def test_lists_active_and_inactive_versions(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        with api.session_factory() as session:
            repo = SqlPolicyVersionRepository(session)
            repo.register(
                PolicyVersion(
                    "v2",
                    PolicyThresholds(
                        auto_limit=Decimal("5000"), approval_limit=Decimal("200000")
                    ),
                    AutonomyLevel.SEMI_AUTO,
                )
            )
        resp = api.client.get(f"{BASE}/policy-versions", headers=leader)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["activeVersion"] == "v1"
        assert data["total"] == 2
        by_version = {item["version"]: item for item in data["items"]}
        assert by_version["v1"]["active"] is True
        assert by_version["v1"]["thresholds"] == {
            "autoLimit": 10000,
            "approvalLimit": 500000,
        }
        assert by_version["v1"]["autonomyLevel"] == "auto"
        assert by_version["v2"]["active"] is False
        assert by_version["v2"]["thresholds"] == {
            "autoLimit": 5000,
            "approvalLimit": 200000,
        }
        assert by_version["v2"]["autonomyLevel"] == "semi_auto"


class TestReplenishmentScanStartupCleanup:
    """应用启动生命周期：遗留 running 扫描批次标记为 failed。"""

    def test_startup_marks_running_scan_failed(
        self, api: ApiHarness, leader: dict[str, str]
    ) -> None:
        from fastapi.testclient import TestClient

        from contexts.supply_chain.domain.models import (
            ReplenishmentScanStatus,
            Role,
        )

        with api.service() as service:
            running = service.start_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        assert running.status is ReplenishmentScanStatus.RUNNING

        with TestClient(api.app):
            pass

        with api.service() as service:
            cleaned = service.get_replenishment_scan(running.scan_id)
        assert cleaned is not None
        assert cleaned.status is ReplenishmentScanStatus.FAILED
        assert cleaned.error_message is not None and "扫描被中断" in cleaned.error_message
