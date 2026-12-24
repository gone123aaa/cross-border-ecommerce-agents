"""应用编排集成测试：补货决策短路、失败审计、幂等与端到端 run/resume（FR-033~041）。"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from contexts.supply_chain.domain.models import (
    ActionLedgerEntry,
    ActionType,
    ApprovalRoute,
    ApprovalStatus,
    ArrivalStatus,
    AutonomyLevel,
    Draft,
    DraftStatus,
    PermissionDenied,
    PurchaseOrderStatus,
    ReplenishmentRule,
    RiskLevel,
    Role,
    RunStatus,
    StopReason,
    SupplierQuote,
)
from contexts.supply_chain.infrastructure.fake_erp_write import FakeErpWriteAdapter
from tests.integration.orchestration_support import (
    AS_OF,
    SKU,
    FakeMasterData,
    Harness,
)


@pytest.fixture
def harness(tmp_path: Path) -> Iterator[Harness]:
    item = Harness(tmp_path)
    try:
        yield item
    finally:
        item.close()


def test_run_denies_viewer_with_not_permitted_error(harness: Harness) -> None:
    """viewer 调用 run 抛 PermissionDenied，且不产生任何记录或外部写调用。"""
    service = harness.service()

    with pytest.raises(PermissionDenied):
        service.run_replenishment(
            sku=SKU,
            as_of=AS_OF,
            idempotency_key="idem-viewer",
            role=Role.VIEWER,
        )

    assert harness.run_repo().list() == []
    assert harness.draft_repo().list() == []
    assert harness.ledger_entries() == []
    assert harness.idempotency_repo().get("idem-viewer") is None
    assert harness.erp.list_purchase_orders(SKU) == []


@pytest.mark.parametrize(
    ("expected_reason", "setup"),
    [
        (StopReason.MISSING_SALES, "missing_sales"),
        (StopReason.NEGATIVE_INVENTORY, "negative_inventory"),
        (StopReason.INVALID_CARTON, "invalid_carton"),
        (StopReason.BUDGET_CONFLICT, "budget_conflict"),
        (StopReason.NO_COMPLIANT_SUPPLIER, "no_compliant_supplier"),
    ],
)
def test_run_stop_conditions_short_circuit_with_checkpoint_and_ledger(
    tmp_path: Path,
    expected_reason: StopReason,
    setup: str,
) -> None:
    """各停止条件短路为 STOPPED，不建草稿/采购单/审批/ERP，并写检查点与账本。"""
    master = FakeMasterData()
    budget = Decimal("10000")
    if setup == "missing_sales":
        master.sales.clear()
    elif setup == "negative_inventory":
        master.inventory[SKU] = master.inventory[SKU].__class__(
            on_hand_available=-1, fba_available=70
        )
    elif setup == "invalid_carton":
        master.rules[SKU] = ReplenishmentRule(
            lead_time_days=20,
            safety_days=14,
            moq=24,
            carton_qty=0,
            unit_cost=Decimal("39"),
        )
    elif setup == "budget_conflict":
        budget = Decimal("100")
    elif setup == "no_compliant_supplier":
        master.suppliers[SKU] = []

    harness = Harness(tmp_path, master=master, budget=budget)
    try:
        service = harness.service()
        run = service.run_replenishment(
            sku=SKU,
            as_of=AS_OF,
            idempotency_key=f"idem-{setup}",
            role=Role.PLANNER,
        )

        assert run.status is RunStatus.STOPPED
        assert run.stop_reason is expected_reason
        assert expected_reason.value in run.explanation
        assert run.run_id in {r.run_id for r in harness.run_repo().list()}
        assert harness.draft_repo().list() == []
        assert harness.po_repo().list() == []
        assert harness.approval_repo().list() == []
        assert harness.erp.list_purchase_orders(SKU) == []

        checkpoint = harness.run_repo().get_checkpoint(run.run_id)
        assert checkpoint is not None
        assert checkpoint.step == "stopped"
        assert expected_reason.value in checkpoint.payload_json

        entries = harness.ledger_entries()
        assert len(entries) == 1
        entry = entries[0]
        assert entry.action_type.value == "read"
        assert entry.object_type == "run"
        assert entry.object_id == run.run_id
        assert entry.result == "stopped"
        assert entry.idempotency_key == f"idem-{setup}"
        assert entry.policy_version == "v1"
        assert entry.created_at is not None
        assert expected_reason.value in (entry.detail_json or "")
    finally:
        harness.close()


def test_run_failure_marks_failed_and_does_not_auto_retry(harness: Harness) -> None:
    """端口异常短路为 FAILED，写检查点与账本；同键重放不再重试、不新增记录。"""
    harness.master.errors["daily_avg"] = RuntimeError("sales service down")
    service = harness.service()

    first = service.run_replenishment(
        sku=SKU,
        as_of=AS_OF,
        idempotency_key="idem-fail",
        role=Role.PLANNER,
    )

    assert first.status is RunStatus.FAILED
    assert "sales service down" in first.explanation
    assert harness.draft_repo().list() == []
    assert harness.erp.list_purchase_orders(SKU) == []
    checkpoint = harness.run_repo().get_checkpoint(first.run_id)
    assert checkpoint is not None and checkpoint.step == "failed"
    entries = harness.ledger_entries()
    assert len(entries) == 1
    assert entries[0].result == "failed"
    assert entries[0].object_id == first.run_id
    assert entries[0].policy_version == "v1"

    replay = service.run_replenishment(
        sku=SKU,
        as_of=AS_OF,
        idempotency_key="idem-fail",
        role=Role.PLANNER,
    )

    assert replay.run_id == first.run_id
    assert replay.status is RunStatus.FAILED
    assert len(harness.run_repo().list()) == 1
    assert len(harness.ledger_entries()) == 1


def test_run_policy_deny_keeps_draft_but_no_po_and_replays_idempotently(
    harness: Harness,
) -> None:
    """ASSISTED 下写操作被策略拒绝：保留草稿，不建 PO/审批/ERP；同键同载荷幂等。"""
    service = harness.service()
    first = service.run_replenishment(
        sku=SKU,
        as_of=AS_OF,
        idempotency_key="idem-deny",
        role=Role.PLANNER,
        autonomy_level=AutonomyLevel.ASSISTED,
    )

    assert first.status is RunStatus.STOPPED
    assert first.stop_reason is None
    assert first.approval_route is None
    assert "deny" in first.explanation and "拒绝" in first.explanation
    assert first.decision_json is not None and '"suggested_qty": 72' in first.decision_json
    assert first.supplier_json is not None and "SUP-B" in first.supplier_json

    drafts = harness.draft_repo().list()
    assert len(drafts) == 1
    assert drafts[0].status is DraftStatus.DRAFT
    assert drafts[0].quantity == 72
    assert drafts[0].supplier_id == "SUP-B"
    assert drafts[0].run_id == first.run_id
    assert harness.po_repo().list() == []
    assert harness.approval_repo().list() == []
    assert harness.erp.list_purchase_orders(SKU) == []

    checkpoint = harness.run_repo().get_checkpoint(first.run_id)
    assert checkpoint is not None and checkpoint.step == "denied"

    entries = harness.ledger_entries()
    denied = [entry for entry in entries if entry.result == "denied"]
    assert len(denied) == 1
    assert denied[0].action_type.value == "create_purchase_order"
    assert denied[0].risk_level is RiskLevel.LOW
    assert denied[0].idempotency_key == "idem-deny"
    assert denied[0].policy_version == "v1"
    ledger_count = len(entries)

    # 同键同载荷（角色不参与载荷哈希）返回原 run，不新增草稿或账本。
    replay = service.run_replenishment(
        sku=SKU,
        as_of=AS_OF,
        idempotency_key="idem-deny",
        role=Role.BUYER,
        autonomy_level=AutonomyLevel.ASSISTED,
    )
    assert replay.run_id == first.run_id
    assert len(harness.run_repo().list()) == 1
    assert len(harness.draft_repo().list()) == 1
    assert len(harness.ledger_entries()) == ledger_count

    # viewer 即使幂等键已存在也先被 RBAC 拒绝。
    with pytest.raises(PermissionDenied):
        service.run_replenishment(
            sku=SKU,
            as_of=AS_OF,
            idempotency_key="idem-deny",
            role=Role.VIEWER,
            autonomy_level=AutonomyLevel.ASSISTED,
        )

    # 同键不同载荷：不覆盖原 run，新建 STOPPED 冲突 run，不产生业务副作用。
    conflict = service.run_replenishment(
        sku=SKU,
        as_of=AS_OF,
        idempotency_key="idem-deny",
        role=Role.PLANNER,
        autonomy_level=AutonomyLevel.AUTO,
    )
    assert conflict.run_id != first.run_id
    assert conflict.status is RunStatus.STOPPED
    assert conflict.stop_reason is StopReason.IDEMPOTENCY_CONFLICT
    assert "idempotency_conflict" in conflict.explanation
    assert len(harness.draft_repo().list()) == 1
    assert len(harness.po_repo().list()) == 0
    assert harness.erp.list_purchase_orders(SKU) == []
    conflict_entries = [
        entry
        for entry in harness.ledger_entries()
        if entry.object_id == conflict.run_id
    ]
    assert len(conflict_entries) == 1
    assert conflict_entries[0].result == "stopped"
    assert "idempotency_conflict" in (conflict_entries[0].detail_json or "")


def test_run_existing_draft_with_different_quantity_stops_as_idempotency_conflict(
    harness: Harness,
) -> None:
    """同一幂等键已存在不同数量的草稿时，计算阶段判幂等冲突并短路。"""
    existing = Draft(
        draft_id="draft-existing",
        sku=SKU,
        supplier_id="SUP-B",
        quantity=48,
        unit_cost=Decimal("39"),
        cargo_value=Decimal("1872"),
        currency="CNY",
        status=DraftStatus.DRAFT,
        idempotency_key="idem-draft-conflict",
        created_by="planner",
        run_id=None,
    )
    harness.draft_repo().save(existing)
    service = harness.service()

    run = service.run_replenishment(
        sku=SKU,
        as_of=AS_OF,
        idempotency_key="idem-draft-conflict",
        role=Role.PLANNER,
    )

    assert run.status is RunStatus.STOPPED
    assert run.stop_reason is StopReason.IDEMPOTENCY_CONFLICT
    assert [d.draft_id for d in harness.draft_repo().list()] == ["draft-existing"]
    assert harness.po_repo().list() == []
    assert harness.erp.list_purchase_orders(SKU) == []
    entries = harness.ledger_entries()
    assert len(entries) == 1 and entries[0].result == "stopped"


def test_run_no_replenishment_needed_completes_without_draft(tmp_path: Path) -> None:
    """净缺口为 0 时不建草稿/采购单，run 直接 COMPLETED 并记录账本。"""
    master = FakeMasterData()
    master.sales[(SKU, AS_OF)] = Decimal("0")
    harness = Harness(tmp_path, master=master)
    try:
        service = harness.service()
        run = service.run_replenishment(
            sku=SKU,
            as_of=AS_OF,
            idempotency_key="idem-zero",
            role=Role.PLANNER,
        )

        assert run.status is RunStatus.COMPLETED
        assert harness.draft_repo().list() == []
        assert harness.po_repo().list() == []
        assert harness.erp.list_purchase_orders(SKU) == []
        entries = harness.ledger_entries()
        assert len(entries) == 1
        assert entries[0].result == "success"
        assert entries[0].object_type == "run"
        assert entries[0].policy_version == "v1"
        checkpoint = harness.run_repo().get_checkpoint(run.run_id)
        assert checkpoint is not None and checkpoint.step == "completed"
    finally:
        harness.close()


def _priced_master(unit_cost: str) -> FakeMasterData:
    """构造指定单价的假主数据：规则与唯一合规供应商报价同价。"""
    master = FakeMasterData()
    master.rules[SKU] = ReplenishmentRule(
        lead_time_days=20,
        safety_days=14,
        moq=24,
        carton_qty=24,
        unit_cost=Decimal(unit_cost),
    )
    master.suppliers[SKU] = [
        SupplierQuote(
            supplier_id="SUP-B",
            compliance="ok",
            unit_price=Decimal(unit_cost),
            lead_time_days=18,
            quality_note=None,
            moq=24,
        )
    ]
    return master


class _RaisingErp(FakeErpWriteAdapter):
    """创建采购单时抛出异常的假 ERP，用于验证失败审计与不重试。"""

    def create_purchase_order(self, request):  # type: ignore[override]
        raise RuntimeError("erp unavailable")


def _action_types(entries: list[ActionLedgerEntry]) -> list[ActionType]:
    """提取账本动作类型序列，便于断言阶段完整性。"""
    return [entry.action_type for entry in entries]


def test_run_auto_route_completes_with_erp_write_and_arrival_tracking(
    harness: Harness,
) -> None:
    """低风险 AUTO 路由：无审批链，直接写 ERP、生成到货跟踪并完成运行。"""
    service = harness.service()
    run = service.run_replenishment(
        sku=SKU,
        as_of=AS_OF,
        idempotency_key="idem-auto",
        role=Role.PLANNER,
    )

    assert run.status is RunStatus.COMPLETED
    assert run.stop_reason is None
    assert run.approval_route is ApprovalRoute.AUTO
    assert "PO-2026-0001" in run.explanation

    drafts = harness.draft_repo().list()
    assert len(drafts) == 1 and drafts[0].status is DraftStatus.PO_CREATED
    orders = harness.po_repo().list()
    assert len(orders) == 1
    po = orders[0]
    assert po.status is PurchaseOrderStatus.CONFIRMED
    assert po.po_no == "PO-2026-0001"
    assert po.order_date == AS_OF
    assert po.eta == date(2026, 4, 18)
    assert po.arrival_status is ArrivalStatus.SCHEDULED
    assert po.erp_receipt_json is not None
    assert harness.approval_repo().list() == []

    erp_orders = harness.erp.list_purchase_orders(SKU)
    assert len(erp_orders) == 1 and erp_orders[0].po_no == "PO-2026-0001"

    checkpoint = harness.run_repo().get_checkpoint(run.run_id)
    assert checkpoint is not None and checkpoint.step == "completed"
    assert "PO-2026-0001" in checkpoint.payload_json
    assert "2026-04-18" in checkpoint.payload_json

    entries = harness.ledger_entries()
    assert all(entry.result == "success" for entry in entries)
    assert all(entry.policy_version == "v1" for entry in entries)
    assert all(entry.created_at is not None for entry in entries)
    assert _action_types(entries) == [
        ActionType.READ,
        ActionType.CREATE_PURCHASE_ORDER,
        ActionType.CREATE_PURCHASE_ORDER,
        ActionType.SUBMIT_PURCHASE_ORDER,
        ActionType.PLACE_PURCHASE_ORDER,
    ]
    erp_entries = entries[2:]
    assert all(entry.idempotency_key == "idem-auto" for entry in erp_entries)
    assert all(entry.risk_level is RiskLevel.LOW for entry in erp_entries)
    assert all(entry.object_type == "purchase_order" for entry in erp_entries)
    assert all(entry.object_id == po.po_id for entry in erp_entries)


def test_run_auto_route_replay_does_not_touch_erp_or_ledger_twice(
    harness: Harness,
) -> None:
    """AUTO 运行完成后同键同载荷重放：返回原 run，不新增 ERP 写入或账本。"""
    service = harness.service()
    first = service.run_replenishment(
        sku=SKU,
        as_of=AS_OF,
        idempotency_key="idem-auto-replay",
        role=Role.PLANNER,
    )
    ledger_count = len(harness.ledger_entries())

    replay = service.run_replenishment(
        sku=SKU,
        as_of=AS_OF,
        idempotency_key="idem-auto-replay",
        role=Role.BUYER,
    )

    assert replay.run_id == first.run_id
    assert replay.status is RunStatus.COMPLETED
    assert len(harness.po_repo().list()) == 1
    assert len(harness.erp.list_purchase_orders(SKU)) == 1
    assert len(harness.ledger_entries()) == ledger_count


def test_run_medium_risk_waits_for_approval_and_resume_executes_erp(
    tmp_path: Path,
) -> None:
    """中风险 approval 路由：run 停在 PENDING_APPROVAL；批准后 resume 才写 ERP。"""
    harness = Harness(tmp_path, master=_priced_master("200"), budget=Decimal("50000"))
    try:
        service = harness.service()
        run = service.run_replenishment(
            sku=SKU,
            as_of=AS_OF,
            idempotency_key="idem-medium",
            role=Role.PLANNER,
        )

        assert run.status is RunStatus.PENDING_APPROVAL
        assert run.approval_route is ApprovalRoute.APPROVAL
        assert "待审批" in run.explanation
        drafts = harness.draft_repo().list()
        assert len(drafts) == 1 and drafts[0].status is DraftStatus.PO_CREATED
        po = harness.po_repo().list()[0]
        assert po.status is PurchaseOrderStatus.PENDING_APPROVAL
        assert po.po_no is None
        approvals = harness.approval_repo().list()
        assert len(approvals) == 1
        approval = approvals[0]
        assert approval.status is ApprovalStatus.PENDING
        assert approval.route is ApprovalRoute.APPROVAL
        assert approval.required_approvers == ("采购经理",)
        assert approval.po_id == po.po_id
        assert harness.erp.list_purchase_orders(SKU) == []
        checkpoint = harness.run_repo().get_checkpoint(run.run_id)
        assert checkpoint is not None and checkpoint.step == "pending_approval"
        assert approval.approval_id in checkpoint.payload_json
        ledger_before_resume = harness.ledger_entries()
        assert len(ledger_before_resume) == 2
        assert all(entry.result == "success" for entry in ledger_before_resume)

        # 审批未完成时 resume：保持 PENDING_APPROVAL，不写 ERP、不新增账本。
        still_pending = service.resume_run(
            run.run_id, as_of=date(2026, 4, 1), role=Role.PLANNER
        )
        assert still_pending.status is RunStatus.PENDING_APPROVAL
        assert harness.erp.list_purchase_orders(SKU) == []
        assert len(harness.ledger_entries()) == len(ledger_before_resume)
        assert harness.approval_repo().get(approval.approval_id).status is (
            ApprovalStatus.PENDING
        )

        approved = service.approve_approval(approval.approval_id, role=Role.PLANNER)
        assert approved.status is ApprovalStatus.APPROVED
        assert harness.po_repo().get(po.po_id).status is PurchaseOrderStatus.CONFIRMED

        resumed = service.resume_run(
            run.run_id, as_of=date(2026, 4, 1), role=Role.PLANNER
        )
        assert resumed.status is RunStatus.COMPLETED
        assert "PO-2026-0001" in resumed.explanation
        po_after = harness.po_repo().get(po.po_id)
        assert po_after.status is PurchaseOrderStatus.CONFIRMED
        assert po_after.po_no == "PO-2026-0001"
        assert po_after.eta == date(2026, 4, 18)
        assert po_after.arrival_status is ArrivalStatus.SCHEDULED
        assert harness.approval_repo().get(approval.approval_id).status is (
            ApprovalStatus.EXECUTED
        )
        erp_orders = harness.erp.list_purchase_orders(SKU)
        assert [order.po_no for order in erp_orders] == ["PO-2026-0001"]
        checkpoint_after = harness.run_repo().get_checkpoint(run.run_id)
        assert checkpoint_after is not None and checkpoint_after.step == "completed"
        ledger_after = harness.ledger_entries()
        assert _action_types(ledger_after) == [
            ActionType.READ,
            ActionType.CREATE_PURCHASE_ORDER,
            ActionType.CREATE_PURCHASE_ORDER,  # 审批通过
            ActionType.CREATE_PURCHASE_ORDER,  # ERP 创建
            ActionType.SUBMIT_PURCHASE_ORDER,
            ActionType.PLACE_PURCHASE_ORDER,
        ]
        assert ledger_after[2].object_type == "approval"
        assert ledger_after[2].result == "approved"
        assert ledger_after[2].approval_id == approval.approval_id
        assert all(entry.approval_id == approval.approval_id for entry in ledger_after[2:])
        assert all(entry.risk_level is RiskLevel.MEDIUM for entry in ledger_after[2:])

        # 重复 resume：已完成直接返回，不新增 ERP 或账本。
        repeat = service.resume_run(
            run.run_id, as_of=date(2026, 4, 1), role=Role.PLANNER
        )
        assert repeat.run_id == run.run_id
        assert repeat.status is RunStatus.COMPLETED
        assert len(harness.ledger_entries()) == len(ledger_after)
        assert len(harness.erp.list_purchase_orders(SKU)) == 1
    finally:
        harness.close()


def test_resume_after_eta_marks_arrival_arrived(tmp_path: Path) -> None:
    """resume 观察日不早于 ETA 时，到货状态标记为 ARRIVED。"""
    harness = Harness(tmp_path, master=_priced_master("200"), budget=Decimal("50000"))
    try:
        service = harness.service()
        run = service.run_replenishment(
            sku=SKU,
            as_of=AS_OF,
            idempotency_key="idem-arrived",
            role=Role.PLANNER,
        )
        approval = harness.approval_repo().list()[0]
        service.approve_approval(approval.approval_id, role=Role.PLANNER)
        resumed = service.resume_run(
            run.run_id, as_of=date(2026, 4, 20), role=Role.PLANNER
        )

        assert resumed.status is RunStatus.COMPLETED
        po = harness.po_repo().list()[0]
        assert po.eta == date(2026, 4, 18)
        assert po.arrival_status is ArrivalStatus.ARRIVED
        assert "arrived" in resumed.explanation
    finally:
        harness.close()


def test_resume_rejected_approval_keeps_stopped_without_erp(tmp_path: Path) -> None:
    """审批驳回：采购单 REJECTED、运行 STOPPED；resume 不写 ERP、不新增账本。"""
    harness = Harness(tmp_path, master=_priced_master("200"), budget=Decimal("50000"))
    try:
        service = harness.service()
        run = service.run_replenishment(
            sku=SKU,
            as_of=AS_OF,
            idempotency_key="idem-rejected",
            role=Role.PLANNER,
        )
        approval = harness.approval_repo().list()[0]
        rejected = service.reject_approval(approval.approval_id, role=Role.PLANNER)
        assert rejected.status is ApprovalStatus.REJECTED
        assert harness.po_repo().list()[0].status is PurchaseOrderStatus.REJECTED
        stopped = harness.run_repo().get(run.run_id)
        assert stopped.status is RunStatus.STOPPED
        assert "审批已驳回" in stopped.explanation
        ledger_count = len(harness.ledger_entries())
        checkpoint = harness.run_repo().get_checkpoint(run.run_id)
        assert checkpoint is not None and checkpoint.step == "rejected"

        resumed = service.resume_run(
            run.run_id, as_of=date(2026, 4, 1), role=Role.PLANNER
        )
        assert resumed.status is RunStatus.STOPPED
        assert harness.erp.list_purchase_orders(SKU) == []
        assert len(harness.ledger_entries()) == ledger_count
        assert harness.po_repo().list()[0].status is PurchaseOrderStatus.REJECTED
    finally:
        harness.close()


def test_resume_denies_non_planner_and_missing_run(
    harness: Harness,
) -> None:
    """resume 仅 planner 可用；买方/只读越权拒绝；缺失 run 抛 ValueError。"""
    service = harness.service()
    run = service.run_replenishment(
        sku=SKU,
        as_of=AS_OF,
        idempotency_key="idem-resume-rbac",
        role=Role.PLANNER,
    )

    for role in (Role.BUYER, Role.VIEWER):
        with pytest.raises(PermissionDenied):
            service.resume_run(run.run_id, as_of=AS_OF, role=role)

    with pytest.raises(ValueError):
        service.resume_run("run-missing", as_of=AS_OF, role=Role.PLANNER)

    # 已完成 run 的 resume 无副作用。
    ledger_count = len(harness.ledger_entries())
    replay = service.resume_run(run.run_id, as_of=AS_OF, role=Role.PLANNER)
    assert replay.run_id == run.run_id
    assert replay.status is RunStatus.COMPLETED
    assert len(harness.ledger_entries()) == ledger_count


def test_erp_rejection_marks_failed_rejected_without_retry(tmp_path: Path) -> None:
    """ERP 拒绝创建采购单：采购单 REJECTED、运行 FAILED；resume 不自动重试。"""
    erp = FakeErpWriteAdapter(supplier_ids=("SUP-A",))
    harness = Harness(tmp_path, erp=erp)
    try:
        service = harness.service()
        run = service.run_replenishment(
            sku=SKU,
            as_of=AS_OF,
            idempotency_key="idem-erp-reject",
            role=Role.PLANNER,
        )

        assert run.status is RunStatus.FAILED
        assert "rejected" in run.explanation.lower() or "拒绝" in run.explanation
        po = harness.po_repo().list()[0]
        assert po.status is PurchaseOrderStatus.REJECTED
        assert po.po_no is None
        assert harness.erp.list_purchase_orders(SKU) == []
        checkpoint = harness.run_repo().get_checkpoint(run.run_id)
        assert checkpoint is not None and checkpoint.step == "failed"
        entries = harness.ledger_entries()
        po_entries = [
            entry for entry in entries if entry.object_type == "purchase_order"
        ]
        assert len(po_entries) == 2
        assert po_entries[1].action_type is ActionType.CREATE_PURCHASE_ORDER
        assert po_entries[1].result == "rejected"
        run_entries = [entry for entry in entries if entry.object_type == "run"]
        assert run_entries[-1].result == "failed"
        ledger_count = len(entries)

        replay = service.resume_run(run.run_id, as_of=AS_OF, role=Role.PLANNER)
        assert replay.status is RunStatus.FAILED
        assert len(harness.ledger_entries()) == ledger_count
        assert len(harness.po_repo().list()) == 1
    finally:
        harness.close()


def test_erp_exception_marks_failed_without_retry(tmp_path: Path) -> None:
    """ERP 写入异常：运行 FAILED 并记录错误；resume 不重试、不新增账本。"""
    harness = Harness(tmp_path, erp=_RaisingErp())
    try:
        service = harness.service()
        run = service.run_replenishment(
            sku=SKU,
            as_of=AS_OF,
            idempotency_key="idem-erp-error",
            role=Role.PLANNER,
        )

        assert run.status is RunStatus.FAILED
        assert "erp unavailable" in run.explanation
        po = harness.po_repo().list()[0]
        assert po.status is PurchaseOrderStatus.FAILED
        assert po.po_no is None
        checkpoint = harness.run_repo().get_checkpoint(run.run_id)
        assert checkpoint is not None and checkpoint.step == "failed"
        entries = harness.ledger_entries()
        assert [entry.result for entry in entries].count("failed") >= 1
        assert entries[-1].object_type == "run"
        assert entries[-1].result == "failed"
        ledger_count = len(entries)

        replay = service.resume_run(run.run_id, as_of=AS_OF, role=Role.PLANNER)
        assert replay.status is RunStatus.FAILED
        assert len(harness.ledger_entries()) == ledger_count
    finally:
        harness.close()


def test_high_risk_multi_approval_chain_runs_after_approval(tmp_path: Path) -> None:
    """高风险 multi_approval 路由：required_approvers 三人会签；批准后 resume 写入 ERP。"""
    harness = Harness(
        tmp_path, master=_priced_master("10000"), budget=Decimal("1000000")
    )
    try:
        service = harness.service()
        run = service.run_replenishment(
            sku=SKU,
            as_of=AS_OF,
            idempotency_key="idem-high",
            role=Role.PLANNER,
        )

        assert run.status is RunStatus.PENDING_APPROVAL
        assert run.approval_route is ApprovalRoute.MULTI_APPROVAL
        approvals = harness.approval_repo().list()
        assert len(approvals) == 1
        approval = approvals[0]
        assert approval.route is ApprovalRoute.MULTI_APPROVAL
        assert approval.required_approvers == ("采购经理", "财务", "负责人")
        assert approval.status is ApprovalStatus.PENDING

        service.approve_approval(approval.approval_id, role=Role.PLANNER)
        resumed = service.resume_run(
            run.run_id, as_of=date(2026, 4, 1), role=Role.PLANNER
        )
        assert resumed.status is RunStatus.COMPLETED
        po = harness.po_repo().list()[0]
        assert po.status is PurchaseOrderStatus.CONFIRMED
        assert po.po_no == "PO-2026-0001"
        assert harness.approval_repo().get(approval.approval_id).status is (
            ApprovalStatus.EXECUTED
        )
        ledger_entries = [
            entry
            for entry in harness.ledger_entries()
            if entry.object_type == "purchase_order"
        ]
        assert ledger_entries[0].risk_level is RiskLevel.HIGH
        assert all(entry.approval_id == approval.approval_id for entry in ledger_entries)
    finally:
        harness.close()
