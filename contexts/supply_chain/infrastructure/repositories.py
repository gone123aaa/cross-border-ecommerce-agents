"""控制面 SQLAlchemy 仓储实现：实现领域 ports 中的用户、草稿、采购单、审批、
动作账本、运行记录/检查点、幂等键与策略版本仓储端口。

ORM 行使用普通字符串存储枚举，本层负责领域枚举与字符串的互转，并把 SQLite
读出的 naive 时间统一还原为带时区的 UTC 时间。写操作在仓储内提交，便于跨会话读取。
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from contexts.supply_chain.domain.models import (
    ActionLedgerEntry,
    ActionType,
    Approval,
    ApprovalRoute,
    ApprovalStatus,
    ArrivalStatus,
    AutonomyLevel,
    Draft,
    DraftStatus,
    IdempotencyConflictError,
    IdempotencyRecord,
    LedgerAggregate,
    LedgerFilter,
    Permission,
    PermissionDenied,
    PolicyDecision,
    PolicyThresholds,
    PolicyVersion,
    PurchaseOrder,
    PurchaseOrderStatus,
    ReplenishmentItemStatus,
    ReplenishmentScan,
    ReplenishmentScanItem,
    ReplenishmentScanSchedule,
    ReplenishmentScanStatus,
    RiskLevel,
    Role,
    Run,
    RunCheckpoint,
    RunStatus,
    ScanTrigger,
    StopReason,
    User,
)
from contexts.supply_chain.domain.rules import check_permission
from shared.infrastructure.db.base import utcnow
from shared.infrastructure.db.models.platform_control import PlatformPolicyModel
from shared.infrastructure.db.models.supply_chain import (
    ActionLedgerModel,
    ApprovalModel,
    DraftModel,
    IdempotencyKeyModel,
    PolicyVersionModel,
    PurchaseOrderModel,
    ReplenishmentScanItemModel,
    ReplenishmentScanModel,
    ReplenishmentScanScheduleModel,
    RunCheckpointModel,
    RunModel,
    UserModel,
)


def _as_utc(value: datetime | None) -> datetime | None:
    """把 SQLite 读出的 naive 时间还原为 UTC 带时区时间；None 原样返回。"""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _commit(session: Session) -> None:
    """提交事务；违反唯一约束等完整性错误回滚并转换为 ValueError。"""
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise ValueError("integrity constraint violated") from exc


# ---------------------------------------------------------------------------
# 用户
# ---------------------------------------------------------------------------


def _user_to_domain(row: UserModel) -> User:
    return User(
        username=row.username,
        password_hash=row.password_hash,
        role=Role(row.role),
        display_name=row.display_name,
        user_id=row.id,
        created_at=_as_utc(row.created_at),
    )


class SqlUserRepository:
    """用户仓储：按用户名查询、新增与列出账号。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_username(self, username: str) -> User | None:
        """按用户名查询用户，不存在返回 None。"""
        row = self._session.scalar(select(UserModel).where(UserModel.username == username))
        return _user_to_domain(row) if row is not None else None

    def insert(self, user: User) -> User:
        """新增用户；用户名重复抛 ValueError。"""
        if self.get_by_username(user.username) is not None:
            raise ValueError(f"duplicate username: {user.username}")
        row = UserModel(
            username=user.username,
            password_hash=user.password_hash,
            role=user.role.value,
            display_name=user.display_name,
            created_at=user.created_at or utcnow(),
        )
        self._session.add(row)
        _commit(self._session)
        self._session.refresh(row)
        return _user_to_domain(row)

    def list(self) -> list[User]:
        """按主键顺序列出全部用户。"""
        rows = self._session.scalars(select(UserModel).order_by(UserModel.id)).all()
        return [_user_to_domain(row) for row in rows]


# ---------------------------------------------------------------------------
# 补货草稿
# ---------------------------------------------------------------------------


def _draft_to_domain(row: DraftModel) -> Draft:
    return Draft(
        draft_id=row.id,
        sku=row.sku,
        supplier_id=row.supplier_id,
        quantity=row.quantity,
        unit_cost=Decimal(row.unit_cost),
        cargo_value=Decimal(row.cargo_value),
        currency=row.currency,
        status=DraftStatus(row.status),
        idempotency_key=row.idempotency_key,
        created_by=row.created_by,
        run_id=row.run_id,
        created_at=_as_utc(row.created_at),
    )


