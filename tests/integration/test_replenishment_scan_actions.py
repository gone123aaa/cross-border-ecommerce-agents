"""补货扫描记录删除与按扫描快照创建运行的应用服务集成测试（不触网）。"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from contexts.supply_chain.domain.models import (
    ApprovalRoute,
    ApprovalStatus,
    AutonomyLevel,
    DataSourceError,
    DraftStatus,
    InventorySnapshot,
    PermissionDenied,
    PurchaseOrderStatus,
    ReplenishmentItemStatus,
    ReplenishmentReferenceItem,
    ReplenishmentRule,
    ReplenishmentScanStatus,
    Role,
    RunStatus,
    ScanRunningError,
    StopReason,
    SupplierQuote,
)
from tests.integration.orchestration_support import (
    AS_OF,
    SKU,
    FakeMasterData,
    Harness,
    default_suppliers,
    tee_rule,
)

_READ_METHODS = (
    "daily_avg",
    "get_inventory",
    "list_transfers",
    "get_rule",
    "list_suppliers",
    "list_replenishment_items",
    "load_scan_context",
)


def _add_decision_skus(master: FakeMasterData) -> None:
    """补充覆盖 suggested/no_replenishment/no_compliant_supplier/missing_sales/failed 的假数据。"""
    # 无需补货：销量 1、库存充足，净缺口 0。
    master.sales[("SKU-NO", AS_OF)] = Decimal("1")
    master.inventory["SKU-NO"] = InventorySnapshot(on_hand_available=1000, fba_available=0)
    master.rules["SKU-NO"] = ReplenishmentRule(20, 14, 24, 24, Decimal("10"))
    master.suppliers["SKU-NO"] = default_suppliers()
    # 无合规供应商：规则计算有建议量，但只有停用供应商。
    master.sales[("SKU-NOSUP", AS_OF)] = Decimal("4")
    master.inventory["SKU-NOSUP"] = master.inventory[SKU]
    master.rules["SKU-NOSUP"] = tee_rule()
    master.suppliers["SKU-NOSUP"] = [
        SupplierQuote("SUP-X", "inactive", Decimal("39"), 18, None, 24)
    ]
    # 无销量：daily_avg 返回 None → missing_sales。
    master.rules["SKU-NOSALES"] = tee_rule()
    master.suppliers["SKU-NOSALES"] = default_suppliers()
    # 单 SKU 销量查询异常 → failed。
    master.sales[("SKU-FAIL", AS_OF)] = Decimal("2")
    master.rules["SKU-FAIL"] = tee_rule()
    master.suppliers["SKU-FAIL"] = default_suppliers()
    master.sku_errors[("daily_avg", "SKU-FAIL")] = DataSourceError("sales timeout")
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


def _break_all_reads(master: FakeMasterData) -> None:
    """让所有只读 ERP 端口调用都抛错，用于证明快照运行不重新读 ERP。"""
    for name in _READ_METHODS:
        master.errors[name] = DataSourceError("erp down")


def test_delete_scan_cascades_items_and_guards_running_and_permissions(
    tmp_path: Path,
) -> None:
    """删除扫描批次：仅 planner；级联删明细；不存在返回 False；运行中拒绝；其他批次不受影响。"""
    master = FakeMasterData()
    _add_decision_skus(master)
    harness = Harness(tmp_path, master=master)
    try:
        first = harness.service().run_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        second = harness.service().run_replenishment_scan(
            as_of=AS_OF, skus=[SKU], role=Role.PLANNER
        )
        assert first.status is ReplenishmentScanStatus.COMPLETED
        assert len(harness.scan_repo().list_items(first.scan_id)) == 5

        service = harness.service()
        for role in (Role.BUYER, Role.VIEWER, Role.FINANCE):
            with pytest.raises(PermissionDenied):
                service.delete_replenishment_scan(first.scan_id, role=role)
        assert harness.scan_repo().get_scan(first.scan_id) is not None

        assert service.delete_replenishment_scan("scan-missing", role=Role.PLANNER) is False
        assert service.delete_replenishment_scan(first.scan_id, role=Role.PLANNER) is True
        assert harness.scan_repo().get_scan(first.scan_id) is None
        assert harness.scan_repo().list_items(first.scan_id) == []
        assert harness.scan_repo().count_scans() == 1
        assert harness.scan_repo().get_scan(second.scan_id) is not None
        assert service.delete_replenishment_scan(first.scan_id, role=Role.PLANNER) is False

        running = service.start_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        with pytest.raises(ScanRunningError):
            service.delete_replenishment_scan(running.scan_id, role=Role.PLANNER)
        assert harness.scan_repo().get_scan(running.scan_id) is not None
    finally:
        harness.close()


def test_snapshot_run_suggested_auto_route_without_erp_reads(tmp_path: Path) -> None:
    """按快照运行建议补货 SKU：不读 ERP，生成草稿/采购单并完成 Fake ERP 写与到货跟踪。"""
    master = FakeMasterData()
    _add_decision_skus(master)
    harness = Harness(tmp_path, master=master)
    try:
        scan = harness.service().run_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        item = harness.scan_repo().get_item(scan.scan_id, SKU)
        assert item is not None and item.status is ReplenishmentItemStatus.SUGGESTED

        _break_all_reads(master)
        service = harness.service()
        run = service.run_replenishment_from_scan(
            scan.scan_id, SKU, "snap-key-1", role=Role.BUYER
        )
        assert run is not None
        assert run.status is RunStatus.COMPLETED
        assert run.as_of == AS_OF
        assert run.created_by == "buyer"
        assert run.stop_reason is None
        assert run.approval_route is ApprovalRoute.AUTO
        decision = json.loads(run.decision_json or "{}")
        assert decision["suggested_qty"] == 72
        assert decision["approval_route"] == "auto"
        assert decision["policy_version"] == "v1"
        assert json.loads(run.supplier_json or "{}") == json.loads(item.supplier_json or "{}")
        assert "SUP-B" in run.explanation
        assert "PO-2026-0001" in run.explanation

        drafts = harness.draft_repo().list()
        assert len(drafts) == 1
        draft = drafts[0]
        assert draft.run_id == run.run_id
        assert draft.sku == SKU
        assert draft.supplier_id == "SUP-B"
        assert draft.quantity == 72
        assert draft.unit_cost == Decimal("39.0000") or draft.unit_cost == Decimal("39")
        assert draft.cargo_value == Decimal("2808.00") or draft.cargo_value == Decimal("2808")
        assert draft.currency == "CNY"
        assert draft.status is DraftStatus.PO_CREATED
        assert draft.created_by == "buyer"
        assert draft.idempotency_key == "snap-key-1"

        orders = harness.po_repo().list()
        assert len(orders) == 1
        order = orders[0]
        assert order.draft_id == draft.draft_id
        assert order.status is PurchaseOrderStatus.CONFIRMED
        assert order.po_no == "PO-2026-0001"
        assert order.supplier_id == "SUP-B"
        assert order.quantity == 72
        assert order.eta is not None and order.eta.isoformat() == "2026-04-18"
        assert order.arrival_status is not None
        assert order.arrival_status.value == "scheduled"
        assert harness.approval_repo().list() == []

        checkpoint = service.get_run_checkpoint(run.run_id)
        assert checkpoint is not None
        assert checkpoint.step == "completed"
        payload = json.loads(checkpoint.payload_json)
        assert payload["po_no"] == "PO-2026-0001"
        assert payload["eta"] == "2026-04-18"
        assert payload["arrival_status"] == "scheduled"

        ledger = harness.ledger_entries()
        assert any(entry.object_type == "run" and entry.object_id == run.run_id for entry in ledger)
        assert any(entry.object_type == "purchase_order" for entry in ledger)
        assert master.scan_context_calls == 1  # 仅扫描时预读一次，快照运行不再读

        # 同键同载荷重放返回同一运行，不重复建草稿/采购单/账本。
        ledger_count = len(ledger)
        replay = harness.service().run_replenishment_from_scan(
            scan.scan_id, SKU, "snap-key-1", role=Role.BUYER
        )
        assert replay is not None and replay.run_id == run.run_id
        assert len(harness.draft_repo().list()) == 1
        assert len(harness.po_repo().list()) == 1
        assert len(harness.ledger_entries()) == ledger_count

        # 同键异载荷：创建幂等冲突运行，不改写原映射。
        conflict = harness.service().run_replenishment_from_scan(
            scan.scan_id, "SKU-NO", "snap-key-1", role=Role.BUYER
        )
        assert conflict is not None
        assert conflict.run_id != run.run_id
        assert conflict.status is RunStatus.STOPPED
        assert conflict.stop_reason is StopReason.IDEMPOTENCY_CONFLICT
        assert len(harness.po_repo().list()) == 1
    finally:
        harness.close()


def test_snapshot_run_no_replenishment_and_no_compliant_supplier(tmp_path: Path) -> None:
    """按快照运行无需补货 SKU 直接完成；无合规供应商 SKU 停止并保留决策快照。"""
    master = FakeMasterData()
    _add_decision_skus(master)
    harness = Harness(tmp_path, master=master)
    try:
        scan = harness.service().run_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        no_repl_item = harness.scan_repo().get_item(scan.scan_id, "SKU-NO")
        nosup_item = harness.scan_repo().get_item(scan.scan_id, "SKU-NOSUP")
        assert no_repl_item is not None
        assert no_repl_item.status is ReplenishmentItemStatus.NO_REPLENISHMENT
        assert nosup_item is not None and nosup_item.status is ReplenishmentItemStatus.STOPPED
        _break_all_reads(master)

        service = harness.service()
        no_repl = service.run_replenishment_from_scan(
            scan.scan_id, "SKU-NO", "snap-no", role=Role.PLANNER
        )
        assert no_repl is not None
        assert no_repl.status is RunStatus.COMPLETED
        assert no_repl.stop_reason is None
        assert no_repl.decision_json == no_repl_item.decision_json
        assert no_repl.supplier_json is None
        assert no_repl.approval_route is None
        assert "无需创建草稿或采购单" in no_repl.explanation
        checkpoint = service.get_run_checkpoint(no_repl.run_id)
        assert checkpoint is not None and checkpoint.step == "completed"
        assert json.loads(checkpoint.payload_json) == {"suggested_qty": 0}

        nosup = service.run_replenishment_from_scan(
            scan.scan_id, "SKU-NOSUP", "snap-nosup", role=Role.BUYER
        )
        assert nosup is not None
        assert nosup.status is RunStatus.STOPPED
        assert nosup.stop_reason is StopReason.NO_COMPLIANT_SUPPLIER
        assert nosup.decision_json == nosup_item.decision_json
        assert nosup.supplier_json is None
        assert nosup.approval_route is None
        assert nosup.explanation == nosup_item.explanation
        checkpoint = service.get_run_checkpoint(nosup.run_id)
        assert checkpoint is not None and checkpoint.step == "stopped"
        assert json.loads(checkpoint.payload_json) == {
            "stop_reason": StopReason.NO_COMPLIANT_SUPPLIER.value
        }

        assert harness.draft_repo().list() == []
        assert harness.po_repo().list() == []
        assert harness.approval_repo().list() == []
        stopped_entries = [
            entry
            for entry in harness.ledger_entries()
            if entry.object_type == "run" and entry.object_id == nosup.run_id
        ]
        assert stopped_entries and stopped_entries[-1].result == "stopped"
    finally:
        harness.close()


def test_snapshot_run_respects_current_policy_autonomy(tmp_path: Path) -> None:
    """扫描后当前策略切为半自动：快照运行按当前策略进入待审批并生成审批单。"""
    master = FakeMasterData()
    _add_decision_skus(master)
    harness = Harness(tmp_path, master=master)
    try:
        scan = harness.service().run_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        harness.policy_repo().set_autonomy(AutonomyLevel.SEMI_AUTO, role=Role.PLANNER)
        _break_all_reads(master)

        run = harness.service().run_replenishment_from_scan(
            scan.scan_id, SKU, "snap-semi", role=Role.PLANNER
        )
        assert run is not None
        assert run.status is RunStatus.PENDING_APPROVAL
        assert run.approval_route is ApprovalRoute.APPROVAL
        decision = json.loads(run.decision_json or "{}")
        assert decision["approval_route"] == "approval"
        assert "待审批" in run.explanation

        approvals = harness.approval_repo().list()
        assert len(approvals) == 1
        approval = approvals[0]
        assert approval.status is ApprovalStatus.PENDING
        assert approval.route is ApprovalRoute.APPROVAL
        orders = harness.po_repo().list()
        assert len(orders) == 1
        assert orders[0].status is PurchaseOrderStatus.PENDING_APPROVAL
        assert orders[0].approval_route is ApprovalRoute.APPROVAL
        checkpoint = harness.service().get_run_checkpoint(run.run_id)
        assert checkpoint is not None and checkpoint.step == "pending_approval"
        payload = json.loads(checkpoint.payload_json)
        assert payload["po_id"] == orders[0].po_id
        assert payload["approval_id"] == approval.approval_id
        assert payload["approval_route"] == "approval"
    finally:
        harness.close()


def test_snapshot_run_rejects_items_without_decision_and_invalid_requests(
    tmp_path: Path,
) -> None:
    """快照运行的边界：缺失批次/明细返回 None；无决策结果/未完成批次/空参数报错；权限校验。"""
    master = FakeMasterData()
    _add_decision_skus(master)
    harness = Harness(tmp_path, master=master)
    try:
        scan = harness.service().run_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        service = harness.service()

        assert (
            service.run_replenishment_from_scan("scan-missing", SKU, "k", role=Role.PLANNER)
            is None
        )
        assert (
            service.run_replenishment_from_scan(
                scan.scan_id, "SKU-UNKNOWN", "k", role=Role.PLANNER
            )
            is None
        )

        for role in (Role.VIEWER, Role.FINANCE):
            with pytest.raises(PermissionDenied):
                service.run_replenishment_from_scan(scan.scan_id, SKU, "k", role=role)

        for sku in ("SKU-NOSALES", "SKU-FAIL"):
            with pytest.raises(ValueError, match="无决策结果"):
                service.run_replenishment_from_scan(
                    scan.scan_id, sku, f"k-{sku}", role=Role.PLANNER
                )
        with pytest.raises(ValueError):
            service.run_replenishment_from_scan(scan.scan_id, " ", "k", role=Role.PLANNER)
        with pytest.raises(ValueError):
            service.run_replenishment_from_scan(scan.scan_id, SKU, " ", role=Role.PLANNER)

        master.errors["load_scan_context"] = DataSourceError("erp down")
        failed = harness.service().run_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        assert failed.status is ReplenishmentScanStatus.FAILED
        with pytest.raises(ValueError, match="已完成"):
            harness.service().run_replenishment_from_scan(
                failed.scan_id, SKU, "k-failed", role=Role.PLANNER
            )

        assert harness.run_repo().list() == []
        assert harness.draft_repo().list() == []
        assert harness.po_repo().list() == []
    finally:
        harness.close()
