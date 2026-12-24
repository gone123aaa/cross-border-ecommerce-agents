"""阶段 4.1 第 4 步：采购订单创建约束、审批状态机与到货跟踪领域测试（ACC-014）。"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from contexts.supply_chain.domain.models import (
    Approval,
    ApprovalRoute,
    ApprovalStatus,
    ArrivalStatus,
    IllegalTransitionError,
    PermissionDenied,
    PurchaseOrderStatus,
    Role,
)
from contexts.supply_chain.domain.rules import (
    compute_arrival_tracking,
    create_purchase_order,
    purchase_order_status_from_approval,
    purchase_order_status_from_erp,
    transition_approval,
)


def _make_po(**overrides):
    """构造一张合法采购订单，支持字段覆盖。"""
    kwargs = {
        "po_id": "po-1",
        "sku": "TEE-RD-S",
        "supplier_id": "SUP-B",
        "quantity": 240,
        "unit_cost": Decimal("20"),
        "approval_route": ApprovalRoute.APPROVAL,
        "policy_version": "v1",
        "idempotency_key": "key-1",
        "order_date": date(2026, 4, 1),
    }
    kwargs.update(overrides)
    return create_purchase_order(**kwargs)


def _make_approval(status=ApprovalStatus.PENDING, route=ApprovalRoute.APPROVAL):
    """构造一张指定状态的审批单。"""
    return Approval(
        approval_id="ap-1",
        po_id="po-1",
        route=route,
        policy_version="v1",
        status=status,
        required_approvers=("采购经理",),
    )


def test_create_purchase_order_defaults():
    """创建 PO：状态 pending_approval、不可撤销、货值=数量×单价、尚无 ERP PO 号。"""
    po = _make_po()

    assert po.cargo_value == Decimal("4800")
    assert po.currency == "CNY"
    assert po.status is PurchaseOrderStatus.PENDING_APPROVAL
    assert po.reversible is False
    assert po.po_no is None
    assert po.approval_route is ApprovalRoute.APPROVAL
    assert po.policy_version == "v1"


@pytest.mark.parametrize("quantity", [0, -1, -240])
def test_create_purchase_order_rejects_non_positive_quantity(quantity):
    """采购数量非法（≤0）→ 拒绝。"""
    with pytest.raises(ValueError):
        _make_po(quantity=quantity)


def test_create_purchase_order_rejects_negative_unit_cost():
    """单价为负 → 拒绝。"""
    with pytest.raises(ValueError):
        _make_po(unit_cost=Decimal("-0.01"))


@pytest.mark.parametrize(
    "overrides",
    [
        {"sku": "  "},
        {"supplier_id": ""},
        {"policy_version": ""},
        {"idempotency_key": "   "},
        {"po_id": ""},
    ],
)
def test_create_purchase_order_requires_control_plane_fields(overrides):
    """创建 PO 必须带控制面路由信息：SKU、供应商、策略版本、幂等键、PO ID 非空。"""
    with pytest.raises(ValueError):
        _make_po(**overrides)


def test_purchase_order_cannot_be_made_reversible():
    """采购单为不可撤销动作，尝试改为可撤销被拒绝。"""
    po = _make_po()
    with pytest.raises(ValueError):
        replace(po, reversible=True)


def test_purchase_order_zero_unit_cost_allowed():
    """单价为 0 属于合法边界（仅负数非法）。"""
    po = _make_po(unit_cost=Decimal("0"))
    assert po.cargo_value == Decimal("0")


@pytest.mark.parametrize(
    ("approval_status", "po_status"),
    [
        (ApprovalStatus.DRAFT, PurchaseOrderStatus.PENDING_APPROVAL),
        (ApprovalStatus.PENDING, PurchaseOrderStatus.PENDING_APPROVAL),
        (ApprovalStatus.APPROVED, PurchaseOrderStatus.CONFIRMED),
        (ApprovalStatus.EXECUTED, PurchaseOrderStatus.CONFIRMED),
        (ApprovalStatus.REJECTED, PurchaseOrderStatus.REJECTED),
    ],
)
def test_po_status_from_approval(approval_status, po_status):
    """审批状态 → 采购单状态映射（FR-029）。"""
    assert purchase_order_status_from_approval(approval_status) is po_status


@pytest.mark.parametrize(
    ("erp_status", "po_status"),
    [
        ("confirmed", PurchaseOrderStatus.CONFIRMED),
        ("rejected", PurchaseOrderStatus.REJECTED),
        ("failed", PurchaseOrderStatus.FAILED),
        ("timeout", PurchaseOrderStatus.FAILED),
    ],
)
def test_po_status_from_erp_receipt(erp_status, po_status):
    """ERP 回执状态 → 采购单状态：confirmed/rejected 对应映射，其余失败。"""
    assert purchase_order_status_from_erp(erp_status) is po_status


def test_acc014_approval_happy_path():
    """ACC-014：DRAFT → PENDING → APPROVED → EXECUTED 全链路流转。"""
    approval = _make_approval(status=ApprovalStatus.DRAFT)

    pending = transition_approval(approval, ApprovalStatus.PENDING, actor_role=Role.PLANNER)
    assert pending.status is ApprovalStatus.PENDING

    approved = transition_approval(pending, ApprovalStatus.APPROVED, actor_role=Role.PLANNER)
    assert approved.status is ApprovalStatus.APPROVED
    assert approved.decided_by == Role.PLANNER.value
    assert approved.decided_by is not None

    executed = transition_approval(approved, ApprovalStatus.EXECUTED, actor_role=Role.PLANNER)
    assert executed.status is ApprovalStatus.EXECUTED

    assert purchase_order_status_from_approval(executed.status) is PurchaseOrderStatus.CONFIRMED


@pytest.mark.parametrize(
    "from_status", [ApprovalStatus.DRAFT, ApprovalStatus.PENDING, ApprovalStatus.APPROVED]
)
def test_reject_allowed_at_each_active_stage(from_status):
    """任一非终态环节均可 REJECTED。"""
    approval = _make_approval(status=from_status)
    rejected = transition_approval(approval, ApprovalStatus.REJECTED, actor_role=Role.PLANNER)
    assert rejected.status is ApprovalStatus.REJECTED


@pytest.mark.parametrize(
    ("from_status", "target"),
    [
        # 跳步
        (ApprovalStatus.DRAFT, ApprovalStatus.APPROVED),
        (ApprovalStatus.DRAFT, ApprovalStatus.EXECUTED),
        (ApprovalStatus.PENDING, ApprovalStatus.EXECUTED),
        # 回退
        (ApprovalStatus.PENDING, ApprovalStatus.DRAFT),
        (ApprovalStatus.APPROVED, ApprovalStatus.PENDING),
        (ApprovalStatus.APPROVED, ApprovalStatus.DRAFT),
        # 终态不可再流转
        (ApprovalStatus.REJECTED, ApprovalStatus.PENDING),
        (ApprovalStatus.REJECTED, ApprovalStatus.APPROVED),
        (ApprovalStatus.REJECTED, ApprovalStatus.EXECUTED),
        (ApprovalStatus.EXECUTED, ApprovalStatus.PENDING),
        (ApprovalStatus.EXECUTED, ApprovalStatus.REJECTED),
    ],
)
def test_illegal_transitions_raise(from_status, target):
    """非法状态迁移（未批准即执行、跳步、回退、终态流转）抛 IllegalTransitionError。"""
    approval = _make_approval(status=from_status)
    with pytest.raises(IllegalTransitionError) as exc_info:
        transition_approval(approval, target, actor_role=Role.PLANNER)
    assert exc_info.value.from_status is from_status
    assert exc_info.value.to_status is target


def test_self_transition_illegal():
    """同状态迁移视为非法。"""
    approval = _make_approval(status=ApprovalStatus.PENDING)
    with pytest.raises(IllegalTransitionError):
        transition_approval(approval, ApprovalStatus.PENDING, actor_role=Role.PLANNER)


@pytest.mark.parametrize(
    ("from_status", "target", "role"),
    [
        # 提交：buyer 有 run 权限，但 viewer 无
        (ApprovalStatus.DRAFT, ApprovalStatus.PENDING, Role.VIEWER),
        # 批准 / 驳回：仅 planner
        (ApprovalStatus.PENDING, ApprovalStatus.APPROVED, Role.BUYER),
        (ApprovalStatus.PENDING, ApprovalStatus.APPROVED, Role.VIEWER),
        (ApprovalStatus.PENDING, ApprovalStatus.REJECTED, Role.BUYER),
        (ApprovalStatus.PENDING, ApprovalStatus.REJECTED, Role.VIEWER),
        # 执行（ERP 写入续跑）：仅 planner（resume）
        (ApprovalStatus.APPROVED, ApprovalStatus.EXECUTED, Role.BUYER),
        (ApprovalStatus.APPROVED, ApprovalStatus.EXECUTED, Role.VIEWER),
    ],
)
def test_unauthorized_actor_raises_permission_denied(from_status, target, role):
    """越权操作抛 PermissionDenied（ACC-017）。"""
    approval = _make_approval(status=from_status)
    with pytest.raises(PermissionDenied):
        transition_approval(approval, target, actor_role=role)


def test_buyer_can_submit_draft_to_pending():
    """buyer 拥有 run 权限，可提交 DRAFT → PENDING。"""
    approval = _make_approval(status=ApprovalStatus.DRAFT)
    pending = transition_approval(approval, ApprovalStatus.PENDING, actor_role=Role.BUYER)
    assert pending.status is ApprovalStatus.PENDING


def test_rejected_records_decided_by():
    """驳回记录决定人。"""
    approval = _make_approval(status=ApprovalStatus.PENDING)
    rejected = transition_approval(approval, ApprovalStatus.REJECTED, actor_role=Role.PLANNER)
    assert rejected.decided_by == Role.PLANNER.value


def test_arrival_tracking_scheduled_before_eta():
    """到货跟踪：观察日早于 ETA → scheduled；ETA = 下单日 + 供应商交期。"""
    tracking = compute_arrival_tracking(
        order_date=date(2026, 4, 1), supplier_lead_time_days=5, as_of=date(2026, 4, 4)
    )
    assert tracking.eta == date(2026, 4, 6)
    assert tracking.status is ArrivalStatus.SCHEDULED


@pytest.mark.parametrize("as_of", [date(2026, 4, 6), date(2026, 4, 10)])
def test_arrival_tracking_arrived_on_or_after_eta(as_of):
    """观察日等于或晚于 ETA → arrived。"""
    tracking = compute_arrival_tracking(
        order_date=date(2026, 4, 1), supplier_lead_time_days=5, as_of=as_of
    )
    assert tracking.eta == date(2026, 4, 6)
    assert tracking.status is ArrivalStatus.ARRIVED


def test_arrival_tracking_zero_lead():
    """交期为 0：ETA 即下单日，当日观察即 arrived。"""
    tracking = compute_arrival_tracking(
        order_date=date(2026, 4, 1), supplier_lead_time_days=0, as_of=date(2026, 4, 1)
    )
    assert tracking.eta == date(2026, 4, 1)
    assert tracking.status is ArrivalStatus.ARRIVED


def test_arrival_tracking_negative_lead_raises():
    """交期为负 → ValueError。"""
    with pytest.raises(ValueError):
        compute_arrival_tracking(
            order_date=date(2026, 4, 1), supplier_lead_time_days=-1, as_of=date(2026, 4, 1)
        )