class SqlDraftRepository:
    """补货草稿仓储：按 ID/幂等键查询、列表与新增或覆盖保存。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, draft_id: str) -> Draft | None:
        """按草稿 ID 查询，不存在返回 None。"""
        row = self._session.get(DraftModel, draft_id)
        return _draft_to_domain(row) if row is not None else None

    def list(self) -> list[Draft]:
        """按创建时间与 ID 列出全部草稿。"""
        rows = self._session.scalars(
            select(DraftModel).order_by(DraftModel.created_at, DraftModel.id)
        ).all()
        return [_draft_to_domain(row) for row in rows]

    def find_by_idempotency_key(self, key: str) -> Draft | None:
        """按幂等键查询草稿，不存在返回 None。"""
        row = self._session.scalar(
            select(DraftModel).where(DraftModel.idempotency_key == key)
        )
        return _draft_to_domain(row) if row is not None else None

    def save(self, draft: Draft) -> Draft:
        """新增或覆盖保存草稿；不同草稿复用同一幂等键抛 ValueError。"""
        row = self._session.get(DraftModel, draft.draft_id)
        if row is None:
            row = DraftModel(
                id=draft.draft_id,
                created_at=draft.created_at or utcnow(),
            )
            self._session.add(row)
        row.run_id = draft.run_id
        row.sku = draft.sku
        row.supplier_id = draft.supplier_id
        row.quantity = draft.quantity
        row.unit_cost = draft.unit_cost
        row.cargo_value = draft.cargo_value
        row.currency = draft.currency
        row.status = draft.status.value
        row.idempotency_key = draft.idempotency_key
        row.created_by = draft.created_by
        _commit(self._session)
        self._session.refresh(row)
        return _draft_to_domain(row)


# ---------------------------------------------------------------------------
# 采购订单
# ---------------------------------------------------------------------------


def _po_to_domain(row: PurchaseOrderModel) -> PurchaseOrder:
    return PurchaseOrder(
        po_id=row.id,
        sku=row.sku,
        supplier_id=row.supplier_id,
        quantity=row.quantity,
        unit_cost=Decimal(row.unit_cost),
        cargo_value=Decimal(row.cargo_value),
        currency=row.currency,
        approval_route=ApprovalRoute(row.approval_route),
        policy_version=row.policy_version,
        idempotency_key=row.idempotency_key,
        order_date=row.order_date,
        status=PurchaseOrderStatus(row.status),
        po_no=row.po_no,
        reversible=bool(row.reversible),
        draft_id=row.draft_id,
        erp_receipt_json=row.erp_receipt_json,
        eta=row.eta,
        arrival_status=ArrivalStatus(row.arrival_status) if row.arrival_status else None,
        created_at=_as_utc(row.created_at),
        updated_at=_as_utc(row.updated_at),
    )


class SqlPurchaseOrderRepository:
    """采购订单仓储：按 ID/PO 号查询、按 SKU 列表与新增或覆盖保存。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, po_id: str) -> PurchaseOrder | None:
        """按订单 ID 查询，不存在返回 None。"""
        row = self._session.get(PurchaseOrderModel, po_id)
        return _po_to_domain(row) if row is not None else None

    def list(self, *, sku: str | None = None) -> list[PurchaseOrder]:
        """列出采购订单，可按 SKU 过滤。"""
        stmt = select(PurchaseOrderModel)
        if sku is not None:
            stmt = stmt.where(PurchaseOrderModel.sku == sku)
        rows = self._session.scalars(
            stmt.order_by(PurchaseOrderModel.created_at, PurchaseOrderModel.id)
        ).all()
        return [_po_to_domain(row) for row in rows]

    def save(self, order: PurchaseOrder) -> PurchaseOrder:
        """新增或覆盖保存采购订单并刷新 updated_at。"""
        row = self._session.get(PurchaseOrderModel, order.po_id)
        if row is None:
            row = PurchaseOrderModel(
                id=order.po_id,
                created_at=order.created_at or utcnow(),
            )
            self._session.add(row)
        row.po_no = order.po_no
        row.draft_id = order.draft_id
        row.sku = order.sku
        row.supplier_id = order.supplier_id
        row.quantity = order.quantity
        row.unit_cost = order.unit_cost
        row.cargo_value = order.cargo_value
        row.currency = order.currency
        row.approval_route = order.approval_route.value
        row.status = order.status.value
        row.reversible = order.reversible
        row.erp_receipt_json = order.erp_receipt_json
        row.idempotency_key = order.idempotency_key
        row.policy_version = order.policy_version
        row.eta = order.eta
        row.arrival_status = order.arrival_status.value if order.arrival_status else None
        row.order_date = order.order_date
        row.updated_at = utcnow()
        _commit(self._session)
        self._session.refresh(row)
        return _po_to_domain(row)

    def find_by_po_no(self, po_no: str) -> PurchaseOrder | None:
        """按 ERP PO 号查询采购订单，不存在返回 None。"""
        row = self._session.scalar(
            select(PurchaseOrderModel).where(PurchaseOrderModel.po_no == po_no)
        )
        return _po_to_domain(row) if row is not None else None


# ---------------------------------------------------------------------------
# 审批
# ---------------------------------------------------------------------------


def _approval_to_domain(row: ApprovalModel) -> Approval:
    return Approval(
        approval_id=row.id,
        po_id=row.po_id or "",
        route=ApprovalRoute(row.route),
        policy_version=row.policy_version,
        status=ApprovalStatus(row.status),
        required_approvers=tuple(json.loads(row.required_roles_json)),
        decided_by=row.approved_by,
        decided_at=_as_utc(row.decided_at),
        created_at=_as_utc(row.created_at),
    )


