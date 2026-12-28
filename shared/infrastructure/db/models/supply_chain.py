"""供应链控制面 ORM 模型：users、policy_versions、runs、run_checkpoints、drafts、
approvals、purchase_orders、action_ledger、idempotency_keys。

本模块属于 shared，不得导入 contexts/domain；所有枚举列以普通字符串存储，
领域枚举与字符串之间的转换由 contexts/supply_chain/infrastructure/repositories.py 负责。
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from shared.infrastructure.db.base import Base, utcnow


class UserModel(Base):
    """用户表：演示账号、密码哈希与角色。"""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class PolicyVersionModel(Base):
    """策略版本表：版本号、阈值/自治配置 JSON 与是否当前生效。"""

    __tablename__ = "policy_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    thresholds_json: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")


class RunModel(Base):
    """运行记录表：一次供应链决策运行的状态、结果与审计信息。"""

    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    sku: Mapped[str] = mapped_column(String(64), nullable=False)
    as_of: Mapped[date] = mapped_column(Date, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    stop_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decision_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    supplier_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    approval_route: Mapped[str | None] = mapped_column(String(32), nullable=True)
    explanation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    llm_explanation_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class RunCheckpointModel(Base):
    """运行检查点表：保存步骤与载荷，用于审批后续跑恢复。"""

    __tablename__ = "run_checkpoints"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("runs.id"), nullable=False, index=True
    )
    step: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class DraftModel(Base):
    """补货建议草稿表：供应商、数量、货值与幂等键。"""

    __tablename__ = "drafts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    sku: Mapped[str] = mapped_column(String(64), nullable=False)
    supplier_id: Mapped[str] = mapped_column(String(64), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    cargo_value: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class ApprovalModel(Base):
    """审批单表：关联采购订单/草稿、审批路由、状态与所需审批角色。"""

    __tablename__ = "approvals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    po_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    draft_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    route: Mapped[str] = mapped_column(String(32), nullable=False)
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    required_roles_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    approved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class PurchaseOrderModel(Base):
    """采购订单表：不可撤销订单的本地记录、ERP 回执与到货跟踪字段。"""

    __tablename__ = "purchase_orders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    po_no: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    draft_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    sku: Mapped[str] = mapped_column(String(64), nullable=False)
    supplier_id: Mapped[str] = mapped_column(String(64), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    cargo_value: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    approval_route: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    reversible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    erp_receipt_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    policy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    eta: Mapped[date | None] = mapped_column(Date, nullable=True)
    arrival_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    order_date: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class ActionLedgerModel(Base):
    """动作账本表：审计记录，时间过滤只作用于 created_at。"""

    __tablename__ = "action_ledger"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    action_type: Mapped[str] = mapped_column(String(64), nullable=False)
    object_type: Mapped[str] = mapped_column(String(64), nullable=False)
    object_id: Mapped[str] = mapped_column(String(128), nullable=False)
    risk_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    result: Mapped[str] = mapped_column(String(64), nullable=False)
    approval_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    policy_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    detail_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, index=True
    )


class IdempotencyKeyModel(Base):
    """幂等键表：键、作用域、载荷哈希与引用对象。"""

    __tablename__ = "idempotency_keys"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    scope: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    payload_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    ref_type: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    ref_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class ReplenishmentScanModel(Base):
    """补货扫描批次表：观察日、状态、触发来源、参数与各类扫描计数。"""

    __tablename__ = "replenishment_scans"
    __table_args__ = (
        Index("ix_replenishment_scans_status_created", "status", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    as_of: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    trigger: Mapped[str] = mapped_column(String(32), nullable=False)
    triggered_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    params_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    scanned_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    suggested_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    no_replenishment_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stopped_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class ReplenishmentScanItemModel(Base):
    """补货扫描明细表：单个 SKU 的结果状态、完整决策快照与 ERP 补货参考字段。"""

    __tablename__ = "replenishment_scan_items"
    __table_args__ = (
        UniqueConstraint("scan_id", "sku", name="uq_replenishment_scan_items_scan_sku"),
        Index("ix_replenishment_scan_items_scan_status", "scan_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scan_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("replenishment_scans.id"), nullable=False, index=True
    )
    sku: Mapped[str] = mapped_column(String(64), nullable=False)
    as_of: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    stop_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    explanation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    decision_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    supplier_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    policy_decision: Mapped[str | None] = mapped_column(String(32), nullable=True)
    autonomy_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    policy_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    risk_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    approval_route: Mapped[str | None] = mapped_column(String(32), nullable=True)
    recommended_supplier: Mapped[str | None] = mapped_column(String(64), nullable=True)
    suggested_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reference_suggested_qty: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 4), nullable=True
    )
    reference_daily_sales: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 4), nullable=True
    )
    urgency: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    status_text: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    suggested_purchase_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class ReplenishmentScanScheduleModel(Base):
    """补货定时扫描配置表（单行）：启用/暂停、每日执行时间与观察日。"""

    __tablename__ = "replenishment_scan_schedule"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    daily_time: Mapped[str] = mapped_column(String(5), nullable=False, default="08:00")
    as_of: Mapped[date | None] = mapped_column(Date, nullable=True)
    updated_by: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
