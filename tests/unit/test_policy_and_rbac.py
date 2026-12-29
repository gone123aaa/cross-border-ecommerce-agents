"""阶段 4.1 第 3 步：风险分级、审批路由、自治矩阵与 RBAC 领域测试（ACC-017）。"""

from decimal import Decimal

import pytest

from contexts.supply_chain.domain.models import (
    ActionType,
    ApprovalRoute,
    AutonomyLevel,
    Permission,
    PermissionDenied,
    PolicyDecision,
    RiskLevel,
    Role,
)
from contexts.supply_chain.domain.rules import (
    approval_route_for_risk,
    check_permission,
    classify_risk,
    evaluate_policy,
    has_permission,
)

WRITE_ACTIONS = [
    ActionType.CREATE_PURCHASE_ORDER,
    ActionType.SUBMIT_PURCHASE_ORDER,
    ActionType.PLACE_PURCHASE_ORDER,
]


def test_approval_route_follows_risk_level():
    """风险等级 → 审批路由映射：低→auto，中→approval，高→multi_approval。"""
    assert approval_route_for_risk(RiskLevel.LOW) is ApprovalRoute.AUTO
    assert approval_route_for_risk(RiskLevel.MEDIUM) is ApprovalRoute.APPROVAL
    assert approval_route_for_risk(RiskLevel.HIGH) is ApprovalRoute.MULTI_APPROVAL


@pytest.mark.parametrize(
    ("autonomy", "risk", "expected"),
    [
        # 辅助（只读）档：写操作一律 deny
        (AutonomyLevel.ASSISTED, RiskLevel.LOW, PolicyDecision.DENY),
        (AutonomyLevel.ASSISTED, RiskLevel.MEDIUM, PolicyDecision.DENY),
        (AutonomyLevel.ASSISTED, RiskLevel.HIGH, PolicyDecision.DENY),
        # 半自动档
        (AutonomyLevel.SEMI_AUTO, RiskLevel.LOW, PolicyDecision.APPROVAL),
        (AutonomyLevel.SEMI_AUTO, RiskLevel.MEDIUM, PolicyDecision.APPROVAL),
        (AutonomyLevel.SEMI_AUTO, RiskLevel.HIGH, PolicyDecision.MULTI_APPROVAL),
        # 自治档
        (AutonomyLevel.AUTO, RiskLevel.LOW, PolicyDecision.AUTO),
        (AutonomyLevel.AUTO, RiskLevel.MEDIUM, PolicyDecision.APPROVAL),
        (AutonomyLevel.AUTO, RiskLevel.HIGH, PolicyDecision.MULTI_APPROVAL),
    ],
)
def test_autonomy_matrix_for_write_actions(autonomy, risk, expected):
    """自治档 × 风险等级矩阵对写操作生效（规格 9.2.6）。"""
    for action in WRITE_ACTIONS:
        evaluation = evaluate_policy(action, risk, autonomy)
        assert evaluation.decision is expected


@pytest.mark.parametrize("autonomy", list(AutonomyLevel))
@pytest.mark.parametrize("risk", list(RiskLevel))
def test_payment_is_always_denied(autonomy, risk):
    """付款动作始终 deny（安全底线），不受自治档与风险等级影响。"""
    evaluation = evaluate_policy(ActionType.PAYMENT, risk, autonomy)
    assert evaluation.decision is PolicyDecision.DENY
    assert evaluation.required_approvers == ()


@pytest.mark.parametrize("autonomy", list(AutonomyLevel))
@pytest.mark.parametrize("risk", list(RiskLevel))
def test_read_is_always_auto(autonomy, risk):
    """只读动作始终 auto。"""
    evaluation = evaluate_policy(ActionType.READ, risk, autonomy)
    assert evaluation.decision is PolicyDecision.AUTO
    assert evaluation.required_approvers == ()


@pytest.mark.parametrize(
    ("autonomy", "risk", "approvers"),
    [
        (AutonomyLevel.AUTO, RiskLevel.LOW, ()),
        (AutonomyLevel.AUTO, RiskLevel.MEDIUM, ("采购经理",)),
        (AutonomyLevel.AUTO, RiskLevel.HIGH, ("采购经理", "财务", "负责人")),
        (AutonomyLevel.SEMI_AUTO, RiskLevel.LOW, ("采购经理",)),
        (AutonomyLevel.SEMI_AUTO, RiskLevel.HIGH, ("采购经理", "财务", "负责人")),
    ],
)
def test_required_approvers_by_decision(autonomy, risk, approvers):
    """策略判定附带所需审批人：approval→采购经理，multi_approval→采购经理+财务+负责人。"""
    evaluation = evaluate_policy(ActionType.CREATE_PURCHASE_ORDER, risk, autonomy)
    assert evaluation.required_approvers == approvers