class SqlApprovalRepository:
    """审批仓储：按 ID/订单查询、列表与新增或覆盖保存。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, approval_id: str) -> Approval | None:
        """按审批单 ID 查询，不存在返回 None。"""
        row = self._session.get(ApprovalModel, approval_id)
        return _approval_to_domain(row) if row is not None else None

    def list(self) -> list[Approval]:
        """按创建时间与 ID 列出全部审批单。"""
        rows = self._session.scalars(
            select(ApprovalModel).order_by(ApprovalModel.created_at, ApprovalModel.id)
        ).all()
        return [_approval_to_domain(row) for row in rows]

    def save(self, approval: Approval) -> Approval:
        """新增或覆盖保存审批单（含状态、审批人与决定时间）。"""
        row = self._session.get(ApprovalModel, approval.approval_id)
        if row is None:
            row = ApprovalModel(
                id=approval.approval_id,
                draft_id=None,
                created_at=approval.created_at or utcnow(),
            )
            self._session.add(row)
        row.po_id = approval.po_id or None
        row.route = approval.route.value
        row.policy_version = approval.policy_version
        row.status = approval.status.value
        row.required_roles_json = json.dumps(
            list(approval.required_approvers), ensure_ascii=False
        )
        row.approved_by = approval.decided_by
        row.decided_at = approval.decided_at
        _commit(self._session)
        self._session.refresh(row)
        return _approval_to_domain(row)

    def find_by_po(self, po_id: str) -> list[Approval]:
        """查询某采购订单关联的全部审批单。"""
        rows = self._session.scalars(
            select(ApprovalModel)
            .where(ApprovalModel.po_id == po_id)
            .order_by(ApprovalModel.created_at, ApprovalModel.id)
        ).all()
        return [_approval_to_domain(row) for row in rows]


# ---------------------------------------------------------------------------
# 动作账本
# ---------------------------------------------------------------------------


def _ledger_to_domain(row: ActionLedgerModel) -> ActionLedgerEntry:
    return ActionLedgerEntry(
        action_type=ActionType(row.action_type),
        object_type=row.object_type,
        object_id=row.object_id,
        result=row.result,
        record_id=row.id,
        risk_level=RiskLevel(row.risk_level) if row.risk_level else None,
        approval_id=row.approval_id,
        idempotency_key=row.idempotency_key,
        policy_version=row.policy_version,
        detail_json=row.detail_json,
        created_at=_as_utc(row.created_at),
    )


def _ledger_conditions(filters: LedgerFilter) -> list[object]:
    """把账本过滤条件转换为 SQL 条件列表；时间区间仅作用于 created_at。"""
    conditions: list[object] = []
    if filters.action_type is not None:
        conditions.append(ActionLedgerModel.action_type == filters.action_type.value)
    if filters.risk_level is not None:
        conditions.append(ActionLedgerModel.risk_level == filters.risk_level.value)
    if filters.result is not None:
        conditions.append(ActionLedgerModel.result == filters.result)
    if filters.object_type is not None:
        conditions.append(ActionLedgerModel.object_type == filters.object_type)
    if filters.object_id is not None:
        conditions.append(ActionLedgerModel.object_id == filters.object_id)
    if filters.start_date is not None:
        conditions.append(
            ActionLedgerModel.created_at >= datetime.combine(filters.start_date, time.min)
        )
    if filters.end_date is not None:
        # 闭区间：小于结束日次日 00:00，覆盖结束日全天。
        next_day = datetime.combine(filters.end_date + timedelta(days=1), time.min)
        conditions.append(ActionLedgerModel.created_at < next_day)
    return conditions


class SqlActionLedgerRepository:
    """动作账本仓储：追加记录、多维过滤查询与聚合。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def append(self, entry: ActionLedgerEntry) -> ActionLedgerEntry:
        """追加一条动作账本记录并返回带记录 ID 的结果。"""
        row = ActionLedgerModel(
            action_type=entry.action_type.value,
            object_type=entry.object_type,
            object_id=entry.object_id,
            risk_level=entry.risk_level.value if entry.risk_level is not None else None,
            result=entry.result,
            approval_id=entry.approval_id,
            idempotency_key=entry.idempotency_key,
            policy_version=entry.policy_version,
            detail_json=entry.detail_json,
            created_at=entry.created_at or utcnow(),
        )
        self._session.add(row)
        _commit(self._session)
        self._session.refresh(row)
        return _ledger_to_domain(row)

    def query(self, filters: LedgerFilter) -> list[ActionLedgerEntry]:
        """按过滤条件查询账本记录，按 created_at、ID 升序。"""
        conditions = _ledger_conditions(filters)
        rows = self._session.scalars(
            select(ActionLedgerModel)
            .where(*conditions)
            .order_by(ActionLedgerModel.created_at, ActionLedgerModel.id)
        ).all()
        return [_ledger_to_domain(row) for row in rows]

    def aggregate(self, filters: LedgerFilter) -> LedgerAggregate:
        """按过滤条件聚合总数、按结果计数与按风险计数（无风险记 unknown）。"""
        conditions = _ledger_conditions(filters)
        total = self._session.scalar(
            select(func.count()).select_from(ActionLedgerModel).where(*conditions)
        )
        result_rows = self._session.execute(
            select(ActionLedgerModel.result, func.count())
            .where(*conditions)
            .group_by(ActionLedgerModel.result)
        ).all()
        risk_rows = self._session.execute(
            select(ActionLedgerModel.risk_level, func.count())
            .where(*conditions)
            .group_by(ActionLedgerModel.risk_level)
        ).all()
        by_result = {str(result): int(count) for result, count in result_rows}
        by_risk = {(str(risk) if risk else "unknown"): int(count) for risk, count in risk_rows}
        return LedgerAggregate(
            total=int(total or 0),
            by_result=by_result,
            by_risk=by_risk,
        )


