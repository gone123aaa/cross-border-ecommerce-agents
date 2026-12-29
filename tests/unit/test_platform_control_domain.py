"""平台控制面领域层测试：模块注册表、风险分级、自治矩阵与管理员判定。"""

from decimal import Decimal

import pytest

from contexts.platform_control.domain.errors import UnknownActionError, UnknownModuleError
from contexts.platform_control.domain.models import (
    ActionKind,
    AutonomyLevel,
    ControlAction,
    ModuleStatus,
    PolicyDecision,
    PolicyThresholds,
    RiskLevel,
)
from contexts.platform_control.domain.registry import list_modules, require_action, require_module
from contexts.platform_control.domain.rules import (
    classify_risk,
    evaluate_action,
    is_platform_admin,
)


def test_registry_only_registers_supply_chain_module():
    """注册表只登记参与控制面的供应链计划，其他模块不在控制面中。"""
    mods = list_modules()
    assert [m.key for m in mods] == ["supply_chain"]
    assert mods[0].status is ModuleStatus.ONLINE
    assert len(mods[0].actions) == 4
    with pytest.raises(AttributeError):
        mods[0].name = "x"  # type: ignore[misc]


def test_supply_chain_actions_only_contain_controlled_writes():
    """供应链动作目录只登记受控写操作（含付款），不登记只读查询。"""
    mod = require_module("supply_chain")
    assert [a.key for a in mod.actions] == [
        "create_purchase_order",
        "submit_purchase_order",
        "place_purchase_order",
        "payment",
    ]
    kinds = {a.key: a.kind for a in mod.actions}
    assert "read" not in kinds
    with pytest.raises(UnknownActionError):
        require_action("supply_chain", "read")
    assert kinds["payment"] is ActionKind.PAYMENT
    assert kinds["create_purchase_order"] is ActionKind.WRITE
    for action in mod.actions:
        assert action.label.strip()


def test_require_module_and_action_reject_unknown_or_unregistered_actions():
    with pytest.raises(UnknownModuleError):
        require_module("unknown")
    for module_key in (
        "product_research",
        "profit_recon",
        "advertising",
        "service",
    ):
        with pytest.raises(UnknownModuleError):
            require_module(module_key)
        with pytest.raises(UnknownModuleError):
            require_action(module_key, "read")
    with pytest.raises(UnknownActionError):
        require_action("supply_chain", "not_exists")
    mod, action = require_action("supply_chain", "create_purchase_order")
    assert mod.key == "supply_chain"
    assert action.kind is ActionKind.WRITE


def test_policy_thresholds_validate_order_and_non_negative():
    thresholds = PolicyThresholds(auto_limit=Decimal("100"), approval_limit=Decimal("200"))
    assert thresholds.auto_limit == Decimal("100")
    with pytest.raises(ValueError):
        PolicyThresholds(auto_limit=Decimal("-1"), approval_limit=Decimal("10"))
    with pytest.raises(ValueError):
        PolicyThresholds(auto_limit=Decimal("200"), approval_limit=Decimal("100"))


def test_classify_risk_uses_inclusive_upper_bound():
    thresholds = PolicyThresholds(auto_limit=Decimal("10000"), approval_limit=Decimal("500000"))
    assert classify_risk(Decimal("0"), thresholds) is RiskLevel.LOW
    assert classify_risk(Decimal("9999.99"), thresholds) is RiskLevel.LOW
    assert classify_risk(Decimal("10000"), thresholds) is RiskLevel.MEDIUM
    assert classify_risk(Decimal("500000"), thresholds) is RiskLevel.MEDIUM
    assert classify_risk(Decimal("500000.01"), thresholds) is RiskLevel.HIGH
    with pytest.raises(ValueError):
        classify_risk(Decimal("-0.01"), thresholds)


@pytest.mark.parametrize(
    ("autonomy", "risk", "expected"),
    [
        (AutonomyLevel.ASSISTED, RiskLevel.LOW, PolicyDecision.DENY),
        (AutonomyLevel.ASSISTED, RiskLevel.MEDIUM, PolicyDecision.DENY),
        (AutonomyLevel.ASSISTED, RiskLevel.HIGH, PolicyDecision.DENY),
        (AutonomyLevel.SEMI_AUTO, RiskLevel.LOW, PolicyDecision.APPROVAL),
        (AutonomyLevel.SEMI_AUTO, RiskLevel.MEDIUM, PolicyDecision.APPROVAL),
        (AutonomyLevel.SEMI_AUTO, RiskLevel.HIGH, PolicyDecision.MULTI_APPROVAL),
        (AutonomyLevel.AUTO, RiskLevel.LOW, PolicyDecision.AUTO),
        (AutonomyLevel.AUTO, RiskLevel.MEDIUM, PolicyDecision.APPROVAL),
        (AutonomyLevel.AUTO, RiskLevel.HIGH, PolicyDecision.MULTI_APPROVAL),
    ],
)
def test_write_actions_follow_autonomy_risk_matrix(autonomy, risk, expected):
    _, action = require_action("supply_chain", "create_purchase_order")
    evaluation = evaluate_action(action, risk, autonomy)
    assert evaluation.decision is expected
    if expected is PolicyDecision.AUTO or expected is PolicyDecision.DENY:
        assert evaluation.required_approvers == ()
    elif expected is PolicyDecision.APPROVAL:
        assert evaluation.required_approvers == ("采购经理",)
    else:
        assert evaluation.required_approvers == ("采购经理", "财务", "负责人")


def test_read_kind_always_auto_and_payment_always_deny():
    """只读动作已不登记；判定规则仍兼容 read 类型，付款始终拒绝。"""
    read = ControlAction("read", "只读查询", "兼容判定", ActionKind.READ)
    _, payment = require_action("supply_chain", "payment")
    for autonomy in AutonomyLevel:
        for risk in RiskLevel:
            assert evaluate_action(read, risk, autonomy).decision is PolicyDecision.AUTO
            assert evaluate_action(payment, risk, autonomy).decision is PolicyDecision.DENY


def test_only_planner_is_platform_admin():
    assert is_platform_admin("planner") is True
    for role in ("buyer", "viewer", "finance", "", "admin"):
        assert is_platform_admin(role) is False
