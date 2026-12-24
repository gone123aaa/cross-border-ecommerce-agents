"""阶段 4.1 第 5 步：策略版本注册表、回滚与跨版本复算领域测试（ACC-018）。"""

from datetime import date
from decimal import Decimal

import pytest

from contexts.supply_chain.domain.models import (
    ApprovalRoute,
    InventorySnapshot,
    PermissionDenied,
    PolicyThresholds,
    PolicyVersion,
    ReplenishmentRule,
    RiskLevel,
    Role,
)
from contexts.supply_chain.domain.rules import (
    DEFAULT_POLICY_VERSION,
    PolicyVersionRegistry,
    compute_replenishment,
)

V1 = PolicyVersion(DEFAULT_POLICY_VERSION, PolicyThresholds())
V2_TIGHT = PolicyVersion(
    "v2", PolicyThresholds(auto_limit=Decimal("2000"), approval_limit=Decimal("500000"))
)
V3_LOW_CAP = PolicyVersion(
    "v3", PolicyThresholds(auto_limit=Decimal("1000"), approval_limit=Decimal("2000"))
)
RULE = ReplenishmentRule(
    lead_time_days=20,
    safety_days=14,
    moq=24,
    carton_qty=24,
    unit_cost=Decimal("39"),
)


def _demo_decision_inputs():
    """TEE-RD-S 演示输入：货值 2808 CNY。"""
    return {
        "sku": "TEE-RD-S",
        "as_of": date(2026, 3, 31),
        "daily_avg": Decimal("4"),
        "inventory": InventorySnapshot(on_hand_available=15, fba_available=70),
        "in_transit": [],
        "rule": RULE,
        "budget": Decimal("100000"),
    }


def test_registry_defaults_to_v1():
    """注册表默认登记 v1 并设为当前版本。"""
    registry = PolicyVersionRegistry()
    assert registry.active == V1
    assert registry.list() == [V1]
    assert registry.get("v1") == V1


def test_register_and_activate_new_version():
    """登记新版本并切换为当前版本。"""
    registry = PolicyVersionRegistry()
    registry.register(V2_TIGHT)
    assert registry.list() == [V1, V2_TIGHT]
    assert registry.active == V1
    registry.activate("v2")
    assert registry.active == V2_TIGHT


def test_register_duplicate_version_raises():
    """重复登记同版本号 → ValueError。"""
    registry = PolicyVersionRegistry()
    with pytest.raises(ValueError):
        registry.register(V1)


def test_policy_version_requires_non_blank_version():
    """版本号不能为空白。"""
    with pytest.raises(ValueError):
        PolicyVersion("  ", PolicyThresholds())


def test_invalid_thresholds_raise():
    """阈值非法（负数或 approval_limit < auto_limit）→ ValueError。"""
    with pytest.raises(ValueError):
        PolicyThresholds(auto_limit=Decimal("-1"), approval_limit=Decimal("100"))
    with pytest.raises(ValueError):
        PolicyThresholds(auto_limit=Decimal("100"), approval_limit=Decimal("50"))


def test_unknown_version_raises():
    """未知版本的 get / activate / rollback 均抛 ValueError。"""
    registry = PolicyVersionRegistry()
    with pytest.raises(ValueError):
        registry.get("v9")
    with pytest.raises(ValueError):
        registry.activate("v9")
    with pytest.raises(ValueError):
        registry.rollback("v9", role=Role.PLANNER)


def test_acc018_same_amount_different_risk_across_versions():
    """ACC-018：同一金额 2808 跨版本复算为不同风险档（v1 low / v2 medium / v3 high）。"""
    registry = PolicyVersionRegistry()
    registry.register(V2_TIGHT)
    registry.register(V3_LOW_CAP)

    amount = Decimal("2808")
    assert registry.classify_amount(amount, version="v1") is RiskLevel.LOW
    assert registry.classify_amount(amount, version="v2") is RiskLevel.MEDIUM
    assert registry.classify_amount(amount, version="v3") is RiskLevel.HIGH


def test_acc018_compute_decision_stamps_policy_version_and_changes_route():
    """ACC-018：同一输入跨版本复算，决策盖章对应版本且审批路由随风险档变化。"""
    registry = PolicyVersionRegistry()
    registry.register(V2_TIGHT)

    decision_v1 = compute_replenishment(**_demo_decision_inputs(), policy=registry.get("v1"))
    decision_v2 = compute_replenishment(**_demo_decision_inputs(), policy=registry.get("v2"))

    assert decision_v1.cargo_value == decision_v2.cargo_value == Decimal("2808")
    assert decision_v1.policy_version == "v1"
    assert decision_v2.policy_version == "v2"
    assert decision_v1.risk_level is RiskLevel.LOW
    assert decision_v1.approval_route is ApprovalRoute.AUTO
    assert decision_v2.risk_level is RiskLevel.MEDIUM
    assert decision_v2.approval_route is ApprovalRoute.APPROVAL


def test_rollback_restores_previous_policy_by_planner():
    """planner 回滚到指定版本后，当前版本与分类结果随之恢复。"""
    registry = PolicyVersionRegistry()
    registry.register(V2_TIGHT)
    registry.activate("v2")
    assert registry.classify_amount(Decimal("2808")) is RiskLevel.MEDIUM

    registry.rollback("v1", role=Role.PLANNER)
    assert registry.active == V1
    assert registry.classify_amount(Decimal("2808")) is RiskLevel.LOW


@pytest.mark.parametrize("role", [Role.BUYER, Role.VIEWER])
def test_rollback_requires_planner_permission(role):
    """buyer / viewer 回滚策略版本 → PermissionDenied，且当前版本不变（ACC-017）。"""
    registry = PolicyVersionRegistry()
    registry.register(V2_TIGHT)
    registry.activate("v2")

    with pytest.raises(PermissionDenied):
        registry.rollback("v1", role=role)
    assert registry.active == V2_TIGHT


def test_rollback_to_current_or_explicit_active_version_allowed():
    """回滚到当前版本是幂等的（仍校验权限）。"""
    registry = PolicyVersionRegistry()
    registry.rollback("v1", role=Role.PLANNER)
    assert registry.active == V1