# ---------------------------------------------------------------------------
# 运行记录与检查点
# ---------------------------------------------------------------------------


def _run_to_domain(row: RunModel) -> Run:
    return Run(
        run_id=row.id,
        sku=row.sku,
        as_of=row.as_of,
        idempotency_key=row.idempotency_key,
        status=RunStatus(row.status),
        stop_reason=StopReason(row.stop_reason) if row.stop_reason else None,
        decision_json=row.decision_json,
        supplier_json=row.supplier_json,
        approval_route=ApprovalRoute(row.approval_route) if row.approval_route else None,
        explanation=row.explanation,
        created_by=row.created_by,
        created_at=_as_utc(row.created_at),
        updated_at=_as_utc(row.updated_at),
        llm_explanation_json=row.llm_explanation_json,
    )


def _checkpoint_to_domain(row: RunCheckpointModel) -> RunCheckpoint:
    return RunCheckpoint(
        run_id=row.run_id,
        step=row.step,
        payload_json=row.payload_json,
        checkpoint_id=row.id,
        created_at=_as_utc(row.created_at),
    )


class SqlRunRepository:
    """运行记录仓储：运行记录与检查点的保存、读取。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, run_id: str) -> Run | None:
        """按运行 ID 查询，不存在返回 None。"""
        row = self._session.get(RunModel, run_id)
        return _run_to_domain(row) if row is not None else None

    def list(self) -> list[Run]:
        """按创建时间与 ID 列出全部运行记录。"""
        rows = self._session.scalars(
            select(RunModel).order_by(RunModel.created_at, RunModel.id)
        ).all()
        return [_run_to_domain(row) for row in rows]

    def save(self, run: Run) -> Run:
        """新增或覆盖保存运行记录并刷新 updated_at。"""
        row = self._session.get(RunModel, run.run_id)
        if row is None:
            row = RunModel(
                id=run.run_id,
                created_at=run.created_at or utcnow(),
            )
            self._session.add(row)
        row.sku = run.sku
        row.as_of = run.as_of
        row.idempotency_key = run.idempotency_key
        row.status = run.status.value
        row.stop_reason = run.stop_reason.value if run.stop_reason is not None else None
        row.decision_json = run.decision_json
        row.supplier_json = run.supplier_json
        row.approval_route = run.approval_route.value if run.approval_route is not None else None
        row.explanation = run.explanation
        row.llm_explanation_json = run.llm_explanation_json
        row.created_by = run.created_by
        row.updated_at = utcnow()
        _commit(self._session)
        self._session.refresh(row)
        return _run_to_domain(row)

    def save_checkpoint(self, checkpoint: RunCheckpoint) -> RunCheckpoint:
        """保存运行检查点并返回带检查点 ID 的结果。"""
        row = RunCheckpointModel(
            run_id=checkpoint.run_id,
            step=checkpoint.step,
            payload_json=checkpoint.payload_json,
            created_at=checkpoint.created_at or utcnow(),
        )
        self._session.add(row)
        _commit(self._session)
        self._session.refresh(row)
        return _checkpoint_to_domain(row)

    def get_checkpoint(self, run_id: str) -> RunCheckpoint | None:
        """取运行的最新检查点（按检查点 ID 倒序），不存在返回 None。"""
        row = self._session.scalar(
            select(RunCheckpointModel)
            .where(RunCheckpointModel.run_id == run_id)
            .order_by(RunCheckpointModel.id.desc())
            .limit(1)
        )
        return _checkpoint_to_domain(row) if row is not None else None


# ---------------------------------------------------------------------------
# 幂等键
# ---------------------------------------------------------------------------


def _idempotency_to_domain(row: IdempotencyKeyModel) -> IdempotencyRecord:
    return IdempotencyRecord(
        key=row.key,
        payload_hash=row.payload_hash,
        ref_type=row.ref_type,
        ref_id=row.ref_id,
        scope=row.scope,
        created_at=_as_utc(row.created_at),
    )


class SqlIdempotencyKeyRepository:
    """幂等键仓储：查询与登记（同键同载荷幂等、同键异载荷冲突）。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, key: str) -> IdempotencyRecord | None:
        """按幂等键查询记录，不存在返回 None。"""
        row = self._session.get(IdempotencyKeyModel, key)
        return _idempotency_to_domain(row) if row is not None else None

    def insert(self, record: IdempotencyRecord) -> IdempotencyRecord:
        """登记幂等键；已存在时同载荷返回已有记录，异载荷抛 IdempotencyConflictError。"""
        existing = self._session.get(IdempotencyKeyModel, record.key)
        if existing is not None:
            if existing.payload_hash == record.payload_hash:
                return _idempotency_to_domain(existing)
            raise IdempotencyConflictError(record.key)
        row = IdempotencyKeyModel(
            key=record.key,
            scope=record.scope,
            payload_hash=record.payload_hash,
            ref_type=record.ref_type,
            ref_id=record.ref_id,
            created_at=record.created_at or utcnow(),
        )
        self._session.add(row)
        _commit(self._session)
        self._session.refresh(row)
        return _idempotency_to_domain(row)


