"""供应链领域模型：枚举、值对象、决策结果与领域异常（仅依赖标准库）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum


class StopReason(StrEnum):
    """补货/采购流程的停止原因。"""

    MISSING_SALES = "missing_sales"
    NEGATIVE_INVENTORY = "negative_inventory"
    INVALID_CARTON = "invalid_carton"
    BUDGET_CONFLICT = "budget_conflict"
    IDEMPOTENCY_CONFLICT = "idempotency_conflict"
    NO_COMPLIANT_SUPPLIER = "no_compliant_supplier"


class RiskLevel(StrEnum):
    """动作风险等级。"""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ApprovalRoute(StrEnum):
    """审批路由。"""

    AUTO = "auto"
    APPROVAL = "approval"
    MULTI_APPROVAL = "multi_approval"


class AutonomyLevel(StrEnum):
    """三级自治开关：辅助 / 半自动 / 自治。"""

    ASSISTED = "assisted"
    SEMI_AUTO = "semi_auto"
    AUTO = "auto"


class ActionType(StrEnum):
    """控制面动作类型。"""

    READ = "read"
    CREATE_PURCHASE_ORDER = "create_purchase_order"
    SUBMIT_PURCHASE_ORDER = "submit_purchase_order"
    PLACE_PURCHASE_ORDER = "place_purchase_order"
    PAYMENT = "payment"


class PolicyDecision(StrEnum):
    """自治矩阵策略判定结果。"""

    AUTO = "auto"
    APPROVAL = "approval"
    MULTI_APPROVAL = "multi_approval"
    DENY = "deny"


class Role(StrEnum):
    """RBAC 角色（finance 为利润与对账专属角色，供应链模块无权限）。"""

    PLANNER = "planner"
    BUYER = "buyer"
    VIEWER = "viewer"
    FINANCE = "finance"


class Permission(StrEnum):
    """RBAC 操作权限。"""

    READ = "read"
    RUN = "run"
    RESUME = "resume"
    APPROVE = "approve"
    REJECT = "reject"
    ROLLBACK_POLICY = "rollback_policy"
    CONFIGURE_AUTONOMY = "configure_autonomy"
    MANAGE_SCAN_SCHEDULE = "manage_scan_schedule"
    DELETE_SCAN = "delete_scan"
    RESET_DEMO_DATA = "reset_demo_data"


class ApprovalStatus(StrEnum):
    """审批单状态（FR-032 状态机）。"""

    DRAFT = "draft"
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTED = "executed"


class PurchaseOrderStatus(StrEnum):
    """采购订单状态（FR-029）。"""

    PENDING_APPROVAL = "pending_approval"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    FAILED = "failed"


class ArrivalStatus(StrEnum):
    """到货跟踪状态（FR-037）。"""

    SCHEDULED = "scheduled"
    ARRIVED = "arrived"


class DraftStatus(StrEnum):
    """补货草稿状态。"""

    DRAFT = "draft"
    PO_CREATED = "po_created"
    DISCARDED = "discarded"


class RunStatus(StrEnum):
    """供应链运行记录状态（FR-034 / FR-035）。"""

    RUNNING = "running"
    STOPPED = "stopped"
    PENDING_APPROVAL = "pending_approval"
    COMPLETED = "completed"
    FAILED = "failed"


class ScanTrigger(StrEnum):
    """补货扫描触发来源：前端手动、命令行脚本、应用内定时调度或失败重试。"""

    MANUAL = "manual"
    SCRIPT = "script"
    SCHEDULE = "schedule"
    RETRY = "retry"


class ReplenishmentScanStatus(StrEnum):
    """补货扫描批次状态。"""

    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class ReplenishmentItemStatus(StrEnum):
    """补货扫描单个 SKU 的结果状态。"""

    SUGGESTED = "suggested"
    NO_REPLENISHMENT = "no_replenishment"
    STOPPED = "stopped"
    FAILED = "failed"


class DomainError(Exception):
    """领域异常基类。"""


class StopConditionError(DomainError):
    """命中停止条件时抛出，携带停止原因。"""

    def __init__(self, reason: StopReason) -> None:
        self.reason = reason
        super().__init__(f"stop condition: {reason.value}")


class PermissionDenied(DomainError):
    """越权操作时抛出，携带角色与所需权限。"""

    def __init__(self, role: Role, permission: Permission) -> None:
        self.role = role
        self.permission = permission
        super().__init__(f"role {role.value} has no permission: {permission.value}")


class IllegalTransitionError(DomainError):
    """审批单非法状态迁移时抛出，携带原状态与目标状态。"""

    def __init__(self, from_status: ApprovalStatus, to_status: ApprovalStatus) -> None:
        self.from_status = from_status
        self.to_status = to_status
        super().__init__(f"illegal transition: {from_status.value} -> {to_status.value}")


class IdempotencyConflictError(DomainError):
    """幂等键已存在且载荷不一致时抛出，携带冲突的幂等键。"""

    def __init__(self, key: str) -> None:
        self.key = key
        super().__init__(f"idempotency conflict: {key}")


class ScanInProgressError(DomainError):
    """已有补货扫描正在执行，同一时刻只允许一个扫描批次。"""

    def __init__(self) -> None:
        super().__init__("已有补货扫描正在执行")


class ScanRunningError(DomainError):
    """扫描批次正在运行中，禁止删除。"""

    def __init__(self) -> None:
        super().__init__("扫描正在进行中，无法删除")


class LLMExplanationUnavailableError(DomainError):
    """LLM 解释未启用或运行非终态时抛出（接口层映射为 409）。"""


class DemoResetUnavailableError(DomainError):
    """真实 ERP 写开启（非本地 Fake 写）时禁止重置演示数据（接口层映射为 409）。"""


class DataSourceError(RuntimeError):
    """下游数据源（如 ERP）读取或响应异常；批量场景可按数据项隔离。"""


@dataclass(frozen=True)
class ReplenishmentReferenceItem:
    """ERP 补货参考清单中的待补货 SKU 条目（建议补货量必须为正）。"""

    sku: str
    suggested_qty: Decimal
    daily_sales: Decimal | None = None
    urgency: str = ""
    status_text: str = ""
    suggested_purchase_date: date | None = None
    safety_days: int | None = None

    def __post_init__(self) -> None:
        if not self.sku.strip():
            raise ValueError("sku is required")
        if self.suggested_qty <= 0:
            raise ValueError("suggested_qty must be positive")


@dataclass(frozen=True)
class ReplenishmentScanContext:
    """补货扫描批量预读的主数据快照：补货清单条目、规则、库存、在途与供应商。"""

    reference_items: list[ReplenishmentReferenceItem] = field(default_factory=list)
    rules: dict[str, ReplenishmentRule] = field(default_factory=dict)
    inventories: dict[str, InventorySnapshot] = field(default_factory=dict)
    transfers: dict[str, list[InTransitItem]] = field(default_factory=dict)
    suppliers: dict[str, list[SupplierQuote]] = field(default_factory=dict)


@dataclass(frozen=True)
class InventorySnapshot:
    """库存快照：净缺口只使用可售的 on_hand_available 与 fba_available。"""

    on_hand_available: int
    fba_available: int
    reserved: int = 0
    unavailable: int = 0


@dataclass(frozen=True)
class InTransitItem:
    """在途货件：按 shipment_no 去重，仅 confirmed 且 ETA ≤ 目标到仓日计入。"""

    shipment_no: str
    status: str
    eta: date
    quantity: int


@dataclass(frozen=True)
class ReplenishmentRule:
    """单个 SKU 的补货规则参数。"""

    lead_time_days: int
    safety_days: int
    moq: int
    carton_qty: int
    unit_cost: Decimal


@dataclass(frozen=True)
class PolicyThresholds:
    """风险分级金额阈值：< auto_limit 为 low；≤ approval_limit 为 medium；否则 high。"""

    auto_limit: Decimal = Decimal("10000")
    approval_limit: Decimal = Decimal("500000")

    def __post_init__(self) -> None:
        if self.auto_limit < 0 or self.approval_limit < self.auto_limit:
            raise ValueError("invalid policy thresholds")


@dataclass(frozen=True)
class PolicyVersion:
    """策略版本：版本号 + 风险分级阈值 + 全局默认自治档（可在策略配置中实时切换）。"""

    version: str
    thresholds: PolicyThresholds = field(default_factory=PolicyThresholds)
    autonomy_level: AutonomyLevel = AutonomyLevel.AUTO

    def __post_init__(self) -> None:
        if not self.version.strip():
            raise ValueError("policy version must not be blank")
        if not isinstance(self.autonomy_level, AutonomyLevel):
            raise ValueError("autonomy_level must be an AutonomyLevel")


@dataclass(frozen=True)
class ReplenishmentDecision:
    """补货决策结果（计算通过时返回；停止通过 StopConditionError 表达）。"""

    sku: str
    as_of: date
    daily_avg: Decimal
    lead_time_days: int
    safety_days: int
    target_arrival_date: date
    target_qty: Decimal
    on_hand: int
    fba: int
    effective_in_transit: int
    net_gap: Decimal
    moq: int
    carton_qty: int
    suggested_qty: int
    unit_cost: Decimal
    cargo_value: Decimal
    currency: str
    approval_route: ApprovalRoute
    risk_level: RiskLevel
    policy_version: str


@dataclass(frozen=True)
class SupplierQuote:
    """供应商报价：合规状态、单价、交期、质量备注与 MOQ。"""

    supplier_id: str
    compliance: str
    unit_price: Decimal
    lead_time_days: int
    quality_note: str | None
    moq: int


@dataclass(frozen=True)
class SupplierScore:
    """供应商各维度得分与加权综合得分。"""

    supplier_id: str
    quote: SupplierQuote
    price_score: Decimal
    lead_time_score: Decimal
    quality_score: Decimal
    moq_score: Decimal
    total_score: Decimal


@dataclass(frozen=True)
class SupplierRecommendation:
    """供应商推荐结果：推荐对象、排序列表与推荐理由。"""

    recommended: SupplierScore
    ranked: tuple[SupplierScore, ...]
    reason: str


@dataclass(frozen=True)
class PolicyEvaluation:
    """策略判定结果：决策结果与所需审批人。"""

    decision: PolicyDecision
    required_approvers: tuple[str, ...] = ()


@dataclass(frozen=True)
class Approval:
    """审批单：关联采购订单、路由、策略版本与审批状态。"""

    approval_id: str
    po_id: str
    route: ApprovalRoute
    policy_version: str
    status: ApprovalStatus = ApprovalStatus.DRAFT
    required_approvers: tuple[str, ...] = ()
    decided_by: str | None = None
    decided_at: datetime | None = None
    created_at: datetime | None = None


@dataclass(frozen=True)
class PurchaseOrder:
    """采购订单：不可撤销；初始状态 pending_approval，ERP 回执后才带 PO 号。"""

    po_id: str
    sku: str
    supplier_id: str
    quantity: int
    unit_cost: Decimal
    cargo_value: Decimal
    currency: str
    approval_route: ApprovalRoute
    policy_version: str
    idempotency_key: str
    order_date: date
    status: PurchaseOrderStatus = PurchaseOrderStatus.PENDING_APPROVAL
    po_no: str | None = None
    reversible: bool = False
    # 以下为控制面持久化的可选字段（阶段 4.2）
    draft_id: str | None = None
    erp_receipt_json: str | None = None
    eta: date | None = None
    arrival_status: ArrivalStatus | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.po_id.strip() or not self.sku.strip() or not self.supplier_id.strip():
            raise ValueError("po_id, sku and supplier_id are required")
        if not self.policy_version.strip() or not self.idempotency_key.strip():
            raise ValueError("policy_version and idempotency_key are required")
        if self.quantity <= 0:
            raise ValueError("quantity must be positive")
        if self.unit_cost < 0:
            raise ValueError("unit_cost must not be negative")
        if self.reversible:
            raise ValueError("purchase order is not reversible")


@dataclass(frozen=True)
class ArrivalTracking:
    """到货跟踪：预计到货日与到货状态。"""

    eta: date
    status: ArrivalStatus


@dataclass(frozen=True)
class PurchaseOrderRequest:
    """发往 ERP 的采购单写请求。"""

    sku: str
    supplier_id: str
    quantity: int
    unit_cost: Decimal
    idempotency_key: str
    currency: str = "CNY"


@dataclass(frozen=True)
class ERPReceipt:
    """ERP 写接口回执：PO 号、confirmed/rejected 与消息。"""

    po_no: str | None
    status: str
    message: str = ""


@dataclass(frozen=True)
class User:
    """控制面用户：用户名、密码哈希与角色（演示账号）。"""

    username: str
    password_hash: str
    role: Role
    display_name: str = ""
    user_id: int | None = None
    created_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.username.strip():
            raise ValueError("username must not be blank")
        if not self.password_hash.strip():
            raise ValueError("password_hash must not be blank")
        if not isinstance(self.role, Role):
            raise ValueError("role must be a Role")


@dataclass(frozen=True)
class Draft:
    """补货建议草稿：关联运行与幂等键，记录供应商、数量与货值。"""

    draft_id: str
    sku: str
    supplier_id: str
    quantity: int
    unit_cost: Decimal
    cargo_value: Decimal
    currency: str
    status: DraftStatus
    idempotency_key: str
    created_by: str
    run_id: str | None = None
    created_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.draft_id.strip() or not self.sku.strip() or not self.supplier_id.strip():
            raise ValueError("draft_id, sku and supplier_id are required")
        if not self.idempotency_key.strip():
            raise ValueError("idempotency_key is required")
        if self.quantity <= 0:
            raise ValueError("quantity must be positive")
        if self.unit_cost < 0:
            raise ValueError("unit_cost must not be negative")


@dataclass(frozen=True)
class Run:
    """供应链运行记录：状态、停止原因、决策与供应商结果 JSON、审批路由与解释文本。"""

    run_id: str
    sku: str
    as_of: date
    idempotency_key: str
    status: RunStatus
    stop_reason: StopReason | None = None
    decision_json: str | None = None
    supplier_json: str | None = None
    approval_route: ApprovalRoute | None = None
    explanation: str = ""
    created_by: str = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None
    # 可选 LLM 解释落库 JSON（第 191 轮）；未生成时为 None。
    llm_explanation_json: str | None = None

    def __post_init__(self) -> None:
        if not self.run_id.strip() or not self.sku.strip():
            raise ValueError("run_id and sku are required")
        if not self.idempotency_key.strip():
            raise ValueError("idempotency_key is required")


@dataclass(frozen=True)
class RunLLMExplanation:
    """运行级可选 LLM 解释结果（mode=llm|deterministic；降级时降级复用确定性解释）。"""

    run_id: str
    mode: str
    text: str
    guarded: bool = False
    replaced_claims: tuple[str, ...] = ()
    degraded: bool = False
    message: str = ""
    model: str = ""
    saved_at: datetime | None = None
    requested_by: str = ""


@dataclass(frozen=True)
class RunCheckpoint:
    """运行检查点：步骤名与载荷 JSON，用于审批后续跑恢复。"""

    run_id: str
    step: str
    payload_json: str
    checkpoint_id: int | None = None
    created_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.run_id.strip() or not self.step.strip():
            raise ValueError("run_id and step are required")


@dataclass(frozen=True)
class ActionLedgerEntry:
    """动作账本记录：动作类型、对象、风险、结果、审批引用、幂等键、策略版本与时间。"""

    action_type: ActionType
    object_type: str
    object_id: str
    result: str
    record_id: int | None = None
    risk_level: RiskLevel | None = None
    approval_id: str | None = None
    idempotency_key: str | None = None
    policy_version: str | None = None
    detail_json: str | None = None
    created_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.object_type.strip() or not self.object_id.strip():
            raise ValueError("object_type and object_id are required")
        if not self.result.strip():
            raise ValueError("result is required")


@dataclass(frozen=True)
class LedgerFilter:
    """动作账本查询过滤条件；时间过滤按 created_at 日期闭区间，仅作用于 created_at。"""

    action_type: ActionType | None = None
    risk_level: RiskLevel | None = None
    result: str | None = None
    object_type: str | None = None
    object_id: str | None = None
    start_date: date | None = None
    end_date: date | None = None


@dataclass(frozen=True)
class LedgerAggregate:
    """动作账本聚合结果：总数、按结果计数、按风险计数（无风险记 unknown）。"""

    total: int
    by_result: dict[str, int] = field(default_factory=dict)
    by_risk: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class IdempotencyRecord:
    """幂等键记录：键、载荷哈希、引用对象；同键同哈希幂等、同键异哈希冲突。"""

    key: str
    payload_hash: str
    ref_type: str
    ref_id: str
    scope: str = ""
    created_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.key.strip() or not self.payload_hash.strip():
            raise ValueError("key and payload_hash are required")
        if not self.ref_type.strip() or not self.ref_id.strip():
            raise ValueError("ref_type and ref_id are required")


@dataclass(frozen=True)
class ReplenishmentScan:
    """补货扫描批次：观察日、状态、触发来源、参数与各类计数统计。"""

    scan_id: str
    as_of: date
    status: ReplenishmentScanStatus
    trigger: ScanTrigger
    triggered_by: str = ""
    params_json: str | None = None
    scanned_count: int = 0
    suggested_count: int = 0
    no_replenishment_count: int = 0
    stopped_count: int = 0
    failed_count: int = 0
    error_message: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.scan_id.strip():
            raise ValueError("scan_id is required")
        if not isinstance(self.status, ReplenishmentScanStatus):
            raise ValueError("status must be a ReplenishmentScanStatus")
        if not isinstance(self.trigger, ScanTrigger):
            raise ValueError("trigger must be a ScanTrigger")
        counts = (
            self.scanned_count,
            self.suggested_count,
            self.no_replenishment_count,
            self.stopped_count,
            self.failed_count,
        )
        if any(count < 0 for count in counts):
            raise ValueError("scan counts must not be negative")


@dataclass(frozen=True)
class ReplenishmentScanItem:
    """补货扫描明细：单个 SKU 的扫描结果、决策快照与 ERP 补货参考字段。"""

    scan_id: str
    sku: str
    as_of: date
    status: ReplenishmentItemStatus
    stop_reason: StopReason | None = None
    error_message: str | None = None
    explanation: str = ""
    decision_json: str | None = None
    supplier_json: str | None = None
    policy_decision: PolicyDecision | None = None
    autonomy_level: AutonomyLevel | None = None
    policy_version: str | None = None
    risk_level: RiskLevel | None = None
    approval_route: ApprovalRoute | None = None
    recommended_supplier: str | None = None
    suggested_qty: int | None = None
    reference_suggested_qty: Decimal | None = None
    reference_daily_sales: Decimal | None = None
    urgency: str = ""
    status_text: str = ""
    suggested_purchase_date: date | None = None
    item_id: int | None = None
    created_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.scan_id.strip() or not self.sku.strip():
            raise ValueError("scan_id and sku are required")
        if not isinstance(self.status, ReplenishmentItemStatus):
            raise ValueError("status must be a ReplenishmentItemStatus")


@dataclass(frozen=True)
class ReplenishmentScanSchedule:
    """补货定时扫描配置（单行）：启用/暂停、每日执行时间与观察日。"""

    schedule_id: str = "default"
    enabled: bool = False
    daily_time: str = "08:00"
    as_of: date | None = None
    updated_by: str = "system"
    updated_at: datetime | None = None

    def __post_init__(self) -> None:
        if not str(self.schedule_id).strip():
            raise ValueError("schedule_id is required")
        text = str(self.daily_time or "").strip()
        parts = text.split(":")
        if (
            len(parts) != 2
            or len(parts[0]) != 2
            or len(parts[1]) != 2
            or not parts[0].isdigit()
            or not parts[1].isdigit()
        ):
            raise ValueError("daily_time must be HH:MM")
        hour, minute = int(parts[0]), int(parts[1])
        if hour > 23 or minute > 59:
            raise ValueError("daily_time must be HH:MM")
