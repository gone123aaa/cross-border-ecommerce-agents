"""补货扫描记录删除、推荐结果筛选分页与按快照创建运行 API 测试（假 ERP，不触网）。"""

from __future__ import annotations

from decimal import Decimal

import pytest

from contexts.supply_chain.domain.models import (
    DataSourceError,
    InventorySnapshot,
    ReplenishmentRule,
    Role,
    SupplierQuote,
)
from tests.api.api_support import ApiHarness
from tests.integration.orchestration_support import (
    AS_OF,
    SKU,
    default_suppliers,
    tee_rule,
)

BASE = "/api/v1/supply-chain"

_READ_METHODS = (
    "daily_avg",
    "get_inventory",
    "list_transfers",
    "get_rule",
    "list_suppliers",
    "list_replenishment_items",
    "load_scan_context",
)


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


def _configure_mixed_master(api: ApiHarness) -> None:
    """补充覆盖建议/无需补货/无合规供应商/缺销量/失败的假主数据。"""
    master = api.master
    master.sales[("SKU-NO", AS_OF)] = Decimal("1")
    master.inventory["SKU-NO"] = InventorySnapshot(on_hand_available=1000, fba_available=0)
    master.rules["SKU-NO"] = ReplenishmentRule(20, 14, 24, 24, Decimal("10"))
    master.suppliers["SKU-NO"] = default_suppliers()

    master.sales[("SKU-NOSUP", AS_OF)] = Decimal("4")
    master.inventory["SKU-NOSUP"] = master.inventory[SKU]
    master.rules["SKU-NOSUP"] = tee_rule()
    master.suppliers["SKU-NOSUP"] = [
        SupplierQuote("SUP-X", "inactive", Decimal("39"), 18, None, 24)
    ]

    master.rules["SKU-NOSALES"] = tee_rule()
    master.suppliers["SKU-NOSALES"] = default_suppliers()

    master.sales[("SKU-FAIL", AS_OF)] = Decimal("2")
    master.rules["SKU-FAIL"] = tee_rule()
    master.suppliers["SKU-FAIL"] = default_suppliers()
    master.sku_errors[("daily_avg", "SKU-FAIL")] = DataSourceError("sales timeout")

    from contexts.supply_chain.domain.models import ReplenishmentReferenceItem

    master.replenishment_items = [
        ReplenishmentReferenceItem(
            sku=SKU,
            suggested_qty=Decimal("72"),
            daily_sales=Decimal("4"),
            urgency="高",
            status_text="待处理",
            suggested_purchase_date=AS_OF,
        ),
        ReplenishmentReferenceItem(
            sku="SKU-NO", suggested_qty=Decimal("10"), suggested_purchase_date=AS_OF
        ),
        ReplenishmentReferenceItem(
            sku="SKU-NOSUP", suggested_qty=Decimal("10"), suggested_purchase_date=AS_OF
        ),
        ReplenishmentReferenceItem(
            sku="SKU-NOSALES", suggested_qty=Decimal("10"), suggested_purchase_date=AS_OF
        ),
        ReplenishmentReferenceItem(
            sku="SKU-FAIL", suggested_qty=Decimal("10"), suggested_purchase_date=AS_OF
        ),
    ]


def _create_scan(api: ApiHarness, headers: dict[str, str]) -> str:
    """手动触发一次扫描（TestClient 下后台任务同步执行完成），返回 scanId。"""
    resp = api.client.post(
        f"{BASE}/replenishment-scans", json={"asOf": "2026-03-31"}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]["scanId"]


def _break_all_reads(api: ApiHarness) -> None:
    """让所有只读 ERP 端口调用抛错，证明快照运行不重新读 ERP。"""
    for name in _READ_METHODS:
        api.master.errors[name] = DataSourceError("erp down")