# ---------------------------------------------------------------------------
# 策略版本（含全局实时自治开关）
# ---------------------------------------------------------------------------


def _policy_config_json(version: PolicyVersion) -> str:
    """把策略版本序列化为 thresholds_json（金额档位 + 自治配置）。"""
    return json.dumps(
        {
            "auto_limit": str(version.thresholds.auto_limit),
            "approval_limit": str(version.thresholds.approval_limit),
            "autonomy_level": version.autonomy_level.value,
        },
        ensure_ascii=False,
    )


def _policy_to_domain(row: PolicyVersionModel) -> PolicyVersion:
    config = json.loads(row.thresholds_json)
    thresholds = PolicyThresholds(
        auto_limit=Decimal(str(config.get("auto_limit", "10000"))),
        approval_limit=Decimal(str(config.get("approval_limit", "500000"))),
    )
    autonomy = AutonomyLevel(config.get("autonomy_level", AutonomyLevel.AUTO.value))
    return PolicyVersion(
        version=row.version,
        thresholds=thresholds,
        autonomy_level=autonomy,
    )


class SqlPolicyVersionRepository:
    """策略版本仓储：读取当前版本、列表、登记、激活、回滚与实时切换自治档。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def _active_row(self) -> PolicyVersionModel | None:
        return self._session.scalar(
            select(PolicyVersionModel)
            .where(PolicyVersionModel.is_active.is_(True))
            .order_by(PolicyVersionModel.id)
            .limit(1)
        )

    def _row_by_version(self, version: str) -> PolicyVersionModel | None:
        return self._session.scalar(
            select(PolicyVersionModel).where(PolicyVersionModel.version == version)
        )

    def get_active(self) -> PolicyVersion:
        """返回当前生效的策略版本；不存在时抛 ValueError。"""
        row = self._active_row()
        if row is None:
            raise ValueError("no active policy version")
        return _policy_to_domain(row)

    def list(self) -> list[PolicyVersion]:
        """按主键顺序列出全部策略版本。"""
        rows = self._session.scalars(
            select(PolicyVersionModel).order_by(PolicyVersionModel.id)
        ).all()
        return [_policy_to_domain(row) for row in rows]

    def register(self, version: PolicyVersion) -> PolicyVersion:
        """登记新策略版本（不自动激活）；版本号重复抛 ValueError。"""
        if self._row_by_version(version.version) is not None:
            raise ValueError(f"duplicate policy version: {version.version}")
        row = PolicyVersionModel(
            version=version.version,
            thresholds_json=_policy_config_json(version),
            is_active=False,
            created_at=utcnow(),
        )
        self._session.add(row)
        _commit(self._session)
        self._session.refresh(row)
        return _policy_to_domain(row)

    def _switch_active(self, version: str, *, role: Role) -> PolicyVersion:
        """权限校验后切换当前生效版本（仅保留一个 is_active），并同步平台生效标记。"""
        check_permission(role, Permission.ROLLBACK_POLICY)
        row = self._row_by_version(version)
        if row is None:
            raise ValueError(f"unknown policy version: {version}")
        active_rows = self._session.scalars(
            select(PolicyVersionModel).where(PolicyVersionModel.is_active.is_(True))
        ).all()
        for other in active_rows:
            other.is_active = False
        row.is_active = True
        # 平台控制面存在同名版本时同步生效标记，保证双表口径一致。
        target_platform = self._session.scalar(
            select(PlatformPolicyModel).where(
                PlatformPolicyModel.module_key == "supply_chain",
                PlatformPolicyModel.version == version,
            )
        )
        if target_platform is not None:
            platform_rows = self._session.scalars(
                select(PlatformPolicyModel).where(
                    PlatformPolicyModel.module_key == "supply_chain"
                )
            ).all()
            for other in platform_rows:
                other.is_active = False
            target_platform.is_active = True
        _commit(self._session)
        self._session.refresh(row)
        return _policy_to_domain(row)

    def activate(self, version: str, *, role: Role) -> PolicyVersion:
        """激活指定已登记版本（要求 planner 权限）。"""
        return self._switch_active(version, role=role)

    def rollback(self, version: str, *, role: Role) -> PolicyVersion:
        """回滚到指定已登记版本（要求 planner 权限），恢复该版本自身阈值与自治档。"""
        return self._switch_active(version, role=role)

    def set_autonomy(self, level: AutonomyLevel, *, role: Role) -> PolicyVersion:
        """实时切换当前生效版本的全局默认自治档并持久化到 thresholds_json。"""
        check_permission(role, Permission.CONFIGURE_AUTONOMY)
        if not isinstance(level, AutonomyLevel):
            raise ValueError("level must be an AutonomyLevel")
        row = self._active_row()
        if row is None:
            raise ValueError("no active policy version")
        current = _policy_to_domain(row)
        updated = PolicyVersion(
            version=current.version,
            thresholds=current.thresholds,
            autonomy_level=level,
        )
        row.thresholds_json = _policy_config_json(updated)
        platform_active = self._session.scalar(
            select(PlatformPolicyModel)
            .where(
                PlatformPolicyModel.module_key == "supply_chain",
                PlatformPolicyModel.is_active.is_(True),
            )
            .order_by(PlatformPolicyModel.id.desc())
            .limit(1)
        )
        if platform_active is not None:
            platform_active.autonomy_level = level.value
        _commit(self._session)
        self._session.refresh(row)
        return _policy_to_domain(row)


# ---------------------------------------------------------------------------
# 补货扫描批次与明细
# ---------------------------------------------------------------------------


def _scan_to_domain(row: ReplenishmentScanModel) -> ReplenishmentScan:
    """把扫描批次 ORM 行还原为领域对象。"""
    return ReplenishmentScan(
        scan_id=row.id,
        as_of=row.as_of,
        status=ReplenishmentScanStatus(row.status),
        trigger=ScanTrigger(row.trigger),
        triggered_by=row.triggered_by,
        params_json=row.params_json,
        scanned_count=row.scanned_count,
        suggested_count=row.suggested_count,
        no_replenishment_count=row.no_replenishment_count,
        stopped_count=row.stopped_count,
        failed_count=row.failed_count,
        error_message=row.error_message,
        started_at=_as_utc(row.started_at),
        finished_at=_as_utc(row.finished_at),
        created_at=_as_utc(row.created_at),
    )


def _scan_item_to_domain(row: ReplenishmentScanItemModel) -> ReplenishmentScanItem:
    """把扫描明细 ORM 行还原为领域对象（空枚举列保持 None）。"""
    return ReplenishmentScanItem(
        scan_id=row.scan_id,
        sku=row.sku,
        as_of=row.as_of,
        status=ReplenishmentItemStatus(row.status),
        stop_reason=StopReason(row.stop_reason) if row.stop_reason else None,
        error_message=row.error_message,
        explanation=row.explanation,
        decision_json=row.decision_json,
        supplier_json=row.supplier_json,
        policy_decision=PolicyDecision(row.policy_decision) if row.policy_decision else None,
        autonomy_level=AutonomyLevel(row.autonomy_level) if row.autonomy_level else None,
        policy_version=row.policy_version,
        risk_level=RiskLevel(row.risk_level) if row.risk_level else None,
        approval_route=ApprovalRoute(row.approval_route) if row.approval_route else None,
        recommended_supplier=row.recommended_supplier,
        suggested_qty=row.suggested_qty,
        reference_suggested_qty=row.reference_suggested_qty,
        reference_daily_sales=row.reference_daily_sales,
        urgency=row.urgency,
        status_text=row.status_text,
        suggested_purchase_date=row.suggested_purchase_date,
        item_id=row.id,
        created_at=_as_utc(row.created_at),
    )


class SqlReplenishmentScanRepository:
    """补货扫描仓储：批次保存/查询、明细批量保存与查询、遗留运行批次清理。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_scan(self, scan_id: str) -> ReplenishmentScan | None:
        """按扫描 ID 查询批次，不存在返回 None。"""
        row = self._session.get(ReplenishmentScanModel, scan_id)
        return _scan_to_domain(row) if row is not None else None

    def get_latest_completed_scan(self) -> ReplenishmentScan | None:
        """返回最近一次成功主扫描批次（优先排除失败重试补充批次，按完成时间倒序）。"""
        base = select(ReplenishmentScanModel).where(
            ReplenishmentScanModel.status == ReplenishmentScanStatus.COMPLETED.value
        )
        row = self._session.scalar(
            base.where(ReplenishmentScanModel.trigger != ScanTrigger.RETRY.value)
            .order_by(
                ReplenishmentScanModel.finished_at.desc(),
                ReplenishmentScanModel.created_at.desc(),
                ReplenishmentScanModel.id.desc(),
            )
            .limit(1)
        )
        if row is None:
            # 仅存在 retry 批次时回退到最近的 completed 批次。
            row = self._session.scalar(
                base.order_by(
                    ReplenishmentScanModel.finished_at.desc(),
                    ReplenishmentScanModel.created_at.desc(),
                    ReplenishmentScanModel.id.desc(),
                ).limit(1)
            )
        return _scan_to_domain(row) if row is not None else None

    def get_running_scan(self) -> ReplenishmentScan | None:
        """返回当前运行中批次（按开始时间与 ID 倒序），不存在返回 None。"""
        row = self._session.scalar(
            select(ReplenishmentScanModel)
            .where(ReplenishmentScanModel.status == ReplenishmentScanStatus.RUNNING.value)
            .order_by(
                ReplenishmentScanModel.started_at.desc(),
                ReplenishmentScanModel.id.desc(),
            )
            .limit(1)
        )
        return _scan_to_domain(row) if row is not None else None

    def save_scan(self, scan: ReplenishmentScan) -> ReplenishmentScan:
        """新增或覆盖保存扫描批次并返回持久化结果。"""
        row = self._session.get(ReplenishmentScanModel, scan.scan_id)
        if row is None:
            row = ReplenishmentScanModel(
                id=scan.scan_id,
                created_at=scan.created_at or utcnow(),
            )
            self._session.add(row)
        row.as_of = scan.as_of
        row.status = scan.status.value
        row.trigger = scan.trigger.value
        row.triggered_by = scan.triggered_by
        row.params_json = scan.params_json
        row.scanned_count = scan.scanned_count
        row.suggested_count = scan.suggested_count
        row.no_replenishment_count = scan.no_replenishment_count
        row.stopped_count = scan.stopped_count
        row.failed_count = scan.failed_count
        row.error_message = scan.error_message
        row.started_at = scan.started_at or utcnow()
        row.finished_at = scan.finished_at
        _commit(self._session)
        self._session.refresh(row)
        return _scan_to_domain(row)

    def save_items(self, items: Sequence[ReplenishmentScanItem]) -> None:
        """批量保存扫描明细；同批次 SKU 重复触发唯一约束并转换为 ValueError。"""
        now = utcnow()
        for item in items:
            self._session.add(
                ReplenishmentScanItemModel(
                    scan_id=item.scan_id,
                    sku=item.sku,
                    as_of=item.as_of,
                    status=item.status.value,
                    stop_reason=item.stop_reason.value if item.stop_reason else None,
                    error_message=item.error_message,
                    explanation=item.explanation,
                    decision_json=item.decision_json,
                    supplier_json=item.supplier_json,
                    policy_decision=(
                        item.policy_decision.value if item.policy_decision else None
                    ),
                    autonomy_level=(
                        item.autonomy_level.value if item.autonomy_level else None
                    ),
                    policy_version=item.policy_version,
                    risk_level=item.risk_level.value if item.risk_level else None,
                    approval_route=(
                        item.approval_route.value if item.approval_route else None
                    ),
                    recommended_supplier=item.recommended_supplier,
                    suggested_qty=item.suggested_qty,
                    reference_suggested_qty=item.reference_suggested_qty,
                    reference_daily_sales=item.reference_daily_sales,
                    urgency=item.urgency,
                    status_text=item.status_text,
                    suggested_purchase_date=item.suggested_purchase_date,
                    created_at=item.created_at or now,
                )
            )
        _commit(self._session)

    def get_item(self, scan_id: str, sku: str) -> ReplenishmentScanItem | None:
        """按批次与 SKU 查询单条明细，不存在返回 None。"""
        row = self._session.scalar(
            select(ReplenishmentScanItemModel).where(
                ReplenishmentScanItemModel.scan_id == scan_id,
                ReplenishmentScanItemModel.sku == sku,
            )
        )
        return _scan_item_to_domain(row) if row is not None else None

    def list_items(
        self,
        scan_id: str,
        *,
        status: ReplenishmentItemStatus | None = None,
        has_decision: bool = False,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[ReplenishmentScanItem]:
        """按批次列出明细（按写入顺序），可按状态/是否有决策结果过滤并分页。"""
        statement = select(ReplenishmentScanItemModel).where(
            ReplenishmentScanItemModel.scan_id == scan_id
        )
        if status is not None:
            statement = statement.where(ReplenishmentScanItemModel.status == status.value)
        if has_decision:
            statement = statement.where(
                ReplenishmentScanItemModel.decision_json.is_not(None)
            )
        statement = statement.order_by(ReplenishmentScanItemModel.id)
        if offset and offset > 0:
            statement = statement.offset(offset)
        if limit is not None:
            statement = statement.limit(max(0, limit))
        rows = self._session.scalars(statement).all()
        return [_scan_item_to_domain(row) for row in rows]

    def list_scans(
        self, *, limit: int, offset: int = 0
    ) -> list[ReplenishmentScan]:
        """按开始时间与 ID 倒序分页列出扫描批次。"""
        rows = self._session.scalars(
            select(ReplenishmentScanModel)
            .order_by(
                ReplenishmentScanModel.started_at.desc(),
                ReplenishmentScanModel.id.desc(),
            )
            .offset(max(0, offset))
            .limit(max(0, limit))
        ).all()
        return [_scan_to_domain(row) for row in rows]

    def count_scans(self) -> int:
        """返回扫描批次总数。"""
        total = self._session.scalar(
            select(func.count()).select_from(ReplenishmentScanModel)
        )
        return int(total or 0)

    def count_items(
        self,
        scan_id: str,
        *,
        status: ReplenishmentItemStatus | None = None,
        has_decision: bool = False,
    ) -> int:
        """统计批次明细数量，可按状态/是否有决策结果过滤。"""
        statement = (
            select(func.count())
            .select_from(ReplenishmentScanItemModel)
            .where(ReplenishmentScanItemModel.scan_id == scan_id)
        )
        if status is not None:
            statement = statement.where(ReplenishmentScanItemModel.status == status.value)
        if has_decision:
            statement = statement.where(
                ReplenishmentScanItemModel.decision_json.is_not(None)
            )
        total = self._session.scalar(statement)
        return int(total or 0)

    def delete_scan(self, scan_id: str) -> bool:
        """删除批次及其全部明细；批次不存在返回 False。"""
        row = self._session.get(ReplenishmentScanModel, scan_id)
        if row is None:
            return False
        self._session.execute(
            delete(ReplenishmentScanItemModel).where(
                ReplenishmentScanItemModel.scan_id == scan_id
            )
        )
        self._session.delete(row)
        _commit(self._session)
        return True

    def mark_running_scans_failed(self, message: str) -> int:
        """把遗留运行中批次标记为失败并记录原因，返回受影响批次数。"""
        rows = self._session.scalars(
            select(ReplenishmentScanModel).where(
                ReplenishmentScanModel.status == ReplenishmentScanStatus.RUNNING.value
            )
        ).all()
        now = utcnow()
        for row in rows:
            row.status = ReplenishmentScanStatus.FAILED.value
            row.error_message = message
            row.finished_at = now
        if rows:
            _commit(self._session)
        return len(rows)


def _schedule_to_domain(row: ReplenishmentScanScheduleModel) -> ReplenishmentScanSchedule:
    """把定时扫描配置 ORM 行还原为领域对象。"""
    return ReplenishmentScanSchedule(
        schedule_id=row.id,
        enabled=bool(row.enabled),
        daily_time=row.daily_time,
        as_of=row.as_of,
        updated_by=row.updated_by,
        updated_at=_as_utc(row.updated_at),
    )


class SqlReplenishmentScanScheduleRepository:
    """补货定时扫描配置仓储：单行配置读取与保存。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_schedule(self) -> ReplenishmentScanSchedule | None:
        """读取 default 定时配置；不存在返回 None。"""
        row = self._session.get(ReplenishmentScanScheduleModel, "default")
        return _schedule_to_domain(row) if row is not None else None

    def save_schedule(
        self, schedule: ReplenishmentScanSchedule
    ) -> ReplenishmentScanSchedule:
        """新增或覆盖保存定时配置并返回持久化结果。"""
        row = self._session.get(
            ReplenishmentScanScheduleModel, schedule.schedule_id
        )
        if row is None:
            row = ReplenishmentScanScheduleModel(id=schedule.schedule_id)
            self._session.add(row)
        row.enabled = bool(schedule.enabled)
        row.daily_time = schedule.daily_time.strip()
        row.as_of = schedule.as_of
        row.updated_by = schedule.updated_by
        updated_at = schedule.updated_at or utcnow()
        if updated_at.tzinfo is not None:
            updated_at = updated_at.astimezone(UTC).replace(tzinfo=None)
        row.updated_at = updated_at
        _commit(self._session)
        self._session.refresh(row)
        return _schedule_to_domain(row)


class SqlDemoDataResetRepository:
    """演示数据重置仓储：单事务清空供应链运行链路数据并返回各表删除数。"""

    # 按外键依赖顺序删除（检查点先于运行记录）。
    _TABLES: tuple[tuple[str, type], ...] = (
        ("run_checkpoints", RunCheckpointModel),
        ("action_ledger", ActionLedgerModel),
        ("approvals", ApprovalModel),
        ("drafts", DraftModel),
        ("purchase_orders", PurchaseOrderModel),
        ("idempotency_keys", IdempotencyKeyModel),
        ("runs", RunModel),
    )

    def __init__(self, session: Session) -> None:
        self._session = session

    def clear_run_pipeline_data(self) -> dict[str, int]:
        """清空运行/检查点/草稿/审批/采购单/动作账本/幂等键并返回各表删除数。

        Returns:
            表名到删除行数的映射（单事务提交；异常时整体回滚并抛出）。
        """
        counts: dict[str, int] = {}
        try:
            for key, model in self._TABLES:
                result = self._session.execute(delete(model))
                counts[key] = int(result.rowcount or 0)
            self._session.commit()
        except Exception:
            self._session.rollback()
            raise
        return counts


__all__ = [
    "SqlActionLedgerRepository",
    "SqlApprovalRepository",
    "SqlDemoDataResetRepository",
    "SqlDraftRepository",
    "SqlIdempotencyKeyRepository",
    "SqlPolicyVersionRepository",
    "SqlPurchaseOrderRepository",
    "SqlReplenishmentScanRepository",
    "SqlReplenishmentScanScheduleRepository",
    "SqlRunRepository",
    "SqlUserRepository",
    "PermissionDenied",
]
