"""平台控制面 SQLAlchemy 仓储：策略读取与更新、平台账本写入与历史账本只读合并。"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from contexts.platform_control.domain.errors import (
    PolicyUnavailableError,
    PolicyVersionInUseError,
    PolicyVersionNotFoundError,
)
from contexts.platform_control.domain.models import (
    AutonomyLevel,
    LedgerEntry,
    ModulePolicy,
    PolicyDecision,
    PolicyThresholds,
    RiskLevel,
)
from shared.infrastructure.db.base import utcnow
from shared.infrastructure.db.models.platform_control import (
    PlatformLedgerModel,
    PlatformPolicyModel,
)
from shared.infrastructure.db.models.supply_chain import (
    ActionLedgerModel,
    ApprovalModel,
    PolicyVersionModel,
    PurchaseOrderModel,
    ReplenishmentScanItemModel,
    RunModel,
)


def _as_utc(value: datetime | None) -> datetime | None:
    """把数据库中的 naive/aware 时间统一为 UTC。"""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _naive_utc(value: datetime | None) -> datetime:
    """把时间转为 UTC 并按 naive 形式用于数据库比较。"""
    if value is None:
        return datetime.now(UTC).replace(tzinfo=None)
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def _load_json(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return fallback


def _to_policy(row: PlatformPolicyModel) -> ModulePolicy:
    thresholds_raw = _load_json(row.thresholds_json, {})
    thresholds = PolicyThresholds(
        auto_limit=Decimal(str(thresholds_raw.get("auto_limit", "10000"))),
        approval_limit=Decimal(str(thresholds_raw.get("approval_limit", "500000"))),
    )
    return ModulePolicy(
        module_key=row.module_key,
        version=row.version,
        thresholds=thresholds,
        autonomy_level=AutonomyLevel(row.autonomy_level),
        is_active=bool(row.is_active),
        created_at=_as_utc(row.created_at),
        created_by=str(row.created_by or ""),
    )


def _to_ledger(row: PlatformLedgerModel) -> LedgerEntry:
    approvers = tuple(str(item) for item in _load_json(row.required_approvers_json, []))
    detail = _load_json(row.detail_json, {})
    return LedgerEntry(
        module_key=row.module_key,
        action_key=row.action_key,
        amount=Decimal(row.amount),
        agent=row.agent,
        target=row.target,
        risk_level=RiskLevel(row.risk_level),
        decision=PolicyDecision(row.decision),
        approval_required=bool(row.approval_required),
        required_approvers=approvers,
        autonomy_level=AutonomyLevel(row.autonomy_level),
        policy_autonomy_level=AutonomyLevel(row.policy_autonomy_level),
        autonomy_overridden=bool(row.autonomy_overridden),
        policy_version=row.policy_version,
        explanation=str(detail.get("explanation", "")),
        source="platform",
        record_id=row.id,
        created_at=_as_utc(row.created_at),
    )


def _enum_value(enum_type: type, raw: Any, default: Any) -> Any:
    """容错地把历史 JSON 字符串还原为枚举，非法值回退默认值。"""
    try:
        return enum_type(raw)
    except (ValueError, TypeError):
        return default


def _to_legacy_entry(row: ActionLedgerModel) -> LedgerEntry | None:
    """把供应链 action_ledger 的控制面记录映射为平台账本条目（只读）。"""
    detail = _load_json(row.detail_json, {})
    if not isinstance(detail, dict):
        detail = {}
    action_key = detail.get("action") or row.action_type
    approvers_raw = detail.get("requiredApprovers") or []
    approvers = (
        tuple(str(item) for item in approvers_raw)
        if isinstance(approvers_raw, list)
        else ()
    )
    try:
        amount = Decimal(str(detail.get("amount", "0")))
    except (InvalidOperation, ValueError):
        amount = Decimal("0")
    decision = _enum_value(
        PolicyDecision, detail.get("decision") or row.result, PolicyDecision.DENY
    )
    risk = _enum_value(RiskLevel, detail.get("riskLevel") or row.risk_level, RiskLevel.LOW)
    autonomy = _enum_value(AutonomyLevel, detail.get("autonomyLevel"), AutonomyLevel.AUTO)
    policy_autonomy = _enum_value(
        AutonomyLevel, detail.get("policyAutonomyLevel"), autonomy
    )
    return LedgerEntry(
        module_key=str(detail.get("module") or "supply_chain"),
        action_key=str(action_key),
        amount=amount,
        agent=str(detail.get("agent") or ""),
        target=str(detail.get("target") or ""),
        risk_level=risk,
        decision=decision,
        approval_required=bool(detail.get("approvalRequired", False)),
        required_approvers=approvers,
        autonomy_level=autonomy,
        policy_autonomy_level=policy_autonomy,
        autonomy_overridden=bool(detail.get("autonomyOverridden", False)),
        policy_version=str(row.policy_version or ""),
        explanation="",
        source="legacy",
        record_id=row.id,
        created_at=_as_utc(row.created_at),
    )


def _date_start(day: date) -> datetime:
    return datetime.combine(day, time.min)


class SqlPlatformControlRepository:
    """基于 `platform_policy_versions` / `platform_action_ledger` 的仓储实现。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_active_policy(self, module_key: str) -> ModulePolicy | None:
        """读取模块当前生效策略；不存在返回 None。"""
        row = self._session.execute(
            select(PlatformPolicyModel)
            .where(
                PlatformPolicyModel.module_key == module_key,
                PlatformPolicyModel.is_active.is_(True),
            )
            .order_by(PlatformPolicyModel.id.desc())
            .limit(1)
        ).scalar_one_or_none()
        return _to_policy(row) if row is not None else None

    def list_policies(self) -> list[ModulePolicy]:
        """列出各模块当前生效策略，按模块 key 排序。"""
        rows = self._session.execute(
            select(PlatformPolicyModel)
            .where(PlatformPolicyModel.is_active.is_(True))
            .order_by(PlatformPolicyModel.module_key, PlatformPolicyModel.id)
        ).scalars().all()
        return [_to_policy(row) for row in rows]

    def _platform_active_row(self, module_key: str) -> PlatformPolicyModel | None:
        """返回平台侧指定模块的当前生效策略行。"""
        return self._session.execute(
            select(PlatformPolicyModel)
            .where(
                PlatformPolicyModel.module_key == module_key,
                PlatformPolicyModel.is_active.is_(True),
            )
            .order_by(PlatformPolicyModel.id.desc())
            .limit(1)
        ).scalar_one_or_none()

    def _supply_active_row(self) -> PolicyVersionModel | None:
        """返回供应链侧当前生效的策略版本行。"""
        return self._session.execute(
            select(PolicyVersionModel)
            .where(PolicyVersionModel.is_active.is_(True))
            .order_by(PolicyVersionModel.id)
            .limit(1)
        ).scalar_one_or_none()

    def _next_version(self, module_key: str) -> str:
        """按平台表与供应链表既有版本号的数字后缀估算下一个 vN 版本号。"""
        versions: set[str] = set()
        versions.update(
            self._session.scalars(
                select(PlatformPolicyModel.version).where(
                    PlatformPolicyModel.module_key == module_key
                )
            ).all()
        )
        versions.update(self._session.scalars(select(PolicyVersionModel.version)).all())
        max_number = 0
        for item in versions:
            text = str(item)
            if text.startswith("v") and text[1:].isdigit():
                max_number = max(max_number, int(text[1:]))
        candidate = f"v{max_number + 1}"
        while candidate in versions:
            max_number += 1
            candidate = f"v{max_number + 1}"
        return candidate

    def _policy_version_referenced(self, version: str) -> bool:
        """检查指定策略版本是否被运行、扫描明细、审批、采购单或账本引用。"""
        column_checks = (
            select(ApprovalModel.id).where(ApprovalModel.policy_version == version).limit(1),
            select(PurchaseOrderModel.id)
            .where(PurchaseOrderModel.policy_version == version)
            .limit(1),
            select(ActionLedgerModel.id)
            .where(ActionLedgerModel.policy_version == version)
            .limit(1),
            select(PlatformLedgerModel.id)
            .where(PlatformLedgerModel.policy_version == version)
            .limit(1),
            select(ReplenishmentScanItemModel.id)
            .where(ReplenishmentScanItemModel.policy_version == version)
            .limit(1),
        )
        for statement in column_checks:
            if self._session.scalar(statement) is not None:
                return True
        for decision_json in self._session.scalars(
            select(RunModel.decision_json).where(RunModel.decision_json.is_not(None))
        ):
            data = _load_json(decision_json, {})
            if isinstance(data, dict) and data.get("policy_version") == version:
                return True
        return False

    def create_policy_version(
        self,
        *,
        module_key: str,
        thresholds: PolicyThresholds,
        autonomy_level: AutonomyLevel,
        created_by: str = "",
    ) -> ModulePolicy:
        """保存模块策略：参数与当前生效版本不同时新建下一版本，并同步供应链生效策略。

        参数与当前生效版本完全一致时不新建版本，直接返回当前生效版本；平台或供应链
        缺少生效记录时抛 PolicyUnavailableError，保证双表生效版本一致。
        """
        platform_active = self._platform_active_row(module_key)
        if platform_active is None:
            raise PolicyUnavailableError(f"模块 {module_key} 没有生效策略版本")
        supply_active = self._supply_active_row()
        if supply_active is None:
            raise PolicyUnavailableError("供应链模块没有生效策略版本，无法同步")
        active_policy = _to_policy(platform_active)
        if (
            active_policy.thresholds == thresholds
            and active_policy.autonomy_level is autonomy_level
        ):
            return active_policy

        version = self._next_version(module_key)
        now = utcnow()
        thresholds_payload = {
            "auto_limit": format(thresholds.auto_limit, "f"),
            "approval_limit": format(thresholds.approval_limit, "f"),
        }
        supply_payload = {**thresholds_payload, "autonomy_level": autonomy_level.value}

        # 旧版本保持历史，仅取消生效标记；平台与供应链同步。
        for row in self._session.scalars(
            select(PlatformPolicyModel).where(
                PlatformPolicyModel.module_key == module_key,
                PlatformPolicyModel.is_active.is_(True),
            )
        ):
            row.is_active = False
        for row in self._session.scalars(
            select(PolicyVersionModel).where(PolicyVersionModel.is_active.is_(True))
        ):
            row.is_active = False
        platform_row = PlatformPolicyModel(
            module_key=module_key,
            version=version,
            thresholds_json=json.dumps(thresholds_payload),
            autonomy_level=autonomy_level.value,
            is_active=True,
            created_at=now,
            created_by=created_by,
        )
        supply_row = PolicyVersionModel(
            version=version,
            thresholds_json=json.dumps(supply_payload),
            is_active=True,
            created_at=now,
            created_by=created_by,
        )
        self._session.add_all([platform_row, supply_row])
        try:
            self._session.commit()
        except Exception:
            self._session.rollback()
            raise
        self._session.refresh(platform_row)
        return _to_policy(platform_row)

    def list_policy_versions(self, module_key: str) -> list[ModulePolicy]:
        """列出模块全部策略版本（新版本在前）。"""
        rows = self._session.execute(
            select(PlatformPolicyModel)
            .where(PlatformPolicyModel.module_key == module_key)
            .order_by(PlatformPolicyModel.id.desc())
        ).scalars().all()
        return [_to_policy(row) for row in rows]

    def delete_policy_version(self, *, module_key: str, version: str) -> None:
        """删除未生效且未被历史记录引用的策略版本（平台与供应链同步删除）。"""
        platform_row = self._session.execute(
            select(PlatformPolicyModel).where(
                PlatformPolicyModel.module_key == module_key,
                PlatformPolicyModel.version == version,
            )
        ).scalar_one_or_none()
        supply_row = self._session.execute(
            select(PolicyVersionModel).where(PolicyVersionModel.version == version)
        ).scalar_one_or_none()
        if platform_row is None:
            raise PolicyVersionNotFoundError(f"策略版本不存在：{version}")
        if bool(platform_row.is_active) or (supply_row is not None and bool(supply_row.is_active)):
            raise PolicyVersionInUseError(f"当前生效策略版本不可删除：{version}")
        if self._policy_version_referenced(version):
            raise PolicyVersionInUseError(f"策略版本已被历史记录引用，无法删除：{version}")
        self._session.delete(platform_row)
        if supply_row is not None:
            self._session.delete(supply_row)
        try:
            self._session.commit()
        except Exception:
            self._session.rollback()
            raise

    def append_ledger(self, entry: LedgerEntry) -> LedgerEntry:
        """追加一条平台账本记录并提交，返回带记录编号与时间的条目。"""
        detail = {"explanation": entry.explanation}
        row = PlatformLedgerModel(
            module_key=entry.module_key,
            action_key=entry.action_key,
            amount=str(entry.amount),
            agent=entry.agent,
            target=entry.target,
            risk_level=entry.risk_level.value,
            decision=entry.decision.value,
            approval_required=entry.approval_required,
            required_approvers_json=json.dumps(list(entry.required_approvers), ensure_ascii=False),
            autonomy_level=entry.autonomy_level.value,
            policy_autonomy_level=entry.policy_autonomy_level.value,
            autonomy_overridden=entry.autonomy_overridden,
            policy_version=entry.policy_version,
            detail_json=json.dumps(detail, ensure_ascii=False),
            created_at=_naive_utc(entry.created_at),
        )
        self._session.add(row)
        self._session.commit()
        self._session.refresh(row)
        return _to_ledger(row)

    def list_platform_ledger(
        self,
        *,
        module_key: str | None = None,
        action_key: str | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> list[LedgerEntry]:
        """按模块/动作/日期（UTC 日期闭区间）查询平台账本。"""
        stmt = select(PlatformLedgerModel)
        if module_key:
            stmt = stmt.where(PlatformLedgerModel.module_key == module_key)
        if action_key:
            stmt = stmt.where(PlatformLedgerModel.action_key == action_key)
        if start_date:
            stmt = stmt.where(PlatformLedgerModel.created_at >= _date_start(start_date))
        if end_date:
            stmt = stmt.where(
                PlatformLedgerModel.created_at < _date_start(end_date + timedelta(days=1))
            )
        rows = self._session.execute(
            stmt.order_by(PlatformLedgerModel.created_at.desc(), PlatformLedgerModel.id.desc())
        ).scalars().all()
        return [_to_ledger(row) for row in rows]

    def list_legacy_ledger(
        self,
        *,
        module_key: str | None = None,
        action_key: str | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> list[LedgerEntry]:
        """只读查询供应链 action_ledger 中 object_type=control_plane 的记录并映射。"""
        stmt = select(ActionLedgerModel).where(ActionLedgerModel.object_type == "control_plane")
        if start_date:
            stmt = stmt.where(ActionLedgerModel.created_at >= _date_start(start_date))
        if end_date:
            stmt = stmt.where(
                ActionLedgerModel.created_at < _date_start(end_date + timedelta(days=1))
            )
        rows = self._session.execute(
            stmt.order_by(ActionLedgerModel.created_at.desc(), ActionLedgerModel.id.desc())
        ).scalars().all()
        entries: list[LedgerEntry] = []
        for row in rows:
            entry = _to_legacy_entry(row)
            if entry is None:
                continue
            if module_key and entry.module_key != module_key:
                continue
            if action_key and entry.action_key != action_key:
                continue
            entries.append(entry)
        return entries