def test_delete_scan_endpoint_permissions_cascade_and_conflict(
    api: ApiHarness,
    planner: dict[str, str],
    buyer: dict[str, str],
    viewer: dict[str, str],
    finance: dict[str, str],
) -> None:
    """删除扫描批次：仅 planner；级联明细与历史；404/409/403/401。"""
    _configure_mixed_master(api)
    scan_id = _create_scan(api, planner)
    items_before = api.client.get(
        f"{BASE}/replenishment-scans/{scan_id}/items", headers=planner
    )
    assert items_before.status_code == 200
    assert items_before.json()["data"]["total"] == 5

    for headers in (buyer, viewer, finance):
        resp = api.client.delete(f"{BASE}/replenishment-scans/{scan_id}", headers=headers)
        assert resp.status_code == 403, resp.text
        assert resp.json()["code"] == 40300
    assert api.client.delete(f"{BASE}/replenishment-scans/{scan_id}").status_code == 401

    deleted = api.client.delete(f"{BASE}/replenishment-scans/{scan_id}", headers=planner)
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["data"] == {"scanId": scan_id, "deleted": True}

    assert (
        api.client.get(f"{BASE}/replenishment-scans/{scan_id}", headers=planner).status_code
        == 404
    )
    assert (
        api.client.get(
            f"{BASE}/replenishment-scans/{scan_id}/items", headers=planner
        ).status_code
        == 404
    )
    history = api.client.get(f"{BASE}/replenishment-scans", headers=planner).json()["data"]
    assert history["total"] == 0
    candidates = api.client.get(f"{BASE}/replenishment-candidates", headers=planner).json()[
        "data"
    ]
    assert candidates == {
        "scan": None,
        "total": 0,
        "page": 1,
        "pageSize": 50,
        "items": [],
    }

    again = api.client.delete(f"{BASE}/replenishment-scans/{scan_id}", headers=planner)
    assert again.status_code == 404
    assert again.json()["code"] == 40400

    # 运行中的批次拒绝删除（409 / 40900）。
    with api.service() as service:
        running = service.start_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
    conflict = api.client.delete(
        f"{BASE}/replenishment-scans/{running.scan_id}", headers=planner
    )
    assert conflict.status_code == 409
    assert conflict.json()["code"] == 40900
    assert (
        api.client.get(f"{BASE}/replenishment-scans/{running.scan_id}", headers=planner)
        .json()["data"]["status"]
        == "running"
    )


def test_candidates_endpoint_returns_decision_items_with_filters_and_pagination(
    api: ApiHarness, planner: dict[str, str], viewer: dict[str, str]
) -> None:
    """待补货推荐接口：返回有决策结果明细（状态/原因字段）、支持筛选分页与参数校验。"""
    _configure_mixed_master(api)
    scan_id = _create_scan(api, planner)
    _break_all_reads(api)

    resp = api.client.get(f"{BASE}/replenishment-candidates", headers=viewer)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["scan"]["scanId"] == scan_id
    assert data["total"] == 3
    assert data["page"] == 1
    assert data["pageSize"] == 50
    assert [item["sku"] for item in data["items"]] == [SKU, "SKU-NO", "SKU-NOSUP"]
    assert [item["status"] for item in data["items"]] == [
        "suggested",
        "no_replenishment",
        "stopped",
    ]
    assert data["items"][0]["stopReason"] is None
    assert data["items"][0]["suggestedQty"] == 72
    assert data["items"][0]["recommendedSupplier"] == "SUP-B"
    assert data["items"][0]["statusText"] == "待处理"
    assert data["items"][0]["suggestedPurchaseDate"] == "2026-03-31"
    assert data["items"][2]["stopReason"] == "no_compliant_supplier"
    assert data["items"][2]["suggestedQty"] == 72

    suggested = api.client.get(
        f"{BASE}/replenishment-candidates",
        params={"status": "suggested"},
        headers=planner,
    ).json()["data"]
    assert suggested["total"] == 1
    assert [item["sku"] for item in suggested["items"]] == [SKU]

    stopped = api.client.get(
        f"{BASE}/replenishment-candidates",
        params={"status": "stopped"},
        headers=planner,
    ).json()["data"]
    assert stopped["total"] == 1
    assert stopped["items"][0]["sku"] == "SKU-NOSUP"
    assert stopped["items"][0]["stopReason"] == "no_compliant_supplier"

    page_two = api.client.get(
        f"{BASE}/replenishment-candidates",
        params={"page": 2, "pageSize": 2},
        headers=planner,
    ).json()["data"]
    assert page_two["total"] == 3
    assert page_two["page"] == 2
    assert page_two["pageSize"] == 2
    assert [item["sku"] for item in page_two["items"]] == ["SKU-NOSUP"]

    for params in ({"page": 0}, {"pageSize": 201}, {"status": "bogus"}):
        bad = api.client.get(
            f"{BASE}/replenishment-candidates", params=params, headers=planner
        )
        assert bad.status_code == 400, (params, bad.text)
        assert bad.json()["code"] == 40000


