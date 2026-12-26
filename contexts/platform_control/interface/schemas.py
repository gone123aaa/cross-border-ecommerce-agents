"""平台控制台 HTTP 契约：请求只认公开字段，响应统一 camelCase。"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from contexts.platform_control.application.service import MAX_PAGE_SIZE
from contexts.platform_control.domain.models import (
    AccountSummary,
    AutonomyLevel,
    LedgerEntry,
    ModulePolicy,
    RouteResult,
)


class RouteRequest(BaseModel):
    """POST /control-plane/route 请求体（camelCase 别名，拒绝未知字段）。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    module: str = Field(min_length=1, max_length=64)
    action: str = Field(min_length=1, max_length=64)
    amount: Decimal = Field(ge=0)
    agent: str = Field(default="", max_length=64)
    target: str = Field(default="", max_length=128)
    autonomy_level: AutonomyLevel | None = Field(default=None, alias="autonomyLevel")

    @field_validator("amount")
    @classmethod
    def _validate_amount(cls, value: Decimal) -> Decimal:
        """金额必须是有限数值。"""
        if not value.is_finite():
            raise ValueError("金额必须是非负有限数值")
        return value

    @field_validator("module", "action")
    @classmethod
    def _clean_required(cls, value: str) -> str:
        """去除多余空白并拒绝空值。"""
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("字段不能为空")
        return cleaned

    @field_validator("agent", "target")
    @classmethod
    def _clean_optional(cls, value: str) -> str:
        """合并连续空白（允许为空）。"""
        return " ".join(value.split())


class PolicyUpdateRequest(BaseModel):
    """PUT /control-plane/policy 请求体（camelCase 别名，拒绝未知字段）。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    auto_limit: Decimal = Field(ge=0, alias="autoLimit")
    approval_limit: Decimal = Field(ge=0, alias="approvalLimit")
    autonomy_level: AutonomyLevel = Field(alias="autonomyLevel")

    @field_validator("auto_limit", "approval_limit")
    @classmethod
    def _validate_finite(cls, value: Decimal) -> Decimal:
        """阈值必须是有限数值。"""
        if not value.is_finite():
            raise ValueError("阈值必须是有限数值")
        return value

    @model_validator(mode="after")
    def _validate_order(self) -> Self:
        """多级审批上限不得小于自动执行上限。"""
        if self.approval_limit < self.auto_limit:
            raise ValueError("approvalLimit 不能小于 autoLimit")
        return self


class LedgerQuery(BaseModel):
    """全局账本查询参数（与 URL 参数名一致）。"""

    model_config = ConfigDict(extra="forbid")

    module: str | None = Field(default=None, max_length=64)
    action: str | None = Field(default=None, max_length=64)
    start: date | None = None
    end: date | None = None
    page: int = Field(default=1, ge=1)
    pageSize: int = Field(default=20, ge=1, le=MAX_PAGE_SIZE)

    @model_validator(mode="after")
    def _validate_range(self) -> Self:
        """检查日期区间顺序。"""
        if self.start and self.end and self.start > self.end:
            raise ValueError("start 不能晚于 end")
        return self


def _iso(value: date | datetime | None) -> str | None:
    """日期时间统一 ISO 字符串输出。"""
    if value is None:
        return None
    return value.isoformat()


def serialize_policy(policy: dict[str, Any]) -> dict[str, Any]:
    """模块生效策略 camelCase 序列化。"""
    return {
        "moduleKey": policy["module_key"],
        "version": policy["version"],
        "autoLimit": policy["auto_limit"],
        "approvalLimit": policy["approval_limit"],
        "autonomyLevel": policy["autonomy_level"],
        "isActive": policy["is_active"],
        "createdAt": _iso(policy.get("created_at")),
    }


def serialize_module_policy(policy: ModulePolicy) -> dict[str, Any]:
    """模块生效策略 camelCase 序列化（策略修改接口返回）。"""
    return serialize_policy(
        {
            "module_key": policy.module_key,
            "version": policy.version,
            "auto_limit": str(policy.thresholds.auto_limit),
            "approval_limit": str(policy.thresholds.approval_limit),
            "autonomy_level": policy.autonomy_level.value,
            "is_active": policy.is_active,
            "created_at": policy.created_at,
        }
    )


def serialize_module(module: dict[str, Any]) -> dict[str, Any]:
    """模块注册项（含动作目录与策略）camelCase 序列化。"""
    policy = module.get("policy")
    return {
        "key": module["key"],
        "name": module["name"],
        "status": module["status"],
        "description": module["description"],
        "sortOrder": module["sort_order"],
        "actions": [
            {
                "key": action["key"],
                "label": action["label"],
                "description": action["description"],
                "kind": action["kind"],
            }
            for action in module["actions"]
        ],
        "policy": serialize_policy(policy) if policy is not None else None,
    }


def serialize_ledger_entry(entry: LedgerEntry) -> dict[str, Any]:
    """账本条目 camelCase 序列化。"""
    return {
        "recordId": entry.record_id,
        "objectId": entry.object_id,
        "source": entry.source,
        "module": entry.module_key,
        "action": entry.action_key,
        "amount": str(entry.amount),
        "agent": entry.agent,
        "target": entry.target,
        "riskLevel": entry.risk_level.value,
        "decision": entry.decision.value,
        "approvalRequired": entry.approval_required,
        "requiredApprovers": list(entry.required_approvers),
        "autonomyLevel": entry.autonomy_level.value,
        "policyAutonomyLevel": entry.policy_autonomy_level.value,
        "autonomyOverridden": entry.autonomy_overridden,
        "policyVersion": entry.policy_version,
        "explanation": entry.explanation,
        "createdAt": _iso(entry.created_at),
    }


def serialize_route_result(result: RouteResult) -> dict[str, Any]:
    """路由判定结果 camelCase 序列化。"""
    return {
        "module": result.module,
        "action": result.action,
        "actionLabel": result.action_label,
        "amount": str(result.amount),
        "agent": result.agent,
        "target": result.target,
        "riskLevel": result.risk_level.value,
        "decision": result.decision.value,
        "approvalRequired": result.approval_required,
        "requiredApprovers": list(result.required_approvers),
        "autonomyLevel": result.autonomy_level.value,
        "policyAutonomyLevel": result.policy_autonomy_level.value,
        "autonomyOverridden": result.autonomy_overridden,
        "policyVersion": result.policy_version,
        "explanation": result.explanation,
        "ledgerRecordId": result.ledger_record_id,
        "ledgerObjectId": result.ledger_object_id,
    }


def serialize_overview(overview: dict[str, Any]) -> dict[str, Any]:
    """平台总览 camelCase 序列化。"""
    flags = overview["system_flags"]
    return {
        "modules": [serialize_module(module) for module in overview["modules"]],
        "ledgerStats": {
            "total": overview["ledger_stats"]["total"],
            "platform": overview["ledger_stats"]["platform"],
            "legacy": overview["ledger_stats"]["legacy"],
        },
        "recentLedger": [serialize_ledger_entry(item) for item in overview["recent_ledger"]],
        "systemFlags": {
            "erpWriteEnabled": flags["erp_write_enabled"],
            "llmConfigured": flags["llm_configured"],
        },
    }


def serialize_account(account: AccountSummary) -> dict[str, Any]:
    """账号摘要 camelCase 序列化（不含密码哈希）。"""
    return {
        "username": account.username,
        "role": account.role,
        "displayName": account.display_name,
        "createdAt": _iso(account.created_at),
    }