@pytest.mark.parametrize(
    ("role", "permission", "allowed"),
    [
        # viewer：只读
        (Role.VIEWER, Permission.READ, True),
        (Role.VIEWER, Permission.RUN, False),
        (Role.VIEWER, Permission.RESUME, False),
        (Role.VIEWER, Permission.APPROVE, False),
        (Role.VIEWER, Permission.REJECT, False),
        (Role.VIEWER, Permission.ROLLBACK_POLICY, False),
        (Role.VIEWER, Permission.RESET_DEMO_DATA, False),
        # buyer：只读 + run
        (Role.BUYER, Permission.READ, True),
        (Role.BUYER, Permission.RUN, True),
        (Role.BUYER, Permission.RESUME, False),
        (Role.BUYER, Permission.APPROVE, False),
        (Role.BUYER, Permission.REJECT, False),
        (Role.BUYER, Permission.ROLLBACK_POLICY, False),
        (Role.BUYER, Permission.RESET_DEMO_DATA, False),
        # planner：全部
        (Role.PLANNER, Permission.READ, True),
        (Role.PLANNER, Permission.RUN, True),
        (Role.PLANNER, Permission.RESUME, True),
        (Role.PLANNER, Permission.APPROVE, True),
        (Role.PLANNER, Permission.REJECT, True),
        (Role.PLANNER, Permission.ROLLBACK_POLICY, True),
        (Role.PLANNER, Permission.RESET_DEMO_DATA, True),
        # finance：利润与对账专属角色，供应链模块无任何权限
        (Role.FINANCE, Permission.READ, False),
        (Role.FINANCE, Permission.RUN, False),
        (Role.FINANCE, Permission.RESUME, False),
        (Role.FINANCE, Permission.APPROVE, False),
        (Role.FINANCE, Permission.REJECT, False),
        (Role.FINANCE, Permission.ROLLBACK_POLICY, False),
        (Role.FINANCE, Permission.RESET_DEMO_DATA, False),
    ],
)
def test_rbac_permission_matrix(role, permission, allowed):
    """角色 × 操作权限矩阵（FR-036）。"""
    assert has_permission(role, permission) is allowed


def test_acc017_buyer_run_allowed_but_viewer_denied():
    """ACC-017：buyer 可 run；viewer 运行被拒并抛 PermissionDenied。"""
    check_permission(Role.BUYER, Permission.RUN)
    with pytest.raises(PermissionDenied) as exc_info:
        check_permission(Role.VIEWER, Permission.RUN)
    assert exc_info.value.role is Role.VIEWER
    assert exc_info.value.permission is Permission.RUN


def test_acc017_buyer_cannot_resume_or_approve():
    """ACC-017：buyer 越权 resume / approve 抛 PermissionDenied，且属于 DomainError。"""
    for permission in (Permission.RESUME, Permission.APPROVE, Permission.REJECT):
        with pytest.raises(PermissionDenied) as exc_info:
            check_permission(Role.BUYER, permission)
        assert exc_info.value.permission is permission


def test_reset_demo_data_permission_only_planner():
    """供应链演示数据重置仅 planner 可执行，其他角色均抛 PermissionDenied。"""
    check_permission(Role.PLANNER, Permission.RESET_DEMO_DATA)
    for role in (Role.BUYER, Role.VIEWER, Role.FINANCE):
        with pytest.raises(PermissionDenied) as exc_info:
            check_permission(role, Permission.RESET_DEMO_DATA)
        assert exc_info.value.permission is Permission.RESET_DEMO_DATA


def test_classify_risk_boundaries():
    """金额档位边界：<1 万 low，1 万–50 万 medium（含两端），>50 万 high。"""
    assert classify_risk(Decimal("9999.99")) is RiskLevel.LOW
    assert classify_risk(Decimal("10000")) is RiskLevel.MEDIUM
    assert classify_risk(Decimal("500000")) is RiskLevel.MEDIUM
    assert classify_risk(Decimal("500000.01")) is RiskLevel.HIGH