def test_snapshot_run_endpoint_auto_route_and_idempotency(
    api: ApiHarness,
    planner: dict[str, str],
    buyer: dict[str, str],
    viewer: dict[str, str],
    finance: dict[str, str],
) -> None:
    """POST /replenishment-scans/{scanId}/runs：按快照创建运行（buyer/planner）、幂等与冲突。"""
    _configure_mixed_master(api)
    scan_id = _create_scan(api, planner)
    _break_all_reads(api)

    url = f"{BASE}/replenishment-scans/{scan_id}/runs"
    payload = {"sku": SKU, "idempotencyKey": "snap-api-1"}

    assert api.client.post(url, json=payload).status_code == 401
    for headers in (viewer, finance):
        forbidden = api.client.post(url, json=payload, headers=headers)
        assert forbidden.status_code == 403, forbidden.text
        assert forbidden.json()["code"] == 40300

    created = api.client.post(url, json=payload, headers=buyer)
    assert created.status_code == 200, created.text
    data = created.json()["data"]
    assert data["runId"].startswith("run-")
    assert data["sku"] == SKU
    assert data["asOf"] == "2026-03-31"
    assert data["status"] == "completed"
    assert data["approvalRoute"] == "auto"
    assert data["createdBy"] == "buyer"
    assert data["decision"]["suggestedQty"] == 72
    assert data["decision"]["approvalRoute"] == "auto"
    assert data["supplier"]["recommended"] == "SUP-B"
    assert data["checkpoint"]["step"] == "completed"
    assert data["checkpoint"]["payload"]["po_no"] == "PO-2026-0001"
    assert data["checkpoint"]["payload"]["eta"] == "2026-04-18"
    assert "PO-2026-0001" in data["explanation"]

    orders = api.client.get(f"{BASE}/purchase-orders", headers=planner).json()["data"]
    assert orders["total"] == 1
    assert orders["items"][0]["status"] == "confirmed"
    assert orders["items"][0]["poNo"] == "PO-2026-0001"
    assert orders["items"][0]["eta"] == "2026-04-18"
    assert orders["items"][0]["arrivalStatus"] == "scheduled"
    drafts = api.client.get(f"{BASE}/drafts", headers=planner).json()["data"]
    assert drafts["total"] == 1
    assert drafts["items"][0]["status"] == "po_created"
    assert drafts["items"][0]["supplierId"] == "SUP-B"

    # 同键同载荷重放：返回同一运行，不重复创建采购单。
    replay = api.client.post(url, json=payload, headers=buyer)
    assert replay.status_code == 200, replay.text
    assert replay.json()["data"]["runId"] == data["runId"]
    assert (
        api.client.get(f"{BASE}/purchase-orders", headers=planner).json()["data"]["total"]
        == 1
    )

    # 同键异载荷：返回幂等冲突运行（stopReason=idempotency_conflict）。
    conflict = api.client.post(
        url, json={"sku": "SKU-NO", "idempotencyKey": "snap-api-1"}, headers=buyer
    )
    assert conflict.status_code == 200, conflict.text
    conflict_data = conflict.json()["data"]
    assert conflict_data["runId"] != data["runId"]
    assert conflict_data["status"] == "stopped"
    assert conflict_data["stopReason"] == "idempotency_conflict"

    # 无需补货 SKU：直接完成，不创建草稿/采购单。
    no_repl = api.client.post(
        url, json={"sku": "SKU-NO", "idempotencyKey": "snap-api-2"}, headers=buyer
    )
    assert no_repl.status_code == 200, no_repl.text
    no_repl_data = no_repl.json()["data"]
    assert no_repl_data["status"] == "completed"
    assert no_repl_data["stopReason"] is None
    assert no_repl_data["decision"]["suggestedQty"] == 0
    assert no_repl_data["checkpoint"]["step"] == "completed"
    assert (
        api.client.get(f"{BASE}/purchase-orders", headers=planner).json()["data"]["total"]
        == 1
    )

    # 无合规供应商 SKU：运行停止并保留决策快照。
    nosup = api.client.post(
        url, json={"sku": "SKU-NOSUP", "idempotencyKey": "snap-api-3"}, headers=planner
    )
    assert nosup.status_code == 200, nosup.text
    nosup_data = nosup.json()["data"]
    assert nosup_data["status"] == "stopped"
    assert nosup_data["stopReason"] == "no_compliant_supplier"
    assert nosup_data["decision"]["suggestedQty"] == 72
    assert nosup_data["checkpoint"]["step"] == "stopped"


