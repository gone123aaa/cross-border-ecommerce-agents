"""采购执行与审批流转集成测试：草稿转采购单、幂等、审批状态机与 RBAC（FR-027~032/036）。"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from contexts.supply_chain.domain.models import (
    ActionType,
    ApprovalStatus,
    Draft,
    DraftStatus,
    IllegalTransitionError,
    PermissionDenied,
    PurchaseOrderStatus,
    RiskLevel,
    Role,
)
from tests.integration.orchestration_support import Harness


@pytest.fixture
def harness(tmp_path: Path) -> Iterator[Harness]:
    item = Harness(tmp_path)
    try:
        yield item
    finally:
        item.close()


def _save_draft(
    harness: Harness,
    *,
    draft_id: str = "draft-1",
    quantity: int = 100,
    unit_cost: Decimal = Decimal("200"),
    idempotency_key: str = "idem-draft-1",
    status: DraftStatus = DraftStatus.DRAFT,
) -> Draft:
    """写入一张未关联运行的草稿，用于单独验证采购执行用例。"""
    draft = Draft(
        draft_id=draft_id,
        sku="TEE-RD-S",
        supplier_id="SUP-B",
        quantity=quantity,
        unit_cost=unit_cost,
        cargo_value=unit_cost * quantity,
        currency="CNY",
        status=status,
        idempotency_key=idempotency_key,
        created_by="planner",
        run_id=None,
    )
    return harness.draft_repo().save(draft)


def test_create_po_from_draft_medium_risk_creates_pending_approval(
    harness: Harness,
) -> None:
    """中等风险草稿由 buyer 生成采购单：创建待审批采购单与审批单并记完整账本。"""
    draft = _save_draft(harness)
    service = harness.service()

    po = service.create_purchase_order_from_draft(
        draft.draft_id,
        role=Role.BUYER,
        order_date=date(2026, 3, 31),
    )

    assert po.po_id.startswith("po-")
    assert po.sku == "TEE-RD-S"
    assert po.supplier_id == "SUP-B"
    assert po.quantity == 100
    assert po.cargo_value == Decimal("20000.00")
    assert po.status is PurchaseOrderStatus.PENDING_APPROVAL
    assert po.reversible is False
    assert po.po_no is None
    assert po.draft_id == draft.draft_id
    assert po.idempotency_key == "idem-draft-1"
    assert po.policy_version == "v1"
    assert po.approval_route.value == "approval"
    assert po.order_date == date(2026, 3, 31)

    saved_draft = harness.draft_repo().get(draft.draft_id)
    assert saved_draft is not None and saved_draft.status is DraftStatus.PO_CREATED

    approvals = harness.approval_repo().find_by_po(po.po_id)
    assert len(approvals) == 1
    approval = approvals[0]
    assert approval.status is ApprovalStatus.PENDING
    assert approval.route.value == "approval"
    assert approval.policy_version == "v1"
    assert approval.required_approvers == ("采购经理",)
    assert approval.decided_by is None

    entries = harness.ledger_entries()
    assert len(entries) == 1
    entry = entries[0]
    assert entry.action_type is ActionType.CREATE_PURCHASE_ORDER
    assert entry.object_type == "purchase_order"
    assert entry.object_id == po.po_id
    assert entry.result == "success"
    assert entry.risk_level is RiskLevel.MEDIUM
    assert entry.approval_id == approval.approval_id
    assert entry.idempotency_key == "idem-draft-1"
    assert entry.policy_version == "v1"
    assert entry.created_at is not None
    assert draft.draft_id in (entry.detail_json or "")


def test_create_po_from_draft_is_idempotent_for_same_draft(harness: Harness) -> None:
    """对同一草稿重复生成采购单返回原采购单，不新增 PO/审批/账本。"""
    draft = _save_draft(harness)
    service = harness.service()

    first = service.create_purchase_order_from_draft(
        draft.draft_id, role=Role.PLANNER, order_date=date(2026, 3, 31)
    )
    ledger_count = len(harness.ledger_entries())

    second = service.create_purchase_order_from_draft(
        draft.draft_id, role=Role.PLANNER, order_date=date(2026, 3, 31)
    )

    assert second.po_id == first.po_id
    assert len(harness.po_repo().list()) == 1
    assert len(harness.approval_repo().list()) == 1
    assert len(harness.ledger_entries()) == ledger_count


def test_create_po_from_draft_auto_route_has_no_approval(harness: Harness) -> None:
    """低风险草稿在自治档下路由 auto：只建采购单，不生成人工审批单。"""
    draft = _save_draft(
        harness,
        draft_id="draft-low",
        quantity=72,
        unit_cost=Decimal("39"),
        idempotency_key="idem-low",
    )
    service = harness.service()

    po = service.create_purchase_order_from_draft(
        draft.draft_id, role=Role.PLANNER, order_date=date(2026, 3, 31)
    )

    assert po.approval_route.value == "auto"
    assert po.cargo_value == Decimal("2808")
    assert harness.approval_repo().find_by_po(po.po_id) == []
    entry = harness.ledger_entries()[0]
    assert entry.risk_level is RiskLevel.LOW
    assert entry.approval_id is None


def test_create_po_from_draft_high_risk_requires_multi_approval_chain(
    harness: Harness,
) -> None:
    """高风险草稿路由 multi_approval，审批链为采购经理+财务+负责人。"""
    draft = _save_draft(
        harness,
        draft_id="draft-high",
        quantity=100,
        unit_cost=Decimal("6000"),
        idempotency_key="idem-high",
    )
    service = harness.service()

    po = service.create_purchase_order_from_draft(
        draft.draft_id, role=Role.PLANNER, order_date=date(2026, 3, 31)
    )

    assert po.approval_route.value == "multi_approval"
    assert po.cargo_value == Decimal("600000.00")
    approvals = harness.approval_repo().find_by_po(po.po_id)
    assert len(approvals) == 1
    assert approvals[0].required_approvers == ("采购经理", "财务", "负责人")
    assert approvals[0].status is ApprovalStatus.PENDING
    entry = harness.ledger_entries()[0]
    assert entry.risk_level is RiskLevel.HIGH
    assert entry.approval_id == approvals[0].approval_id


def test_create_po_from_draft_denies_viewer_and_missing_draft(
    harness: Harness,
) -> None:
    """viewer 生成采购单被 RBAC 拒绝；草稿不存在抛 ValueError；均无副作用。"""
    draft = _save_draft(harness)
    service = harness.service()

    with pytest.raises(PermissionDenied):
        service.create_purchase_order_from_draft(
            draft.draft_id, role=Role.VIEWER, order_date=date(2026, 3, 31)
        )
    assert harness.po_repo().list() == []
    assert harness.approval_repo().list() == []
    assert harness.ledger_entries() == []
    assert harness.draft_repo().get(draft.draft_id).status is DraftStatus.DRAFT

    with pytest.raises(ValueError):
        service.create_purchase_order_from_draft(
            "missing-draft", role=Role.PLANNER, order_date=date(2026, 3, 31)
        )


def test_approve_pending_approval_by_planner_updates_states_and_ledger(
    harness: Harness,
) -> None:
    """planner 批准：审批 APPROVED、采购单 CONFIRMED、账本留痕；重复批准非法。"""
    draft = _save_draft(harness)
    service = harness.service()
    po = service.create_purchase_order_from_draft(
        draft.draft_id, role=Role.PLANNER, order_date=date(2026, 3, 31)
    )
    approval = harness.approval_repo().find_by_po(po.po_id)[0]
    ledger_before = len(harness.ledger_entries())

    approved = service.approve_approval(approval.approval_id, role=Role.PLANNER)

    assert approved.status is ApprovalStatus.APPROVED
    assert approved.decided_by == "planner"
    assert approved.decided_at is not None
    saved_po = harness.po_repo().get(po.po_id)
    assert saved_po is not None and saved_po.status is PurchaseOrderStatus.CONFIRMED

    entries = harness.ledger_entries()
    assert len(entries) == ledger_before + 1
    entry = entries[-1]
    assert entry.object_type == "approval"
    assert entry.object_id == approval.approval_id
    assert entry.result == "approved"
    assert entry.approval_id == approval.approval_id
    assert entry.risk_level is RiskLevel.MEDIUM
    assert entry.idempotency_key == "idem-draft-1"
    assert entry.policy_version == "v1"

    with pytest.raises(IllegalTransitionError):
        service.approve_approval(approval.approval_id, role=Role.PLANNER)
    assert len(harness.ledger_entries()) == ledger_before + 1


def test_approve_and_reject_deny_non_planner_roles(harness: Harness) -> None:
    """buyer/viewer 批准或驳回均抛 PermissionDenied，状态与账本不变。"""
    draft = _save_draft(harness)
    service = harness.service()
    po = service.create_purchase_order_from_draft(
        draft.draft_id, role=Role.PLANNER, order_date=date(2026, 3, 31)
    )
    approval = harness.approval_repo().find_by_po(po.po_id)[0]
    ledger_before = len(harness.ledger_entries())

    for role in (Role.BUYER, Role.VIEWER):
        with pytest.raises(PermissionDenied):
            service.approve_approval(approval.approval_id, role=role)
        with pytest.raises(PermissionDenied):
            service.reject_approval(approval.approval_id, role=role)

    saved_approval = harness.approval_repo().get(approval.approval_id)
    assert saved_approval is not None and saved_approval.status is ApprovalStatus.PENDING
    saved_po = harness.po_repo().get(po.po_id)
    assert saved_po is not None and saved_po.status is PurchaseOrderStatus.PENDING_APPROVAL
    assert len(harness.ledger_entries()) == ledger_before


def test_reject_pending_approval_updates_states_and_is_not_repeatable(
    harness: Harness,
) -> None:
    """planner 驳回：审批 REJECTED、采购单 REJECTED、账本留痕；重复驳回非法。"""
    draft = _save_draft(harness)
    service = harness.service()
    po = service.create_purchase_order_from_draft(
        draft.draft_id, role=Role.PLANNER, order_date=date(2026, 3, 31)
    )
    approval = harness.approval_repo().find_by_po(po.po_id)[0]
    ledger_before = len(harness.ledger_entries())

    rejected = service.reject_approval(approval.approval_id, role=Role.PLANNER)

    assert rejected.status is ApprovalStatus.REJECTED
    assert rejected.decided_by == "planner"
    assert rejected.decided_at is not None
    saved_po = harness.po_repo().get(po.po_id)
    assert saved_po is not None and saved_po.status is PurchaseOrderStatus.REJECTED
    entries = harness.ledger_entries()
    assert len(entries) == ledger_before + 1
    assert entries[-1].result == "rejected"
    assert entries[-1].approval_id == approval.approval_id

    with pytest.raises(IllegalTransitionError):
        service.reject_approval(approval.approval_id, role=Role.PLANNER)
    assert len(harness.ledger_entries()) == ledger_before + 1


def test_approve_missing_approval_raises_value_error(harness: Harness) -> None:
    """审批单不存在时抛 ValueError。"""
    service = harness.service()
    with pytest.raises(ValueError):
        service.approve_approval("missing-approval", role=Role.PLANNER)
    with pytest.raises(ValueError):
        service.reject_approval("missing-approval", role=Role.PLANNER)
