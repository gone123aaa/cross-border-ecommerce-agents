"""平台控制面判定规则：风险分级、三级自治矩阵与管理员判定。"""

from __future__ import annotations

from decimal import Decimal

from contexts.platform_control.domain.models import (
    ActionKind,
    AutonomyLevel,
    ControlAction,
    PolicyDecision,
    PolicyEvaluation,
    PolicyThresholds,
    RiskLevel,
)

ADMIN_ROLE = "planner"

_REQUIRED_APPROVERS: dict[PolicyDecision, tuple[str, ...]] = {
    PolicyDecision.AUTO: (),
    PolicyDecision.APPROVAL: ("采购经理",),
    PolicyDecision.MULTI_APPROVAL: ("采购经理", "财务", "负责人"),
    PolicyDecision.DENY: (),
}

_WRITE_AUTONOMY_MATRIX: dict[AutonomyLevel, dict[RiskLevel, PolicyDecision]] = {
    AutonomyLevel.ASSISTED: {
        RiskLevel.LOW: PolicyDecision.DENY,
        RiskLevel.MEDIUM: PolicyDecision.DENY,
        RiskLevel.HIGH: PolicyDecision.DENY,
    },
    AutonomyLevel.SEMI_AUTO: {
        RiskLevel.LOW: PolicyDecision.APPROVAL,
        RiskLevel.MEDIUM: PolicyDecision.APPROVAL,
        RiskLevel.HIGH: PolicyDecision.MULTI_APPROVAL,
    },
    AutonomyLevel.AUTO: {
        RiskLevel.LOW: PolicyDecision.AUTO,
        RiskLevel.MEDIUM: PolicyDecision.APPROVAL,
        RiskLevel.HIGH: PolicyDecision.MULTI_APPROVAL,
    },
}


def classify_risk(amount: Decimal, thresholds: PolicyThresholds | None = None) -> RiskLevel:
    """按金额档位划分风险等级。

    Args:
        amount: 非负有限金额。
        thresholds: 生效策略阈值，缺省为默认 v1 阈值。
    Returns:
        LOW / MEDIUM / HIGH。
    Raises:
        ValueError: 金额为负或非有限数值。
    """
    if not isinstance(amount, Decimal) or not amount.is_finite() or amount < 0:
        raise ValueError("amount must be a non-negative finite Decimal")
    active = thresholds or PolicyThresholds()
    if amount < active.auto_limit:
        return RiskLevel.LOW
    if amount <= active.approval_limit:
        return RiskLevel.MEDIUM
    return RiskLevel.HIGH


def evaluate_action(
    action: ControlAction, risk_level: RiskLevel, autonomy: AutonomyLevel
) -> PolicyEvaluation:
    """按动作性质 + 风险等级 + 自治档做策略判定（沿用供应链口径）。

    只读动作始终 auto；付款动作始终 deny；写操作按自治矩阵判定。

    Args:
        action: 动作目录项。
        risk_level: 风险等级。
        autonomy: 生效自治档。
    Returns:
        判定结果与所需审批人。
    """
    if action.kind is ActionKind.READ:
        decision = PolicyDecision.AUTO
    elif action.kind is ActionKind.PAYMENT:
        decision = PolicyDecision.DENY
    else:
        decision = _WRITE_AUTONOMY_MATRIX[autonomy][risk_level]
    return PolicyEvaluation(decision=decision, required_approvers=_REQUIRED_APPROVERS[decision])


def is_platform_admin(role: str) -> bool:
    """平台控制台仅管理员（planner）可访问。"""
    return role == ADMIN_ROLE