def test_snapshot_run_endpoint_errors_and_permissions(
    api: ApiHarness, planner: dict[str, str], buyer: dict[str, str]
) -> None:
    """快照运行接口的参数校验与错误码：404、400、未知字段与已有扫描快照。"""
    _configure_mixed_master(api)
    scan_id = _create_scan(api, planner)
    url = f"{BASE}/replenishment-scans/{scan_id}/runs"

    for sku in ("SKU-NOSALES", "SKU-FAIL"):
        bad = api.client.post(
            url, json={"sku": sku, "idempotencyKey": f"k-{sku}"}, headers=buyer
        )
        assert bad.status_code == 400, bad.text
        assert bad.json()["code"] == 40000
        assert "无决策结果" in bad.json()["message"]

    missing_sku = api.client.post(
        url, json={"sku": "SKU-UNKNOWN", "idempotencyKey": "k-missing"}, headers=buyer
    )
    assert missing_sku.status_code == 404
    assert missing_sku.json()["code"] == 40400

    missing_scan = api.client.post(
        f"{BASE}/replenishment-scans/scan-missing/runs",
        json={"sku": SKU, "idempotencyKey": "k-missing-scan"},
        headers=buyer,
    )
    assert missing_scan.status_code == 404
    assert missing_scan.json()["code"] == 40400

    for payload in (
        {"sku": SKU},
        {"idempotencyKey": "k"},
        {"sku": SKU, "idempotencyKey": "k", "extra": 1},
        {"sku": "", "idempotencyKey": "k"},
    ):
        resp = api.client.post(url, json=payload, headers=buyer)
        assert resp.status_code == 400, (payload, resp.text)
        assert resp.json()["code"] == 40000

    # 未完成/失败批次不能按快照生成补货决策。
    api.master.errors["load_scan_context"] = DataSourceError("erp down")
    failed_scan_id = _create_scan(api, planner)
    failed_resp = api.client.post(
        f"{BASE}/replenishment-scans/{failed_scan_id}/runs",
        json={"sku": SKU, "idempotencyKey": "k-failed-scan"},
        headers=buyer,
    )
    assert failed_resp.status_code == 400
    assert failed_resp.json()["code"] == 40000
    assert "已完成" in failed_resp.json()["message"]

    # 无运行/草稿/采购单写入。
    assert api.client.get(f"{BASE}/runs", headers=planner).json()["data"]["total"] == 0
    assert api.client.get(f"{BASE}/drafts", headers=planner).json()["data"]["total"] == 0
    assert (
        api.client.get(f"{BASE}/purchase-orders", headers=planner).json()["data"]["total"]
        == 0
    )


def test_candidates_route_follows_current_active_policy_and_deny_serialization(
    api: ApiHarness, planner: dict[str, str], viewer: dict[str, str]
) -> None:
    """调整当前策略后推荐路由即时按新策略展示；辅助模式返回 deny。"""
    from contexts.supply_chain.domain.models import (
        AutonomyLevel,
        PolicyThresholds,
        PolicyVersion,
    )
    from contexts.supply_chain.infrastructure.repositories import SqlPolicyVersionRepository

    _configure_mixed_master(api)
    scan_id = _create_scan(api, planner)
    with api.session_factory() as session:
        repo = SqlPolicyVersionRepository(session)
        repo.register(
            PolicyVersion(
                version="v2",
                thresholds=PolicyThresholds(Decimal("5000"), Decimal("500000")),
                autonomy_level=AutonomyLevel.SEMI_AUTO,
            )
        )
        repo.activate("v2", role=Role.PLANNER)

    resp = api.client.get(f"{BASE}/replenishment-candidates", headers=viewer)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    suggested_item = next(item for item in data["items"] if item["sku"] == SKU)
    assert suggested_item["riskLevel"] == "low"
    assert suggested_item["approvalRoute"] == "approval"
    # 扫描历史明细仍为扫描时快照（v1 auto）。
    scan_items = api.client.get(
        f"{BASE}/replenishment-scans/{scan_id}/items",
        params={"status": "suggested"},
        headers=planner,
    ).json()["data"]["items"]
    assert scan_items[0]["approvalRoute"] == "auto"

    # 辅助模式下写操作策略判定为 deny。
    with api.session_factory() as session:
        repo = SqlPolicyVersionRepository(session)
        repo.register(
            PolicyVersion(
                version="v3",
                thresholds=PolicyThresholds(Decimal("5000"), Decimal("500000")),
                autonomy_level=AutonomyLevel.ASSISTED,
            )
        )
        repo.activate("v3", role=Role.PLANNER)
    denied = api.client.get(f"{BASE}/replenishment-candidates", headers=viewer).json()["data"]
    denied_item = next(item for item in denied["items"] if item["sku"] == SKU)
    assert denied_item["approvalRoute"] == "deny"
