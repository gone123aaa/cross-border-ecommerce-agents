"""平台控制台应用服务：模块总览、路由判定、策略修改与全局账本合并分页。"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from contexts.platform_control.domain.errors import PolicyUnavailableError
from contexts.platform_control.domain.models import (
    ActionKind,
    AutonomyLevel,
    LedgerEntry,
    ModulePolicy,
    PolicyThresholds,
    RouteResult,
)
from contexts.platform_control.domain.ports import PlatformControlRepository
from contexts.platform_control.domain.registry import (
    list_modules,
    require_action,
    require_module,
)
from contexts.platform_control.domain.rules import classify_risk, evaluate_action

MAX_PAGE_SIZE = 100
DEFAULT_AGENT = "platform_console"
RECENT_LEDGER_LIMIT = 5


def _clean_text(value: str | None, *, max_length: int, field: str) -> str:
    """合并连续空白并校验长度。"""
    cleaned = " ".join((value or "").split())
    if len(cleaned) > max_length:
        raise ValueError(f"{field} 长度不能超过 {max_length}")
    return cleaned


class PlatformConsoleService:
    """平台级控制台服务：面向所有已注册模块的全局策略判定与账本。"""

    def __init__(
        self,
        *,
        repository: PlatformControlRepository,
        erp_write_enabled: bool,
        llm_configured: bool,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        """注入仓储与只读系统开关（不持有任何敏感凭据）。"""
        self._repository = repository
        self._erp_write_enabled = bool(erp_write_enabled)
        self._llm_configured = bool(llm_configured)
        self._clock: Callable[[], datetime] = clock or (lambda: datetime.now(UTC))

    def overview(self) -> dict[str, Any]:
        """平台总览：模块注册与生效策略、账本统计与最近记录、系统只读开关。"""
        policies = {policy.module_key: policy for policy in self._repository.list_policies()}
        modules: list[dict[str, Any]] = []
        for module in list_modules():
            policy = policies.get(module.key)
            modules.append(
                {
                    "key": module.key,
                    "name": module.name,
                    "status": module.status.value,
                    "description": module.description,
                    "sort_order": module.sort_order,
                    "actions": [
                        {
                            "key": action.key,
                            "label": action.label,
                            "description": action.description,
                            "kind": action.kind.value,
                        }
                        for action in module.actions
                    ],
                    "policy": self._policy_dict(policy) if policy is not None else None,
                }
            )
        platform_entries = self._repository.list_platform_ledger()
        legacy_entries = self._repository.list_legacy_ledger()
        merged = self._sort_entries(platform_entries + legacy_entries)
        return {
            "modules": modules,
            "ledger_stats": {
                "total": len(merged),
                "platform": len(platform_entries),
                "legacy": len(legacy_entries),
            },
            "recent_ledger": merged[:RECENT_LEDGER_LIMIT],
            "system_flags": {
                "erp_write_enabled": self._erp_write_enabled,
                "llm_configured": self._llm_configured,
            },
        }

    def route_action(
        self,
        *,
        module: str,
        action: str,
        amount: Decimal,
        agent: str = "",
        target: str = "",
        autonomy_level: AutonomyLevel | None = None,
    ) -> RouteResult:
        """按已注册模块的动作目录做路由判定并写入平台账本。

        Args:
            module: 模块 key。
            action: 动作 key。
            amount: 非负有限金额。
            agent: 发起 Agent，空白时使用 platform_console。
            target: 动作对象（可空）。
            autonomy_level: 可选模拟自治档，仅本次判定使用，不修改策略。
        Returns:
            RouteResult（判定结果与账本记录编号）。
        Raises:
            UnknownModuleError: 模块未注册。
            UnknownActionError: 动作未注册。
            PolicyUnavailableError: 模块无生效策略。
            ValueError: 金额/文本非法或自治档非法。
        """
        module_registration, action_item = require_action(module, action)
        if (
            not isinstance(amount, Decimal)
            or not amount.is_finite()
            or amount < 0
        ):
            raise ValueError("金额必须是非负有限数值")
        cleaned_agent = _clean_text(agent, max_length=64, field="agent") or DEFAULT_AGENT
        cleaned_target = _clean_text(target, max_length=128, field="target")
        policy = self._repository.get_active_policy(module_registration.key)
        if policy is None:
            raise PolicyUnavailableError(f"模块 {module_registration.key} 没有生效策略版本")
        effective_autonomy = autonomy_level or policy.autonomy_level
        if not isinstance(effective_autonomy, AutonomyLevel):
            raise ValueError("不支持的自治档")
        autonomy_overridden = effective_autonomy is not policy.autonomy_level
        risk_level = classify_risk(amount, policy.thresholds)
        evaluation = evaluate_action(action_item, risk_level, effective_autonomy)
        approval_required = evaluation.decision.value in ("approval", "multi_approval")
        explanation = self._explanation(
            action_kind=action_item.kind,
            autonomy=effective_autonomy,
            risk=risk_level,
            decision=evaluation.decision.value,
            amount=amount,
            policy_version=policy.version,
            approvers=evaluation.required_approvers if approval_required else (),
        )
        saved = self._repository.append_ledger(
            LedgerEntry(
                module_key=module_registration.key,
                action_key=action_item.key,
                amount=amount,
                agent=cleaned_agent,
                target=cleaned_target,
                risk_level=risk_level,
                decision=evaluation.decision,
                approval_required=approval_required,
                required_approvers=evaluation.required_approvers,
                autonomy_level=effective_autonomy,
                policy_autonomy_level=policy.autonomy_level,
                autonomy_overridden=autonomy_overridden,
                policy_version=policy.version,
                explanation=explanation,
                source="platform",
                created_at=self._clock(),
            )
        )
        return RouteResult(
            module=module_registration.key,
            action=action_item.key,
            action_label=action_item.label,
            amount=amount,
            agent=cleaned_agent,
            target=cleaned_target,
            risk_level=risk_level,
            decision=evaluation.decision,
            approval_required=approval_required,
            required_approvers=evaluation.required_approvers,
            autonomy_level=effective_autonomy,
            policy_autonomy_level=policy.autonomy_level,
            autonomy_overridden=autonomy_overridden,
            policy_version=policy.version,
            explanation=explanation,
            ledger_record_id=int(saved.record_id or 0),
            ledger_object_id=saved.object_id,
        )

    def update_policy(
        self,
        *,
        auto_limit: Decimal,
        approval_limit: Decimal,
        autonomy_level: AutonomyLevel,
        actor: str = "",
    ) -> ModulePolicy:
        """保存供应链计划模块策略：参数变化时新建版本并立即生效。

        Args:
            auto_limit: 自动执行金额上限（非负有限 Decimal）。
            approval_limit: 多级审批金额上限（≥ auto_limit）。
            autonomy_level: 三级自治档。
            actor: 操作人（记录到策略版本 created_by）。
        Returns:
            新建的生效策略；参数与当前生效版本一致时返回当前生效版本。
        Raises:
            ValueError: 阈值或自治档不合法。
            PolicyUnavailableError: 平台或供应链缺少生效策略记录。
        """
        if not isinstance(autonomy_level, AutonomyLevel):
            raise ValueError("不支持的自治档")
        if not isinstance(auto_limit, Decimal) or not isinstance(approval_limit, Decimal):
            raise ValueError("阈值必须是十进制数值")
        thresholds = PolicyThresholds(auto_limit=auto_limit, approval_limit=approval_limit)
        return self._repository.create_policy_version(
            module_key="supply_chain",
            thresholds=thresholds,
            autonomy_level=autonomy_level,
            created_by=actor,
        )

    def list_policy_versions(self, module_key: str = "supply_chain") -> list[ModulePolicy]:
        """列出模块全部策略版本（新版本在前）。"""
        require_module(module_key)
        return self._repository.list_policy_versions(module_key)

    def delete_policy_version(self, version: str) -> None:
        """删除未生效且未被历史记录引用的供应链策略版本。"""
        cleaned = (version or "").strip()
        if not cleaned:
            raise ValueError("策略版本号不能为空")
        self._repository.delete_policy_version(
            module_key="supply_chain", version=cleaned
        )

    def list_ledger(
        self,
        *,
        module: str | None = None,
        action: str | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        """全局账本分页：合并平台账本与供应链历史控制面账本，按时间倒序。

        Raises:
            ValueError: 分页参数或日期区间非法。
        """
        if page < 1:
            raise ValueError("page 必须大于等于 1")
        if page_size < 1 or page_size > MAX_PAGE_SIZE:
            raise ValueError(f"pageSize 必须在 1~{MAX_PAGE_SIZE} 之间")
        if start_date and end_date and start_date > end_date:
            raise ValueError("start 不能晚于 end")
        module_key = (module or "").strip() or None
        action_key = (action or "").strip() or None
        merged = self._sort_entries(
            self._repository.list_platform_ledger(
                module_key=module_key,
                action_key=action_key,
                start_date=start_date,
                end_date=end_date,
            )
            + self._repository.list_legacy_ledger(
                module_key=module_key,
                action_key=action_key,
                start_date=start_date,
                end_date=end_date,
            )
        )
        offset = (page - 1) * page_size
        return {
            "items": merged[offset : offset + page_size],
            "total": len(merged),
            "page": page,
            "page_size": page_size,
        }


    @staticmethod
    def _policy_dict(policy: ModulePolicy) -> dict[str, Any]:
        return {
            "module_key": policy.module_key,
            "version": policy.version,
            "auto_limit": str(policy.thresholds.auto_limit),
            "approval_limit": str(policy.thresholds.approval_limit),
            "autonomy_level": policy.autonomy_level.value,
            "is_active": policy.is_active,
            "created_at": policy.created_at,
            "created_by": policy.created_by,
        }

    @staticmethod
    def _sort_entries(entries: list[LedgerEntry]) -> list[LedgerEntry]:
        """按创建时间倒序（同时间按记录 ID 与来源倒序）。"""
        floor = datetime(1970, 1, 1, tzinfo=UTC)
        return sorted(
            entries,
            key=lambda item: (
                item.created_at or floor,
                item.record_id or 0,
                1 if item.source == "platform" else 0,
            ),
            reverse=True,
        )

    @staticmethod
    def _explanation(
        *,
        action_kind: ActionKind,
        autonomy: AutonomyLevel,
        risk: Any,
        decision: str,
        amount: Decimal,
        policy_version: str,
        approvers: tuple[str, ...],
    ) -> str:
        """生成确定性判定说明（与供应链旧控制面口径一致）。"""
        if action_kind is ActionKind.READ:
            action_note = "只读动作始终自动放行（auto）"
        elif action_kind is ActionKind.PAYMENT:
            action_note = "付款动作始终拒绝自动执行（deny），需人工处理"
        else:
            action_note = (
                f"写操作在 {autonomy.value} 自治档与 {risk.value} 风险下判定为 {decision}"
            )
        approver_text = f"，所需审批人：{'、'.join(approvers)}" if approvers else ""
        return (
            f"{action_note}（金额 {format(amount, 'f')}，策略版本 {policy_version}"
            f"{approver_text}）"
        )
