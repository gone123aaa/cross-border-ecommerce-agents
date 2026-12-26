"""平台控制面领域模型：模块注册、动作目录、策略阈值、账本条目与路由结果。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from contexts.platform_control.domain.errors import UnknownActionError, UnknownModuleError


class ModuleStatus(StrEnum):
    """平台模块状态：已上线 / 规划中。"""

    ONLINE = "online"
    PLANNING = "planning"


class ActionKind(StrEnum):
    """动作性质：只读、写操作、付款。只读自动放行、付款始终拒绝。"""

    READ = "read"
    WRITE = "write"
    PAYMENT = "payment"


class RiskLevel(StrEnum):
    """动作风险等级。"""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class AutonomyLevel(StrEnum):
    """三级自治开关：辅助 / 半自动 / 自治。"""

    ASSISTED = "assisted"
    SEMI_AUTO = "semi_auto"
    AUTO = "auto"


class PolicyDecision(StrEnum):
    """自治矩阵策略判定结果。"""

    AUTO = "auto"
    APPROVAL = "approval"
    MULTI_APPROVAL = "multi_approval"
    DENY = "deny"


@dataclass(frozen=True)
class ControlAction:
    """单个可路由动作的元数据。"""

    key: str
    label: str
    description: str = ""
    kind: ActionKind = ActionKind.WRITE

    def __post_init__(self) -> None:
        if not self.key.strip() or not self.label.strip():
            raise ValueError("action key and label are required")
        if not isinstance(self.kind, ActionKind):
            raise ValueError("action kind must be an ActionKind")


@dataclass(frozen=True)
class ModuleRegistration:
    """模块注册项：标识、名称、状态、排序与动作目录。"""

    key: str
    name: str
    status: ModuleStatus
    description: str
    sort_order: int
    actions: tuple[ControlAction, ...] = ()

    def __post_init__(self) -> None:
        if not self.key.strip() or not self.name.strip():
            raise ValueError("module key and name are required")
        if not isinstance(self.status, ModuleStatus):
            raise ValueError("module status must be a ModuleStatus")
        if not isinstance(self.actions, tuple):
            raise TypeError("actions must be a tuple")
        keys = [action.key for action in self.actions]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate action keys in module registration")

    def find_action(self, action_key: str) -> ControlAction:
        """按动作 key 查找动作，不存在时抛出 UnknownActionError。"""
        for action in self.actions:
            if action.key == action_key:
                return action
        raise UnknownActionError(f"模块 {self.key} 未注册动作 {action_key}")


@dataclass(frozen=True)
class PolicyThresholds:
    """风险分级金额阈值：< auto_limit 为 low；≤ approval_limit 为 medium；否则 high。"""

    auto_limit: Decimal = Decimal("10000")
    approval_limit: Decimal = Decimal("500000")

    def __post_init__(self) -> None:
        if (
            not isinstance(self.auto_limit, Decimal)
            or not isinstance(self.approval_limit, Decimal)
            or not self.auto_limit.is_finite()
            or not self.approval_limit.is_finite()
            or self.auto_limit < 0
            or self.approval_limit < self.auto_limit
        ):
            raise ValueError("invalid policy thresholds")


@dataclass(frozen=True)
class ModulePolicy:
    """模块策略版本：风险阈值 + 自治档 + 是否生效。"""

    module_key: str
    version: str
    thresholds: PolicyThresholds = field(default_factory=PolicyThresholds)
    autonomy_level: AutonomyLevel = AutonomyLevel.AUTO
    is_active: bool = True
    created_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.module_key.strip() or not self.version.strip():
            raise ValueError("module_key and version are required")
        if not isinstance(self.autonomy_level, AutonomyLevel):
            raise ValueError("autonomy_level must be an AutonomyLevel")


@dataclass(frozen=True)
class PolicyEvaluation:
    """策略判定结果与所需审批人。"""

    decision: PolicyDecision
    required_approvers: tuple[str, ...] = ()


@dataclass(frozen=True)
class LedgerEntry:
    """平台动作账本条目（source=platform 为本平台写入，legacy 为供应链既有账本只读合并）。"""

    module_key: str
    action_key: str
    amount: Decimal
    agent: str
    target: str
    risk_level: RiskLevel
    decision: PolicyDecision
    approval_required: bool
    required_approvers: tuple[str, ...]
    autonomy_level: AutonomyLevel
    policy_autonomy_level: AutonomyLevel
    autonomy_overridden: bool
    policy_version: str
    explanation: str = ""
    source: str = "platform"
    record_id: int | None = None
    created_at: datetime | None = None

    @property
    def object_id(self) -> str:
        """账本对象标识：平台记录使用 platform-<id>，历史记录使用 legacy-<id>。"""
        prefix = "platform" if self.source == "platform" else "legacy"
        return f"{prefix}-{self.record_id}"


@dataclass(frozen=True)
class RouteResult:
    """一次平台路由判定的结果（含写入账本后的记录编号）。"""

    module: str
    action: str
    action_label: str
    amount: Decimal
    agent: str
    target: str
    risk_level: RiskLevel
    decision: PolicyDecision
    approval_required: bool
    required_approvers: tuple[str, ...]
    autonomy_level: AutonomyLevel
    policy_autonomy_level: AutonomyLevel
    autonomy_overridden: bool
    policy_version: str
    explanation: str
    ledger_record_id: int
    ledger_object_id: str


@dataclass(frozen=True)
class AccountSummary:
    """平台账号只读摘要（不含密码哈希）。"""

    username: str
    role: str
    display_name: str
    created_at: datetime | None = None


def require_module(module: ModuleRegistration | None, module_key: str) -> ModuleRegistration:
    """断言模块存在，否则抛出 UnknownModuleError。"""
    if module is None:
        raise UnknownModuleError(f"未注册的平台模块：{module_key}")
    return module
