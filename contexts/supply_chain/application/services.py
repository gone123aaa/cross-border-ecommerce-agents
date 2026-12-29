"""供应链应用编排服务：补货决策、采购执行、运行续跑、解释与审计查询。

本模块位于应用层，只依赖领域模型、领域规则与领域端口（Protocol），
具体仓储、ERP 适配器由接口层注入。所有写操作都遵守幂等、审批与账本约束。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import uuid
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from contexts.supply_chain.domain.models import (
    ActionLedgerEntry,
    ActionType,
    Approval,
    ApprovalRoute,
    ApprovalStatus,
    AutonomyLevel,
    DataSourceError,
    DemoResetUnavailableError,
    Draft,
    DraftStatus,
    ERPReceipt,
    IdempotencyConflictError,
    IdempotencyRecord,
    InventorySnapshot,
    LedgerAggregate,
    LedgerFilter,
    LLMExplanationUnavailableError,
    Permission,
    PolicyDecision,
    PolicyEvaluation,
    PolicyThresholds,
    PolicyVersion,
    PurchaseOrder,
    PurchaseOrderRequest,
    PurchaseOrderStatus,
    ReplenishmentDecision,
    ReplenishmentItemStatus,
    ReplenishmentReferenceItem,
    ReplenishmentScan,
    ReplenishmentScanContext,
    ReplenishmentScanItem,
    ReplenishmentScanSchedule,
    ReplenishmentScanStatus,
    RiskLevel,
    Role,
    Run,
    RunCheckpoint,
    RunLLMExplanation,
    RunStatus,
    ScanInProgressError,
    ScanRunningError,
    ScanTrigger,
    StopConditionError,
    StopReason,
    SupplierRecommendation,
)
from contexts.supply_chain.domain.ports import (
    ActionLedgerRepository,
    ApprovalRepository,
    DemoDataResetRepository,
    DraftRepository,
    ERPPort,
    IdempotencyKeyRepository,
    InTransitRepository,
    InventoryRepository,
    LLMExplanationPort,
    PolicyVersionRepository,
    PurchaseOrderRepository,
    ReplenishmentRecommendationRepository,
    ReplenishmentScanContextRepository,
    ReplenishmentScanRepository,
    ReplenishmentScanScheduleRepository,
    RuleRepository,
    RunRepository,
    SalesRepository,
    SupplierRepository,
)
from contexts.supply_chain.domain.rules import (
    DEFAULT_POLICY_VERSION,
    check_permission,
    classify_risk,
    compute_arrival_tracking,
    compute_next_scan_run,
    compute_replenishment,
    create_purchase_order,
    evaluate_policy,
    guard_explanation,
    purchase_order_status_from_approval,
    purchase_order_status_from_erp,
    select_supplier,
    transition_approval,
)


@dataclass(frozen=True)
class LedgerQueryResult:
    """审计查询结果：过滤后的账本记录 + 同一过滤条件下的聚合计数。"""

    entries: list[ActionLedgerEntry]
    aggregate: LedgerAggregate


@dataclass(frozen=True)
class DecisionPreview:
    """只读补货决策预览结果：不落库，包含决策、供应商推荐、策略判定与停止原因。"""

    sku: str
    as_of: date
    idempotency_key: str | None
    decision: ReplenishmentDecision | None
    supplier: SupplierRecommendation | None
    stop_reason: StopReason | None
    policy_decision: PolicyDecision | None
    autonomy_level: AutonomyLevel | None
    policy_version: str | None
    explanation: str


@dataclass(frozen=True)
class PolicyVersionsView:
    """策略版本视图：当前生效版本与全部已登记版本。"""

    active: PolicyVersion | None
    versions: list[PolicyVersion]


@dataclass(frozen=True)
class ReplenishmentCandidateScan:
    """待补货 SKU 推荐结果：最近一次成功扫描批次、分页信息与有决策结果的明细。"""

    scan: ReplenishmentScan | None
    total: int
    page: int
    page_size: int
    items: list[ReplenishmentScanItem]


@dataclass(frozen=True)
class ReplenishmentScanScheduleView:
    """定时扫描配置视图：配置本身与下次执行时间（暂停时为 None）。"""

    schedule: ReplenishmentScanSchedule
    next_run_at: datetime | None


@dataclass(frozen=True)
class DashboardOverview:
    """仪表盘概览：建议数、审批路由分布、待审批数与最近运行。"""

    draft_count: int
    approval_route_distribution: dict[str, int]
    pending_approval_count: int
    recent_runs: list[Run]


@dataclass(frozen=True)
class ControlPlaneRouteResult:
    """控制面路由判定结果：风险、策略判定、审批人与账本记录。"""

    module: str
    action: ActionType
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
    thresholds: PolicyThresholds
    ledger_record_id: int | None
    ledger_object_id: str
    explanation: str


_STOP_REASON_TEXT: dict[StopReason, str] = {
    StopReason.MISSING_SALES: "缺少销量数据，无法计算日均销量",
    StopReason.NEGATIVE_INVENTORY: "库存数据为负，停止计算",
    StopReason.INVALID_CARTON: "箱规非法，无法计算建议补货量",
    StopReason.BUDGET_CONFLICT: "货值超出可用预算，停止执行",
    StopReason.IDEMPOTENCY_CONFLICT: "幂等键冲突：同一幂等键对应不同请求内容",
    StopReason.NO_COMPLIANT_SUPPLIER: "没有合规供应商可供选择",
}

_POLICY_DECISION_TEXT: dict[PolicyDecision, str] = {
    PolicyDecision.AUTO: "策略判定：自动执行（auto）",
    PolicyDecision.APPROVAL: "策略判定：需审批（approval）",
    PolicyDecision.MULTI_APPROVAL: "策略判定：需多人会签（multi_approval）",
    PolicyDecision.DENY: "策略判定：拒绝执行（deny）",
}

# 可选 LLM 解释：仅终态运行可生成；降级复用既有确定性解释。
_EXPLANATION_TERMINAL_STATUSES = frozenset(
    {RunStatus.COMPLETED, RunStatus.STOPPED, RunStatus.FAILED}
)

# 供应链 LLM 解释系统提示词：只解释不演算，不得改数字/结论。（第 191 轮定稿）
_SUPPLY_CHAIN_EXPLANATION_SYSTEM_PROMPT = (
    "你是跨境电商供应链计划解释助手。只解释、不演算：只能把给定的规则引擎运行结果"
    "与确定性解释改写为简洁中文说明；不得修改或新增任何数字、金额、货值、数量、"
    "风险等级、审批路由、状态或结论，所有数字必须原样来自输入字段；不得给出无证据的"
    "因果或确定性结论；不得建议绕过审批或自动执行采购，只可提示按审批路由人工处理。"
)

# 9.2.4 审批链：按审批路由确定所需审批角色。
_REQUIRED_APPROVERS_BY_ROUTE: dict[ApprovalRoute, tuple[str, ...]] = {
    ApprovalRoute.AUTO: (),
    ApprovalRoute.APPROVAL: ("采购经理",),
    ApprovalRoute.MULTI_APPROVAL: ("采购经理", "财务", "负责人"),
}

# ERP 执行阶段对应的动作账本动作类型。
_STAGE_ACTION_TYPE: dict[str, ActionType] = {
    "create": ActionType.CREATE_PURCHASE_ORDER,
    "submit": ActionType.SUBMIT_PURCHASE_ORDER,
    "place": ActionType.PLACE_PURCHASE_ORDER,
}

# 进程内锁：单进程 SQLite 部署下串行化同幂等键的 run 与同一 run 的 resume。
_LOCKS_GUARD = threading.Lock()
_LOCKS: dict[tuple[str, str], threading.Lock] = {}


def _lock_for(namespace: str, name: str) -> threading.Lock:
    """获取（或创建）指定命名空间与名称对应的进程内互斥锁。"""
    with _LOCKS_GUARD:
        lock = _LOCKS.get((namespace, name))
        if lock is None:
            lock = threading.Lock()
            _LOCKS[(namespace, name)] = lock
        return lock


def _new_id(prefix: str) -> str:
    """生成不超过数据库列宽（36）的带前缀随机 ID。"""
    return f"{prefix}-{uuid.uuid4().hex}"


def _json_dumps(value: Any) -> str:
    """以可读、稳定的中文 JSON 序列化值。"""
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _scan_error_text(exc: Exception) -> str:
    """把扫描异常转为可落库的脱敏摘要（不包含凭据或响应正文）。"""
    if isinstance(exc, DataSourceError):
        return f"外部 ERP 数据读取失败：{exc}"[:500]
    return f"扫描执行异常：{exc.__class__.__name__}"[:500]


def _decimal_str(value: Decimal | int) -> str:
    """把 Decimal/整数序列化为普通十进制字符串。"""
    if isinstance(value, int):
        return str(value)
    return format(value, "f")


def _fmt_decimal(value: Decimal | int) -> str:
    """把 Decimal/整数格式化为普通字符串，去掉多余尾零。"""
    if isinstance(value, int):
        return str(value)
    normalized = value.normalize()
    text = format(normalized, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _request_payload_hash(
    sku: str,
    as_of: date,
    autonomy_level: AutonomyLevel | None,
) -> str:
    """计算 run 请求载荷哈希：只含 sku/as_of/自治覆盖，不含操作角色。"""
    payload = {
        "sku": sku,
        "as_of": as_of.isoformat(),
        "autonomy_level": autonomy_level.value if autonomy_level is not None else None,
    }
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _scan_run_payload_hash(scan_id: str, sku: str) -> str:
    """计算按扫描快照创建运行的请求载荷哈希：只含 scan_id 与 sku。"""
    payload = {
        "source": "scan",
        "scan_id": scan_id,
        "sku": sku,
    }
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _lead_time_from_supplier_json(supplier_json: str | None) -> int | None:
    """从已保存的供应商推荐快照中取推荐供应商交期；缺失或非法返回 None。"""
    if not supplier_json:
        return None
    try:
        data = json.loads(supplier_json)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    ranked = data.get("ranked")
    recommended = data.get("recommended")
    if not isinstance(ranked, list):
        return None
    for entry in ranked:
        if not isinstance(entry, dict):
            continue
        if recommended and entry.get("supplier_id") != recommended:
            continue
        quote = entry.get("quote")
        if not isinstance(quote, dict):
            continue
        try:
            return int(quote.get("lead_time_days"))
        except (TypeError, ValueError):
            return None
    return None


def _decision_to_dict(decision: ReplenishmentDecision) -> dict[str, Any]:
    """把补货决策转为可落库 JSON 字典（Decimal 用字符串，日期用 ISO）。"""
    return {
        "sku": decision.sku,
        "as_of": decision.as_of.isoformat(),
        "daily_avg": _decimal_str(decision.daily_avg),
        "lead_time_days": decision.lead_time_days,
        "safety_days": decision.safety_days,
        "target_arrival_date": decision.target_arrival_date.isoformat(),
        "target_qty": _decimal_str(decision.target_qty),
        "on_hand": decision.on_hand,
        "fba": decision.fba,
        "effective_in_transit": _decimal_str(decision.effective_in_transit),
        "net_gap": _decimal_str(decision.net_gap),
        "moq": decision.moq,
        "carton_qty": decision.carton_qty,
        "suggested_qty": decision.suggested_qty,
        "unit_cost": _decimal_str(decision.unit_cost),
        "cargo_value": _decimal_str(decision.cargo_value),
        "currency": decision.currency,
        "approval_route": decision.approval_route.value,
        "risk_level": decision.risk_level.value,
        "policy_version": decision.policy_version,
    }


def _supplier_to_dict(recommendation: SupplierRecommendation) -> dict[str, Any]:
    """把供应商推荐结果转为可落库 JSON 字典。"""
    return {
        "recommended": recommendation.recommended.supplier_id,
        "reason": recommendation.reason,
        "ranked": [
            {
                "supplier_id": item.supplier_id,
                "quote": {
                    "supplier_id": item.quote.supplier_id,
                    "compliance": item.quote.compliance,
                    "unit_price": _decimal_str(item.quote.unit_price),
                    "lead_time_days": item.quote.lead_time_days,
                    "quality_note": item.quote.quality_note,
                    "moq": item.quote.moq,
                },
                "price_score": _decimal_str(item.price_score),
                "lead_time_score": _decimal_str(item.lead_time_score),
                "quality_score": _decimal_str(item.quality_score),
                "moq_score": _decimal_str(item.moq_score),
                "total_score": _decimal_str(item.total_score),
            }
            for item in recommendation.ranked
        ],
    }


def _compose_decision_explanation(
    *,
    sku: str,
    as_of: date,
    policy_version: str,
    target_qty: Decimal,
    on_hand: int,
    fba: int,
    effective_in_transit: Decimal,
    net_gap: Decimal,
    moq: int,
    carton_qty: int,
    suggested_qty: int,
    cargo_value: Decimal,
    currency: str,
    risk_level: RiskLevel,
    approval_route: str,
    supplier_reason: str | None = None,
    policy_decision: PolicyDecision | None = None,
    autonomy_level: AutonomyLevel | None = None,
) -> str:
    """按补货决策字段拼装确定性中文解释（build_explanation 与快照重算共用）。

    Args:
        sku: SKU 编码。
        as_of: 观察日。
        policy_version: 策略版本。
        target_qty: 目标库存。
        on_hand: 在库库存。
        fba: FBA 库存。
        effective_in_transit: 有效在途。
        net_gap: 净缺口。
        moq: 起订量。
        carton_qty: 箱规。
        suggested_qty: 建议补货量。
        cargo_value: 货值。
        currency: 币种。
        risk_level: 风险等级。
        approval_route: 审批路由文案（auto/approval/multi_approval/deny）。
        supplier_reason: 供应商推荐理由；可选。
        policy_decision: 策略判定结果；可选。
        autonomy_level: 当前自治档；可选。

    Returns:
        确定性中文解释文本。
    """
    parts = [
        f"SKU {sku}（观察日 {as_of.isoformat()}，策略版本 {policy_version}）：",
        f"目标库存 {_fmt_decimal(target_qty)} 件，"
        f"现存 {on_hand} 件、FBA 可售 {fba} 件、"
        f"有效在途 {_fmt_decimal(effective_in_transit)} 件，"
        f"净缺口 {_fmt_decimal(net_gap)} 件；",
        f"按 MOQ {moq}、箱规 {carton_qty} 取整后，"
        f"建议补货 {suggested_qty} 件，"
        f"货值 {_fmt_decimal(cargo_value)} {currency}；",
        f"风险等级 {risk_level.value}，"
        f"审批路由 {approval_route}。",
    ]
    if supplier_reason is not None:
        parts.append(f"供应商推荐：{supplier_reason}")
    if policy_decision is not None:
        policy_text = _POLICY_DECISION_TEXT.get(
            policy_decision, f"策略判定：{policy_decision.value}"
        )
        parts.append(policy_text)
    if autonomy_level is not None:
        parts.append(f"当前自治档：{autonomy_level.value}。")
    return "".join(parts)


def build_explanation(
    *,
    sku: str,
    decision: ReplenishmentDecision | None = None,
    supplier: SupplierRecommendation | None = None,
    stop_reason: StopReason | None = None,
    policy_decision: PolicyDecision | None = None,
    autonomy_level: AutonomyLevel | None = None,
) -> str:
    """基于已有决策/供应商/停止原因字段拼装确定性中文解释（FR-041）。

    只做字段拼装，不重新计算金额、数量或路线，也不修改传入对象。
    没有决策且没有停止原因时返回一句说明，便于调用方排查。

    Args:
        sku: SKU 编码。
        decision: 已计算的补货决策；停止时可为 None。
        supplier: 供应商推荐结果；可选。
        stop_reason: 停止条件；若提供则只输出停止解释。
        policy_decision: 策略判定结果；可选，用于说明自动/审批/会签/拒绝。
        autonomy_level: 当前自治档；可选，仅用于补充说明。

    Returns:
        确定性中文解释文本。
    """
    if stop_reason is not None:
        reason_text = _STOP_REASON_TEXT.get(stop_reason, stop_reason.value)
        return f"SKU {sku} 运行已停止：{reason_text}（{stop_reason.value}）。"

    if decision is None:
        return f"SKU {sku} 暂无补货决策结果，无法生成解释。"

    return _compose_decision_explanation(
        sku=sku,
        as_of=decision.as_of,
        policy_version=decision.policy_version,
        target_qty=decision.target_qty,
        on_hand=decision.on_hand,
        fba=decision.fba,
        effective_in_transit=decision.effective_in_transit,
        net_gap=decision.net_gap,
        moq=decision.moq,
        carton_qty=decision.carton_qty,
        suggested_qty=decision.suggested_qty,
        cargo_value=decision.cargo_value,
        currency=decision.currency,
        risk_level=decision.risk_level,
        approval_route=decision.approval_route.value,
        supplier_reason=supplier.reason if supplier is not None else None,
        policy_decision=policy_decision,
        autonomy_level=autonomy_level,
    )


def _explanation_from_snapshot(
    *,
    decision_data: dict[str, Any],
    supplier_json: str | None,
    sku: str,
    risk_level: RiskLevel,
    approval_route: str,
    policy_version: str,
    evaluation: PolicyEvaluation,
    autonomy_level: AutonomyLevel,
) -> str:
    """用当前生效策略重评结果重建扫描快照运行的决策解释。

    扫描快照的解释与决策路由按扫描时策略生成；按快照创建运行并按当前策略重评后，
    必须使用当前策略版本、审批路由、策略判定与自治档重建，避免残留旧策略文案。

    Args:
        decision_data: 扫描明细中的决策快照字典（snake_case）。
        supplier_json: 扫描明细中的供应商推荐快照 JSON。
        sku: SKU 编码。
        risk_level: 重评使用的风险等级。
        approval_route: 当前策略判定的审批路由文案（deny 表示拒绝）。
        policy_version: 当前生效策略版本。
        evaluation: 当前策略判定结果。
        autonomy_level: 当前生效自治档。

    Returns:
        与当前策略一致的确定性中文解释文本。

    Raises:
        ValueError: 快照字段缺失或格式非法，无法重建解释。
    """
    supplier_reason: str | None = None
    if supplier_json:
        try:
            parsed_supplier = json.loads(supplier_json)
        except (TypeError, ValueError) as exc:
            raise ValueError("扫描决策快照不完整，无法重建决策解释") from exc
        if isinstance(parsed_supplier, dict) and parsed_supplier.get("reason") is not None:
            supplier_reason = str(parsed_supplier.get("reason"))
    try:
        return _compose_decision_explanation(
            sku=sku,
            as_of=date.fromisoformat(str(decision_data["as_of"])),
            policy_version=policy_version,
            target_qty=Decimal(str(decision_data["target_qty"])),
            on_hand=int(decision_data["on_hand"]),
            fba=int(decision_data["fba"]),
            effective_in_transit=Decimal(str(decision_data["effective_in_transit"])),
            net_gap=Decimal(str(decision_data["net_gap"])),
            moq=int(decision_data["moq"]),
            carton_qty=int(decision_data["carton_qty"]),
            suggested_qty=int(decision_data["suggested_qty"]),
            cargo_value=Decimal(str(decision_data["cargo_value"])),
            currency=str(decision_data["currency"]),
            risk_level=risk_level,
            approval_route=approval_route,
            supplier_reason=supplier_reason,
            policy_decision=evaluation.decision,
            autonomy_level=autonomy_level,
        )
    except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
        raise ValueError("扫描决策快照不完整，无法重建决策解释") from exc


def query_ledger(
    ledger_repo: ActionLedgerRepository,
    filters: LedgerFilter,
) -> LedgerQueryResult:
    """查询审计看板账本：返回过滤后的记录与按结果/风险聚合计数（FR-040）。

    Args:
        ledger_repo: 动作账本仓储端口。
        filters: 过滤条件（动作类型、风险、结果、对象、时间范围）。

    Returns:
        过滤后的账本记录与聚合结果。
    """
    entries = ledger_repo.query(filters)
    aggregate = ledger_repo.aggregate(filters)
    return LedgerQueryResult(entries=entries, aggregate=aggregate)


class SupplyChainService:
    """供应链应用服务：编排补货决策、采购执行、审批、续跑与审计查询。"""

    def __init__(
        self,
        *,
        sales: SalesRepository,
        inventory: InventoryRepository,
        in_transit: InTransitRepository,
        rule: RuleRepository,
        supplier: SupplierRepository,
        erp: ERPPort,
        replenishment_source: ReplenishmentRecommendationRepository | None = None,
        scan_data: ReplenishmentScanContextRepository | None = None,
        scans: ReplenishmentScanRepository | None = None,
        schedules: ReplenishmentScanScheduleRepository | None = None,
        scan_concurrency: int = 1,
        scan_default_as_of: date | None = None,
        scan_timezone: str = "Asia/Shanghai",
        drafts: DraftRepository,
        purchase_orders: PurchaseOrderRepository,
        approvals: ApprovalRepository,
        ledger: ActionLedgerRepository,
        runs: RunRepository,
        idempotency_keys: IdempotencyKeyRepository,
        policies: PolicyVersionRepository,
        demo_reset: DemoDataResetRepository | None = None,
        reset_erp_state: Callable[[], None] | None = None,
        budget: Decimal = Decimal("10000"),
        explainer: LLMExplanationPort | None = None,
        llm_explanation_enabled: bool = False,
        llm_model: str = "",
        llm_max_calls_per_run: int = 12,
    ) -> None:
        """注入读写端口、预算配置与可选 LLM 解释依赖（第 205 轮复用运行级 LLM 预算上限）。"""
        self._sales = sales
        self._inventory = inventory
        self._in_transit = in_transit
        self._rule = rule
        self._supplier = supplier
        self._erp = erp
        self._replenishment_source = replenishment_source
        self._scan_data = scan_data
        self._scans = scans
        self._schedules = schedules
        self._scan_concurrency = max(1, int(scan_concurrency))
        self._scan_default_as_of = scan_default_as_of
        self._scan_timezone = scan_timezone.strip() or "Asia/Shanghai"
        self._drafts = drafts
        self._purchase_orders = purchase_orders
        self._approvals = approvals
        self._ledger = ledger
        self._runs = runs
        self._idempotency_keys = idempotency_keys
        self._policies = policies
        self._demo_reset = demo_reset
        self._reset_erp_state = reset_erp_state
        self._budget = budget
        self._explainer = explainer
        self._llm_explanation_enabled = bool(llm_explanation_enabled)
        self._llm_model = llm_model.strip()
        self._llm_max_calls_per_run = max(0, int(llm_max_calls_per_run))

    # ------------------------------------------------------------------
    # 内部辅助
    # ------------------------------------------------------------------

    def _safe_policy_version(self) -> str:
        """尽量读取当前策略版本用于账本盖章；失败时回退默认版本号。"""
        try:
            return self._policies.get_active().version
        except Exception:
            return DEFAULT_POLICY_VERSION

    def _append_ledger(
        self,
        *,
        action_type: ActionType,
        object_type: str,
        object_id: str,
        result: str,
        idempotency_key: str | None,
        policy_version: str,
        risk_level: Any = None,
        approval_id: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> ActionLedgerEntry:
        """追加一条账本记录；detail 以 JSON 字符串落库。"""
        entry = ActionLedgerEntry(
            action_type=action_type,
            object_type=object_type,
            object_id=object_id,
            result=result,
            risk_level=risk_level,
            approval_id=approval_id,
            idempotency_key=idempotency_key,
            policy_version=policy_version,
            detail_json=_json_dumps(detail) if detail is not None else None,
        )
        return self._ledger.append(entry)

    def _save_checkpoint(self, run_id: str, step: str, payload: dict[str, Any]) -> None:
        """保存运行检查点。"""
        self._runs.save_checkpoint(
            RunCheckpoint(run_id=run_id, step=step, payload_json=_json_dumps(payload))
        )

    def _stop_run(
        self,
        run: Run,
        reason: StopReason,
        *,
        policy_version: str | None = None,
    ) -> Run:
        """将运行置为 STOPPED，写停止解释、检查点与账本。"""
        stopped = replace(
            run,
            status=RunStatus.STOPPED,
            stop_reason=reason,
            explanation=build_explanation(sku=run.sku, stop_reason=reason),
        )
        saved = self._runs.save(stopped)
        self._save_checkpoint(run.run_id, "stopped", {"stop_reason": reason.value})
        self._append_ledger(
            action_type=ActionType.READ,
            object_type="run",
            object_id=run.run_id,
            result="stopped",
            idempotency_key=run.idempotency_key,
            policy_version=policy_version or self._safe_policy_version(),
            detail={"stop_reason": reason.value},
        )
        return saved

    def _fail_run(self, run: Run, exc: Exception) -> Run:
        """将运行置为 FAILED，写失败解释、检查点与账本；不自动重试。"""
        detail = {
            "error_type": type(exc).__name__,
            "message": str(exc),
        }
        failed = replace(
            run,
            status=RunStatus.FAILED,
            explanation=f"运行失败：{type(exc).__name__}: {exc}",
        )
        saved = self._runs.save(failed)
        self._save_checkpoint(run.run_id, "failed", detail)
        self._append_ledger(
            action_type=ActionType.READ,
            object_type="run",
            object_id=run.run_id,
            result="failed",
            idempotency_key=run.idempotency_key,
            policy_version=self._safe_policy_version(),
            detail=detail,
        )
        return saved

    def _create_conflict_run(
        self,
        *,
        sku: str,
        as_of: date,
        idempotency_key: str,
        role: Role,
    ) -> Run:
        """为同键异载荷请求创建 STOPPED 冲突运行，不改写原幂等映射。"""
        run_id = _new_id("run")
        conflict = Run(
            run_id=run_id,
            sku=sku,
            as_of=as_of,
            idempotency_key=idempotency_key,
            status=RunStatus.STOPPED,
            stop_reason=StopReason.IDEMPOTENCY_CONFLICT,
            explanation=build_explanation(
                sku=sku, stop_reason=StopReason.IDEMPOTENCY_CONFLICT
            ),
            created_by=role.value,
        )
        saved = self._runs.save(conflict)
        self._save_checkpoint(
            run_id, "stopped", {"stop_reason": StopReason.IDEMPOTENCY_CONFLICT.value}
        )
        self._append_ledger(
            action_type=ActionType.READ,
            object_type="run",
            object_id=run_id,
            result="stopped",
            idempotency_key=idempotency_key,
            policy_version=self._safe_policy_version(),
            detail={"stop_reason": StopReason.IDEMPOTENCY_CONFLICT.value},
        )
        return saved

    # ------------------------------------------------------------------
    # 只读查询与预览
    # ------------------------------------------------------------------

    def preview_decision(
        self,
        *,
        sku: str,
        as_of: date,
        idempotency_key: str | None = None,
    ) -> DecisionPreview:
        """只读试算补货决策与供应商推荐（不写运行、草稿、账本或幂等记录）。

        停止条件（含无合规供应商、幂等数量冲突）以 stop_reason 返回而非抛异常，
        与运行路径的停止解释保持一致。

        Args:
            sku: 目标 SKU。
            as_of: 观察日。
            idempotency_key: 可选幂等键；命中已有草稿时按其数量做冲突检查。

        Returns:
            只读决策预览结果。

        Raises:
            ValueError: SKU 为空、幂等键为空白或没有生效策略版本。
        """
        if not sku.strip():
            raise ValueError("sku is required")
        if idempotency_key is not None and not idempotency_key.strip():
            raise ValueError("idempotency_key must not be blank")

        active_policy = self._policies.get_active()
        existing_draft = (
            self._drafts.find_by_idempotency_key(idempotency_key)
            if idempotency_key is not None
            else None
        )
        decision: ReplenishmentDecision | None = None
        try:
            daily_avg = self._sales.daily_avg(sku, as_of)
            if daily_avg is None:
                # 销量缺失优先短路，不再读取可能不存在的库存/规则数据。
                raise StopConditionError(StopReason.MISSING_SALES)
            inventory = self._inventory.get_inventory(sku)
            in_transit = self._in_transit.list_transfers(sku)
            rule = self._rule.get_rule(sku)
            decision = compute_replenishment(
                sku=sku,
                as_of=as_of,
                daily_avg=daily_avg,
                inventory=inventory,
                in_transit=in_transit,
                rule=rule,
                budget=self._budget,
                existing_draft_quantity=existing_draft.quantity if existing_draft else None,
                policy=active_policy,
            )
            if decision.suggested_qty > 0:
                quotes = self._supplier.list_suppliers(sku)
                supplier = select_supplier(quotes)
            else:
                supplier = None
        except StopConditionError as exc:
            return DecisionPreview(
                sku=sku,
                as_of=as_of,
                idempotency_key=idempotency_key,
                decision=decision,
                supplier=None,
                stop_reason=exc.reason,
                policy_decision=None,
                autonomy_level=None,
                policy_version=active_policy.version,
                explanation=build_explanation(sku=sku, stop_reason=exc.reason),
            )

        if decision.suggested_qty == 0:
            explanation = build_explanation(sku=sku, decision=decision)
            return DecisionPreview(
                sku=sku,
                as_of=as_of,
                idempotency_key=idempotency_key,
                decision=decision,
                supplier=None,
                stop_reason=None,
                policy_decision=None,
                autonomy_level=None,
                policy_version=active_policy.version,
                explanation=f"{explanation}建议补货量为 0，无需创建草稿或采购单。",
            )

        effective_autonomy = active_policy.autonomy_level
        evaluation = evaluate_policy(
            ActionType.CREATE_PURCHASE_ORDER,
            decision.risk_level,
            effective_autonomy,
        )
        explanation = build_explanation(
            sku=sku,
            decision=decision,
            supplier=supplier,
            policy_decision=evaluation.decision,
            autonomy_level=effective_autonomy,
        )
        return DecisionPreview(
            sku=sku,
            as_of=as_of,
            idempotency_key=idempotency_key,
            decision=decision,
            supplier=supplier,
            stop_reason=None,
            policy_decision=evaluation.decision,
            autonomy_level=effective_autonomy,
            policy_version=active_policy.version,
            explanation=explanation,
        )

    def get_run(self, run_id: str) -> Run | None:
        """按 ID 查询运行记录，不存在返回 None。"""
        return self._runs.get(run_id)

    def generate_run_llm_explanation(
        self, run_id: str, *, role: Role
    ) -> RunLLMExplanation:
        """为终态运行生成可选 LLM 解释；已有 LLM 模式解释直接返回，确定性降级可重试。

        仅已保存解释为 `mode=llm` 时直接返回（同一运行不重复调用模型）；
        `mode=deterministic` 的降级结果下次调用会重试模型，成功则覆盖为 llm，
        仍失败则覆盖保存新的降级结果（对齐模块四降级去重语义）。

        Args:
            run_id: 运行 ID。
            role: 操作角色，需具备 run 权限（planner/buyer）。

        Returns:
            解释结果（mode=llm 或 deterministic；含守卫替换与保存时间等）。

        Raises:
            PermissionDenied: 角色无 run 权限。
            ValueError: 运行记录不存在（接口路由层已前置检查并返回 404；
                该分支仅在直接调用服务时触发）。
            LLMExplanationUnavailableError: 开关未开启或运行非终态（接口层映射 409）。
        """
        check_permission(role, Permission.RUN)
        with _lock_for("run_explanation", run_id):
            run = self._runs.get(run_id)
            if run is None:
                raise ValueError("运行记录不存在")
            if not self._llm_explanation_enabled:
                raise LLMExplanationUnavailableError(
                    "未启用供应链 LLM 解释"
                    "（SUPPLY_CHAIN_LLM_EXPLANATION_ENABLED=false）"
                )
            if run.status not in _EXPLANATION_TERMINAL_STATUSES:
                raise LLMExplanationUnavailableError(
                    f"仅终态运行可生成 LLM 解释（当前状态：{run.status.value}）"
                )
            existing = _load_saved_llm_explanation(run_id, run.llm_explanation_json)
            if existing is not None and existing.mode == "llm":
                return existing

            deterministic = _deterministic_run_explanation(run)
            saved_at = datetime.now(UTC)
            if self._explainer is None:
                explanation = RunLLMExplanation(
                    run_id=run.run_id,
                    mode="deterministic",
                    text=deterministic,
                    degraded=True,
                    message="LLM 解释未配置，已降级为确定性模板",
                    model="",
                    saved_at=saved_at,
                    requested_by=role.value,
                )
            else:
                user_prompt = self._build_explanation_user_prompt(run, deterministic)
                facts: dict[str, Any] = {
                    "sku": run.sku,
                    "asOf": run.as_of.isoformat(),
                    "status": run.status.value,
                    "stopReason": (
                        run.stop_reason.value if run.stop_reason is not None else None
                    ),
                    "approvalRoute": (
                        run.approval_route.value if run.approval_route is not None else None
                    ),
                }
                for key, raw in (("decision", run.decision_json), ("supplier", run.supplier_json)):
                    parsed_fact: Any = raw
                    if isinstance(raw, str) and raw.strip():
                        try:
                            parsed_fact = json.loads(raw)
                        except (TypeError, ValueError):
                            parsed_fact = raw
                    facts[key] = parsed_fact
                checkpoint = self._runs.get_checkpoint(run.run_id)
                if checkpoint is not None:
                    payload_fact: Any = checkpoint.payload_json
                    try:
                        payload_fact = json.loads(checkpoint.payload_json)
                    except (TypeError, ValueError):
                        payload_fact = checkpoint.payload_json
                    facts["checkpoint"] = payload_fact
                max_attempts = 2 if self._llm_max_calls_per_run >= 2 else 1
                explanation = RunLLMExplanation(
                    run_id=run.run_id,
                    mode="deterministic",
                    text=deterministic,
                    degraded=True,
                    message="LLM 解释未配置，已降级为确定性模板",
                    model="",
                    saved_at=saved_at,
                    requested_by=role.value,
                )
                for attempt in range(1, max_attempts + 1):
                    try:
                        raw_text = self._explainer.explain(
                            system_prompt=_SUPPLY_CHAIN_EXPLANATION_SYSTEM_PROMPT,
                            user_prompt=user_prompt,
                        )
                    except Exception as exc:  # 解释失败一律降级，不阻塞运行与历史
                        logging.getLogger(__name__).warning(
                            "供应链运行 %s 的 LLM 解释失败，已降级为确定性模板：%s",
                            run.run_id,
                            exc.__class__.__name__,
                        )
                        explanation = RunLLMExplanation(
                            run_id=run.run_id,
                            mode="deterministic",
                            text=deterministic,
                            degraded=True,
                            message=(
                                "LLM 解释失败，已降级为确定性模板："
                                f"{exc.__class__.__name__}"
                            ),
                            model="",
                            saved_at=saved_at,
                            requested_by=role.value,
                        )
                        break
                    cleaned, replaced = guard_explanation(raw_text)
                    if not cleaned.strip():
                        explanation = RunLLMExplanation(
                            run_id=run.run_id,
                            mode="deterministic",
                            text=deterministic,
                            degraded=True,
                            message="LLM 返回空解释，已降级为确定性模板",
                            model="",
                            saved_at=saved_at,
                            requested_by=role.value,
                        )
                        break
                    mismatches = explanation_number_mismatches(
                        cleaned, facts, reference_text=deterministic
                    )
                    if mismatches:
                        # 第 205 轮 N3：生成后数字校验失败日志不含正文/事实内容
                        logging.getLogger(__name__).warning(
                            "供应链运行 %s 的 LLM 解释第 %s 次生成含 %s 个不可溯源数字",
                            run.run_id,
                            attempt,
                            len(mismatches),
                        )
                        if attempt < max_attempts:
                            continue
                        explanation = RunLLMExplanation(
                            run_id=run.run_id,
                            mode="deterministic",
                            text=deterministic,
                            degraded=True,
                            message="LLM 解释含不可溯源数字，已降级为确定性模板",
                            model="",
                            saved_at=saved_at,
                            requested_by=role.value,
                        )
                        break
                    explanation = RunLLMExplanation(
                        run_id=run.run_id,
                        mode="llm",
                        text=cleaned,
                        guarded=bool(replaced),
                        replaced_claims=replaced,
                        degraded=False,
                        message="",
                        model=self._llm_model,
                        saved_at=saved_at,
                        requested_by=role.value,
                    )
                    break
            payload = llm_explanation_payload(explanation)
            updated = replace(
                run,
                llm_explanation_json=json.dumps(
                    payload, ensure_ascii=False, sort_keys=True
                ),
            )
            self._runs.save(updated)
            return explanation


    def _build_explanation_user_prompt(self, run: Run, deterministic: str) -> str:
        """拼装 LLM 解释输入：只提供既有字段与确定性解释，不重算任何数字。"""
        checkpoint = self._runs.get_checkpoint(run.run_id)
        lines = [
            "以下为规则引擎已确定的运行字段，请仅据此解释，不得演算或改数字：",
            f"SKU：{run.sku}",
            f"观察日：{run.as_of.isoformat()}",
            f"状态：{run.status.value}",
            (
                f"停止原因：{run.stop_reason.value}"
                if run.stop_reason is not None
                else "停止原因：无"
            ),
            (
                f"审批路由：{run.approval_route.value}"
                if run.approval_route is not None
                else "审批路由：无"
            ),
            f"确定性解释：{deterministic}",
            f"决策快照（JSON）：{run.decision_json or '无'}",
            f"供应商推荐（JSON）：{run.supplier_json or '无'}",
        ]
        if checkpoint is not None:
            lines.append(
                f"最新检查点（{checkpoint.step}）：{checkpoint.payload_json}"
            )
        return "\n".join(lines)

    def list_replenishment_candidates(
        self,
        *,
        status: ReplenishmentItemStatus | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> ReplenishmentCandidateScan:
        """分页读取最近一次成功补货扫描批次中有决策结果的明细（纯数据库查询）。

        有决策结果指明细保存了 `decision_json`（建议补货、无需补货、无合规供应商）。

        Args:
            status: 可选明细状态过滤；缺省返回全部有决策结果的明细。
            page: 页码（从 1 开始）。
            page_size: 每页条数（1~200，默认 50）。

        Returns:
            最近成功批次摘要、分页信息与明细；无成功批次时批次为 None、明细为空。

        Raises:
            ValueError: 分页参数/状态非法或未配置扫描仓储。
        """
        if page < 1:
            raise ValueError("page must be >= 1")
        if page_size < 1 or page_size > 200:
            raise ValueError("pageSize must be between 1 and 200")
        if status is not None and not isinstance(status, ReplenishmentItemStatus):
            raise ValueError("status is invalid")
        if self._scans is None:
            raise ValueError("replenishment scan repository is not configured")
        scan = self._scans.get_latest_completed_scan()
        if scan is None:
            return ReplenishmentCandidateScan(
                scan=None,
                total=0,
                page=page,
                page_size=page_size,
                items=[],
            )
        offset = (page - 1) * page_size
        items = self._scans.list_items(
            scan.scan_id,
            status=status,
            has_decision=True,
            limit=page_size,
            offset=offset,
        )
        total = self._scans.count_items(
            scan.scan_id, status=status, has_decision=True
        )
        # 推荐列表按当前生效策略重算风险与审批路由（不修改扫描快照明细）。
        active_policy = self._policies.get_active()
        if active_policy is not None:
            items = [
                self._apply_current_policy_to_candidate(item, active_policy)
                for item in items
            ]
        return ReplenishmentCandidateScan(
            scan=scan,
            total=total,
            page=page,
            page_size=page_size,
            items=items,
        )

    @staticmethod
    def _apply_current_policy_to_candidate(
        item: ReplenishmentScanItem, policy: PolicyVersion
    ) -> ReplenishmentScanItem:
        """按当前生效策略重算候选明细的风险等级、策略判定与审批路由。

        仅对有决策快照且需要采购（建议补货或建议补货量 > 0）的行重算；不落库。
        """
        if item.decision_json is None:
            return item
        if item.status is not ReplenishmentItemStatus.SUGGESTED and not (
            item.suggested_qty is not None and item.suggested_qty > 0
        ):
            return item
        try:
            decision_data = json.loads(item.decision_json)
        except (TypeError, ValueError):
            decision_data = {}
        if not isinstance(decision_data, dict):
            decision_data = {}
        risk_level = item.risk_level
        raw_cargo = decision_data.get("cargo_value")
        if raw_cargo is not None:
            try:
                risk_level = classify_risk(Decimal(str(raw_cargo)), policy.thresholds)
            except (ValueError, ArithmeticError):
                risk_level = item.risk_level
        if risk_level is None:
            risk_level = RiskLevel.LOW
        evaluation = evaluate_policy(
            ActionType.CREATE_PURCHASE_ORDER, risk_level, policy.autonomy_level
        )
        route = (
            None
            if evaluation.decision is PolicyDecision.DENY
            else ApprovalRoute(evaluation.decision.value)
        )
        return replace(
            item,
            risk_level=risk_level,
            approval_route=route,
            policy_decision=evaluation.decision,
            policy_version=policy.version,
        )

    def start_replenishment_scan(
        self,
        *,
        as_of: date | None = None,
        limit: int | None = None,
        skus: Sequence[str] | None = None,
        role: Role,
        trigger: ScanTrigger = ScanTrigger.MANUAL,
        triggered_by: str = "",
        max_skus: int = 100,
        retry_of: str | None = None,
    ) -> ReplenishmentScan:
        """创建运行中的补货扫描批次并持久化参数（同一时刻只允许一个扫描）。

        Args:
            as_of: 观察日；缺省取配置的默认观察日。
            limit: 最多扫描的补货清单 SKU 数量（1~500）；缺省扫描全部。
            skus: 可选 SKU 过滤列表（去重后 1~max_skus 个），仅保留补货清单内的 SKU。
            role: 触发角色，需具备 run 权限。
            trigger: 触发来源（manual/script/schedule/retry）。
            triggered_by: 触发人标识；缺省使用角色名。
            max_skus: SKU 列表数量上限，手动创建默认 100，重试失败项最多 500。
            retry_of: 重试来源批次 ID（写入 params_json 供审计）。

        Returns:
            新建的 running 状态扫描批次。

        Raises:
            PermissionDenied: 角色无 run 权限。
            ScanInProgressError: 已有运行中的扫描批次。
            ValueError: 观察日缺失、limit/skus 非法或未配置扫描仓储。
        """
        check_permission(role, Permission.RUN)
        if self._scans is None:
            raise ValueError("replenishment scan repository is not configured")
        resolved_as_of = as_of if as_of is not None else self._scan_default_as_of
        if resolved_as_of is None:
            raise ValueError("as_of is required")
        if limit is not None and (limit < 1 or limit > 500):
            raise ValueError("limit must be between 1 and 500")
        if max_skus < 1 or max_skus > 500:
            raise ValueError("max_skus must be between 1 and 500")
        normalized_skus = self._normalize_scan_skus(skus, max_items=max_skus)
        params: dict[str, Any] = {}
        if limit is not None:
            params["limit"] = limit
        if normalized_skus is not None:
            params["skus"] = normalized_skus
        if retry_of:
            params["retryOf"] = retry_of
        with _lock_for("replenishment_scan", "global"):
            if self._scans.get_running_scan() is not None:
                raise ScanInProgressError()
            scan = ReplenishmentScan(
                scan_id=_new_id("scan"),
                as_of=resolved_as_of,
                status=ReplenishmentScanStatus.RUNNING,
                trigger=trigger,
                triggered_by=triggered_by.strip() or role.value,
                params_json=_json_dumps(params) if params else None,
                started_at=datetime.now(UTC),
            )
            return self._scans.save_scan(scan)

    @staticmethod
    def _normalize_scan_skus(
        skus: Sequence[str] | None, *, max_items: int = 100
    ) -> list[str] | None:
        """去重清洗指定 SKU 列表；为空或超过 max_items 个时抛出 ValueError。"""
        if skus is None:
            return None
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw in skus:
            sku = str(raw or "").strip()
            if sku and sku not in seen:
                seen.add(sku)
                cleaned.append(sku)
        if not cleaned:
            raise ValueError("skus must not be empty")
        if len(cleaned) > max_items:
            raise ValueError(f"skus must not exceed {max_items}")
        return cleaned

    def execute_replenishment_scan(self, scan_id: str) -> ReplenishmentScan:
        """同步执行指定运行中扫描批次：逐 SKU 试算并落库明细与批次统计。

        Args:
            scan_id: 运行中扫描批次 ID。

        Returns:
            完成或失败后的扫描批次。

        Raises:
            ValueError: 未配置扫描依赖、批次不存在或批次不在 running 状态。
        """
        if self._scans is None or self._scan_data is None:
            raise ValueError("replenishment scan is not configured")
        scan = self._scans.get_scan(scan_id)
        if scan is None:
            raise ValueError(f"unknown scan: {scan_id}")
        if scan.status is not ReplenishmentScanStatus.RUNNING:
            raise ValueError(f"scan is not running: {scan_id}")
        try:
            return self._execute_scan(scan)
        except Exception as exc:
            return self._fail_scan(scan, _scan_error_text(exc))

    def run_replenishment_scan(
        self,
        *,
        as_of: date | None = None,
        limit: int | None = None,
        skus: Sequence[str] | None = None,
        role: Role,
        trigger: ScanTrigger = ScanTrigger.MANUAL,
        triggered_by: str = "",
    ) -> ReplenishmentScan:
        """创建并同步执行一次补货扫描（脚本与测试用）。"""
        scan = self.start_replenishment_scan(
            as_of=as_of,
            limit=limit,
            skus=skus,
            role=role,
            trigger=trigger,
            triggered_by=triggered_by,
        )
        return self.execute_replenishment_scan(scan.scan_id)

    def get_replenishment_scan(self, scan_id: str) -> ReplenishmentScan | None:
        """按扫描 ID 查询批次，不存在或未配置扫描仓储返回 None。"""
        if self._scans is None:
            return None
        return self._scans.get_scan(scan_id)

    def mark_interrupted_scans_failed(
        self, message: str = "服务重启，扫描被中断"
    ) -> int:
        """把遗留运行中扫描批次标记为失败（服务启动清理用），返回清理数量。"""
        if self._scans is None:
            raise ValueError("replenishment scan repository is not configured")
        return self._scans.mark_running_scans_failed(message)

    def list_replenishment_scans(
        self, *, page: int = 1, page_size: int = 20
    ) -> dict[str, Any]:
        """分页列出补货扫描批次历史（按开始时间倒序）。

        Args:
            page: 页码（≥1）。
            page_size: 每页条数（1~100）。

        Returns:
            {items, total, page, pageSize} 分页字典。

        Raises:
            ValueError: 分页参数非法或未配置扫描仓储。
        """
        if page < 1:
            raise ValueError("page must be >= 1")
        if page_size < 1 or page_size > 100:
            raise ValueError("pageSize must be between 1 and 100")
        if self._scans is None:
            raise ValueError("replenishment scan repository is not configured")
        offset = (page - 1) * page_size
        items = self._scans.list_scans(limit=page_size, offset=offset)
        return {
            "items": items,
            "total": self._scans.count_scans(),
            "page": page,
            "pageSize": page_size,
        }

    def list_replenishment_scan_items(
        self,
        scan_id: str,
        *,
        status: ReplenishmentItemStatus | None = None,
        page: int = 1,
        page_size: int = 100,
    ) -> dict[str, Any] | None:
        """分页列出指定扫描批次的明细（可按状态筛选）；批次不存在返回 None。

        Args:
            scan_id: 扫描批次 ID。
            status: 可选明细状态过滤。
            page: 页码（≥1）。
            page_size: 每页条数（1~200）。

        Returns:
            {items, total, page, pageSize} 分页字典；批次不存在返回 None。

        Raises:
            ValueError: 分页参数非法或未配置扫描仓储。
        """
        if page < 1:
            raise ValueError("page must be >= 1")
        if page_size < 1 or page_size > 200:
            raise ValueError("pageSize must be between 1 and 200")
        if self._scans is None:
            raise ValueError("replenishment scan repository is not configured")
        if self._scans.get_scan(scan_id) is None:
            return None
        offset = (page - 1) * page_size
        items = self._scans.list_items(
            scan_id, status=status, limit=page_size, offset=offset
        )
        total = self._scans.count_items(scan_id, status=status)
        return {
            "items": items,
            "total": total,
            "page": page,
            "pageSize": page_size,
        }

    def retry_failed_scan(
        self, scan_id: str, *, role: Role
    ) -> ReplenishmentScan | None:
        """以指定批次的 failed SKU 创建新的重试扫描批次（同一时刻只允许一个扫描）。

        Args:
            scan_id: 来源扫描批次 ID。
            role: 触发角色，需具备 run 权限（planner/buyer）。

        Returns:
            新建的 running 扫描批次；来源批次不存在返回 None。

        Raises:
            PermissionDenied: 角色无 run 权限。
            ScanInProgressError: 已有运行中的扫描批次。
            ValueError: 来源批次无失败项、失败 SKU 超过 500 个或未配置扫描仓储。
        """
        check_permission(role, Permission.RUN)
        if self._scans is None:
            raise ValueError("replenishment scan repository is not configured")
        source = self._scans.get_scan(scan_id)
        if source is None:
            return None
        failed_items = self._scans.list_items(
            scan_id, status=ReplenishmentItemStatus.FAILED
        )
        if not failed_items:
            raise ValueError("该扫描批次没有失败 SKU")
        failed_skus: list[str] = []
        seen: set[str] = set()
        for item in failed_items:
            if item.sku not in seen:
                seen.add(item.sku)
                failed_skus.append(item.sku)
        if len(failed_skus) > 500:
            raise ValueError("失败 SKU 超过 500 个，无法一次重试")
        return self.start_replenishment_scan(
            as_of=source.as_of,
            skus=failed_skus,
            role=role,
            trigger=ScanTrigger.RETRY,
            triggered_by=role.value,
            max_skus=500,
            retry_of=scan_id,
        )

    def delete_replenishment_scan(self, scan_id: str, *, role: Role) -> bool:
        """删除补货扫描批次及其明细（仅 planner）。

        Args:
            scan_id: 扫描批次 ID。
            role: 当前角色，需具备 delete_scan 权限。

        Returns:
            删除成功返回 True；批次不存在返回 False。

        Raises:
            PermissionDenied: 角色无 delete_scan 权限。
            ScanRunningError: 扫描批次正在运行中，拒绝删除。
            ValueError: 未配置扫描仓储。
        """
        check_permission(role, Permission.DELETE_SCAN)
        if self._scans is None:
            raise ValueError("replenishment scan repository is not configured")
        scan = self._scans.get_scan(scan_id)
        if scan is None:
            return False
        if scan.status is ReplenishmentScanStatus.RUNNING:
            raise ScanRunningError()
        return self._scans.delete_scan(scan_id)

    def reset_demo_data(self, *, role: Role) -> dict[str, int]:
        """一键重置供应链演示数据（仅 planner）：清空运行链路数据并复位本地 Fake ERP 状态。

        保留补货扫描批次、策略版本、定时扫描配置与平台控制台账本等其他数据。

        Args:
            role: 当前角色，需具备 reset_demo_data 权限。

        Returns:
            各表删除行数映射（run_checkpoints/action_ledger/approvals/drafts/
            purchase_orders/idempotency_keys/runs）。

        Raises:
            PermissionDenied: 角色无 reset_demo_data 权限。
            DemoResetUnavailableError: 当前非本地 Fake ERP 写适配器，禁止重置。
            ScanInProgressError: 存在运行中的补货扫描批次，拒绝重置。
            ValueError: 未配置演示数据重置仓储。
        """
        check_permission(role, Permission.RESET_DEMO_DATA)
        if self._demo_reset is None:
            raise ValueError("demo reset repository is not configured")
        if self._reset_erp_state is None:
            raise DemoResetUnavailableError()
        if self._scans is not None and self._scans.get_running_scan() is not None:
            raise ScanInProgressError()
        counts = self._demo_reset.clear_run_pipeline_data()
        self._reset_erp_state()
        return counts

    def run_replenishment_from_scan(
        self,
        scan_id: str,
        sku: str,
        idempotency_key: str,
        *,
        role: Role,
    ) -> Run | None:
        """按扫描批次明细快照创建补货运行（不重新调用 ERP 只读端口）。

        Args:
            scan_id: 扫描批次 ID。
            sku: 批次内 SKU。
            idempotency_key: 客户端幂等键。
            role: 操作角色，需具备 run 权限（planner/buyer）。

        Returns:
            新建或已存在的运行记录；扫描批次或明细不存在返回 None。

        Raises:
            PermissionDenied: 当前角色无 run 权限。
            ValueError: 参数为空、批次未完成、SKU 无决策结果或未配置扫描仓储。
        """
        check_permission(role, Permission.RUN)
        cleaned_sku = sku.strip()
        if not cleaned_sku:
            raise ValueError("sku is required")
        if not idempotency_key.strip():
            raise ValueError("idempotency_key is required")
        if self._scans is None:
            raise ValueError("replenishment scan repository is not configured")
        scan = self._scans.get_scan(scan_id)
        if scan is None:
            return None
        if scan.status is not ReplenishmentScanStatus.COMPLETED:
            raise ValueError("仅已完成扫描批次可生成补货决策")
        item = self._scans.get_item(scan_id, cleaned_sku)
        if item is None:
            return None
        has_decision = item.decision_json is not None and (
            item.status in (
                ReplenishmentItemStatus.SUGGESTED,
                ReplenishmentItemStatus.NO_REPLENISHMENT,
            )
            or (
                item.status is ReplenishmentItemStatus.STOPPED
                and item.stop_reason is StopReason.NO_COMPLIANT_SUPPLIER
            )
        )
        if not has_decision:
            raise ValueError("该 SKU 无决策结果，无法生成补货决策")

        payload_hash = _scan_run_payload_hash(scan.scan_id, cleaned_sku)
        with _lock_for("run", idempotency_key):
            existing = self._idempotency_keys.get(idempotency_key)
            if existing is not None:
                if existing.payload_hash != payload_hash:
                    return self._create_conflict_run(
                        sku=cleaned_sku,
                        as_of=scan.as_of,
                        idempotency_key=idempotency_key,
                        role=role,
                    )
                run = self._runs.get(existing.ref_id)
                if run is None:
                    raise ValueError(
                        f"idempotency key points to missing run: {idempotency_key}"
                    )
                return run

            run_id = _new_id("run")
            record = IdempotencyRecord(
                key=idempotency_key,
                payload_hash=payload_hash,
                ref_type="run",
                ref_id=run_id,
                scope="run",
            )
            try:
                registered = self._idempotency_keys.insert(record)
            except IdempotencyConflictError:
                return self._create_conflict_run(
                    sku=cleaned_sku,
                    as_of=scan.as_of,
                    idempotency_key=idempotency_key,
                    role=role,
                )
            except ValueError:
                # 并发竞争落后：重新读取胜者的幂等映射。
                existing = self._idempotency_keys.get(idempotency_key)
                if existing is not None and existing.payload_hash == payload_hash:
                    run = self._runs.get(existing.ref_id)
                    if run is not None:
                        return run
                return self._create_conflict_run(
                    sku=cleaned_sku,
                    as_of=scan.as_of,
                    idempotency_key=idempotency_key,
                    role=role,
                )
            if registered.ref_id != run_id:
                run = self._runs.get(registered.ref_id)
                if run is not None:
                    return run
                raise ValueError(
                    f"idempotency key points to missing run: {idempotency_key}"
                )

            run = Run(
                run_id=run_id,
                sku=cleaned_sku,
                as_of=scan.as_of,
                idempotency_key=idempotency_key,
                status=RunStatus.RUNNING,
                created_by=role.value,
            )
            self._runs.save(run)
            try:
                return self._execute_run_from_scan(
                    run, scan, item, role=role
                )
            except Exception as exc:
                current = self._runs.get(run_id) or run
                return self._fail_run(current, exc)

    def _execute_run_from_scan(
        self,
        run: Run,
        scan: ReplenishmentScan,
        item: ReplenishmentScanItem,
        *,
        role: Role,
    ) -> Run:
        """按扫描快照明细推进运行：无需补货完成、无合规供应商停止、建议补货走采购执行。"""
        if item.status is ReplenishmentItemStatus.NO_REPLENISHMENT:
            completed = replace(
                run,
                status=RunStatus.COMPLETED,
                decision_json=item.decision_json,
                supplier_json=None,
                approval_route=None,
                explanation=item.explanation,
            )
            saved = self._runs.save(completed)
            self._save_checkpoint(run.run_id, "completed", {"suggested_qty": 0})
            self._append_ledger(
                action_type=ActionType.READ,
                object_type="run",
                object_id=run.run_id,
                result="success",
                idempotency_key=run.idempotency_key,
                policy_version=item.policy_version or self._safe_policy_version(),
                detail={
                    "suggested_qty": 0,
                    "source_scan_id": scan.scan_id,
                },
            )
            return saved

        if item.status is ReplenishmentItemStatus.STOPPED:
            reason = item.stop_reason or StopReason.NO_COMPLIANT_SUPPLIER
            stopped = replace(
                run,
                status=RunStatus.STOPPED,
                stop_reason=reason,
                decision_json=item.decision_json,
                supplier_json=None,
                approval_route=None,
                explanation=item.explanation
                or build_explanation(sku=run.sku, stop_reason=reason),
            )
            saved = self._runs.save(stopped)
            self._save_checkpoint(run.run_id, "stopped", {"stop_reason": reason.value})
            self._append_ledger(
                action_type=ActionType.READ,
                object_type="run",
                object_id=run.run_id,
                result="stopped",
                idempotency_key=run.idempotency_key,
                policy_version=item.policy_version or self._safe_policy_version(),
                detail={
                    "stop_reason": reason.value,
                    "source_scan_id": scan.scan_id,
                },
            )
            return saved

        try:
            decision_data = json.loads(item.decision_json or "{}")
        except (TypeError, ValueError):
            decision_data = {}
        if not isinstance(decision_data, dict):
            decision_data = {}
        try:
            suggested_qty = int(
                item.suggested_qty
                if item.suggested_qty is not None
                else decision_data.get("suggested_qty")
            )
            unit_cost = Decimal(str(decision_data.get("unit_cost", "0")))
            cargo_value = Decimal(str(decision_data.get("cargo_value", "0")))
            currency = str(decision_data.get("currency") or "CNY")
        except (TypeError, ValueError, InvalidOperation) as exc:
            raise ValueError("扫描决策快照不完整，无法生成补货决策") from exc
        supplier_id = item.recommended_supplier or ""
        if suggested_qty <= 0 or not supplier_id or item.supplier_json is None:
            raise ValueError("扫描决策快照不完整，无法生成补货决策")

        # 按当前生效策略阈值重新分级风险并判定控制面路由（仅本地计算，不读取 ERP），
        # 避免沿用扫描时策略的低风险结论导致低阈值策略被绕过。
        active_policy = self._policies.get_active()
        try:
            risk_level = classify_risk(cargo_value, active_policy.thresholds)
        except ValueError as exc:
            raise ValueError("扫描决策快照不完整，无法生成补货决策") from exc
        evaluation = evaluate_policy(
            ActionType.CREATE_PURCHASE_ORDER,
            risk_level,
            active_policy.autonomy_level,
        )
        final_route = (
            None
            if evaluation.decision is PolicyDecision.DENY
            else ApprovalRoute(evaluation.decision.value)
        )
        approval_route_value = final_route.value if final_route is not None else "deny"
        decision_data = {
            **decision_data,
            "policy_version": active_policy.version,
            "risk_level": risk_level.value,
            "approval_route": approval_route_value,
        }
        decision_json = _json_dumps(decision_data)
        # 按当前生效策略重评结果重建解释，避免残留扫描时的策略版本与审批路由文案。
        explanation = _explanation_from_snapshot(
            decision_data=decision_data,
            supplier_json=item.supplier_json,
            sku=run.sku,
            risk_level=risk_level,
            approval_route=approval_route_value,
            policy_version=active_policy.version,
            evaluation=evaluation,
            autonomy_level=active_policy.autonomy_level,
        )

        draft = Draft(
            draft_id=_new_id("drf"),
            sku=run.sku,
            supplier_id=supplier_id,
            quantity=suggested_qty,
            unit_cost=unit_cost,
            cargo_value=cargo_value,
            currency=currency,
            status=DraftStatus.DRAFT,
            idempotency_key=run.idempotency_key,
            created_by=role.value,
            run_id=run.run_id,
        )
        draft = self._drafts.save(draft)
        self._append_ledger(
            action_type=ActionType.READ,
            object_type="run",
            object_id=run.run_id,
            result="success",
            idempotency_key=run.idempotency_key,
            policy_version=active_policy.version,
            risk_level=risk_level,
            detail={
                "draft_id": draft.draft_id,
                "suggested_qty": suggested_qty,
                "policy_decision": evaluation.decision.value,
                "source_scan_id": scan.scan_id,
            },
        )
        if evaluation.decision is PolicyDecision.DENY:
            stopped = replace(
                run,
                status=RunStatus.STOPPED,
                decision_json=decision_json,
                supplier_json=item.supplier_json,
                approval_route=None,
                explanation=explanation,
            )
            saved = self._runs.save(stopped)
            self._save_checkpoint(
                run.run_id,
                "denied",
                {
                    "draft_id": draft.draft_id,
                    "policy_decision": evaluation.decision.value,
                },
            )
            self._append_ledger(
                action_type=ActionType.CREATE_PURCHASE_ORDER,
                object_type="draft",
                object_id=draft.draft_id,
                result="denied",
                idempotency_key=run.idempotency_key,
                policy_version=active_policy.version,
                risk_level=risk_level,
                detail={
                    "run_id": run.run_id,
                    "policy_decision": evaluation.decision.value,
                    "autonomy_level": active_policy.autonomy_level.value,
                },
            )
            return saved

        running = replace(
            run,
            status=RunStatus.RUNNING,
            decision_json=decision_json,
            supplier_json=item.supplier_json,
            approval_route=final_route,
            explanation=explanation,
        )
        saved = self._runs.save(running)
        self._save_checkpoint(
            run.run_id,
            "decision_completed",
            {
                "draft_id": draft.draft_id,
                "risk_level": risk_level.value,
                "approval_route": final_route.value if final_route else None,
                "required_approvers": list(evaluation.required_approvers),
            },
        )
        po = self.create_purchase_order_from_draft(
            draft.draft_id, role=role, order_date=run.as_of
        )
        if final_route is ApprovalRoute.AUTO:
            lead_time_days = _lead_time_from_supplier_json(item.supplier_json)
            if lead_time_days is None:
                lead_time_days = int(decision_data.get("lead_time_days") or 0)
            try:
                return self._execute_purchase_order(
                    saved,
                    po,
                    approval=None,
                    as_of=run.as_of,
                    role=role,
                    lead_time_days=lead_time_days,
                )
            except Exception as exc:
                current = self._runs.get(run.run_id) or saved
                return self._fail_run(current, exc)

        approvals = self._approvals.find_by_po(po.po_id)
        approval = approvals[-1] if approvals else None
        required = approval.required_approvers if approval is not None else ()
        pending = replace(
            saved,
            status=RunStatus.PENDING_APPROVAL,
            explanation=(
                f"{explanation}待审批（审批单 {approval.approval_id if approval else ''}，"
                f"所需审批人：{'、'.join(required)}）。"
            ),
        )
        saved_pending = self._runs.save(pending)
        self._save_checkpoint(
            run.run_id,
            "pending_approval",
            {
                "po_id": po.po_id,
                "approval_id": approval.approval_id if approval is not None else None,
                "approval_route": final_route.value if final_route else None,
                "required_approvers": list(required),
            },
        )
        return saved_pending

    def _schedule_view(
        self,
        schedule: ReplenishmentScanSchedule,
        *,
        now: datetime | None = None,
    ) -> ReplenishmentScanScheduleView:
        """构造定时扫描配置视图并计算下次执行时间（暂停时为 None）。"""
        next_run_at = None
        if schedule.enabled:
            current = now or datetime.now(UTC)
            next_run_at = compute_next_scan_run(
                schedule.daily_time, now=current, timezone=self._scan_timezone
            )
        return ReplenishmentScanScheduleView(schedule=schedule, next_run_at=next_run_at)

    def get_replenishment_scan_schedule(
        self, *, role: Role, now: datetime | None = None
    ) -> ReplenishmentScanScheduleView:
        """读取定时扫描配置与下次执行时间（只读权限）。

        Args:
            role: 当前角色。
            now: 可选当前时间（测试注入）；缺省取当前 UTC 时间。

        Returns:
            定时配置视图。

        Raises:
            PermissionDenied: 角色无 read 权限（finance）。
            ValueError: 未配置定时配置仓储。
        """
        check_permission(role, Permission.READ)
        if self._schedules is None:
            raise ValueError("replenishment scan schedule repository is not configured")
        schedule = self._schedules.get_schedule() or ReplenishmentScanSchedule()
        return self._schedule_view(schedule, now=now)

    def update_replenishment_scan_schedule(
        self,
        *,
        enabled: bool,
        daily_time: str,
        as_of: date | None,
        role: Role,
        now: datetime | None = None,
    ) -> ReplenishmentScanScheduleView:
        """更新定时扫描配置（仅 planner）；保存后返回配置与下次执行时间。

        Args:
            enabled: 是否启用定时扫描（False 为暂停）。
            daily_time: 每日执行时间 HH:MM。
            as_of: 定时扫描观察日；None 表示使用配置默认观察日。
            role: 当前角色，需具备 manage_scan_schedule 权限。
            now: 可选当前时间（测试注入）。

        Returns:
            更新后的定时配置视图。

        Raises:
            PermissionDenied: 角色无 manage_scan_schedule 权限。
            ValueError: 时间格式非法或未配置定时配置仓储。
        """
        check_permission(role, Permission.MANAGE_SCAN_SCHEDULE)
        if self._schedules is None:
            raise ValueError("replenishment scan schedule repository is not configured")
        current = now or datetime.now(UTC)
        schedule = ReplenishmentScanSchedule(
            enabled=bool(enabled),
            daily_time=str(daily_time or "").strip(),
            as_of=as_of,
            updated_by=role.value,
            updated_at=current,
        )
        saved = self._schedules.save_schedule(schedule)
        return self._schedule_view(saved, now=current)

    def run_scheduled_scan(self) -> ReplenishmentScan | None:
        """执行一次应用内定时扫描：暂停、配置缺失或已有扫描运行时跳过。

        Returns:
            新建并执行完成的扫描批次；跳过时返回 None。

        Raises:
            ValueError: 未配置扫描仓储/定时配置仓储。
        """
        if self._scans is None or self._schedules is None:
            raise ValueError("replenishment scan is not configured")
        schedule = self._schedules.get_schedule()
        if schedule is None or not schedule.enabled:
            return None
        as_of = schedule.as_of if schedule.as_of is not None else self._scan_default_as_of
        if as_of is None:
            return None
        if self._scans.get_running_scan() is not None:
            return None
        try:
            scan = self.start_replenishment_scan(
                as_of=as_of,
                role=Role.PLANNER,
                trigger=ScanTrigger.SCHEDULE,
                triggered_by="scheduler",
            )
        except ScanInProgressError:
            return None
        return self.execute_replenishment_scan(scan.scan_id)

    def _execute_scan(self, scan: ReplenishmentScan) -> ReplenishmentScan:
        """执行扫描主流程：批量预读主数据、并发查销量、逐 SKU 分类落库。"""
        if self._scans is None or self._scan_data is None:
            raise ValueError("replenishment scan is not configured")
        params = json.loads(scan.params_json) if scan.params_json else {}
        limit = params.get("limit") if isinstance(params, dict) else None
        requested_skus = params.get("skus") if isinstance(params, dict) else None

        try:
            context = self._scan_data.load_scan_context()
        except DataSourceError as exc:
            return self._fail_scan(scan, _scan_error_text(exc))
        try:
            active_policy = self._policies.get_active()
        except Exception as exc:
            return self._fail_scan(
                scan, f"读取生效策略失败：{exc.__class__.__name__}"
            )

        candidates = [
            item for item in context.reference_items if item.suggested_qty > 0
        ]
        if requested_skus is not None:
            wanted = {
                str(sku).strip() for sku in requested_skus if str(sku).strip()
            }
            candidates = [item for item in candidates if item.sku in wanted]
            if not candidates:
                return self._fail_scan(scan, "指定的 SKU 不在待补货清单中")
        if isinstance(limit, int) and limit >= 0:
            candidates = candidates[:limit]

        daily_results = self._load_scan_daily_avgs(
            [item.sku for item in candidates], scan.as_of
        )
        items = [
            self._build_scan_item(
                scan,
                item,
                daily_results.get(item.sku),
                context,
                active_policy,
            )
            for item in candidates
        ]
        suggested_count = sum(
            1 for item in items if item.status is ReplenishmentItemStatus.SUGGESTED
        )
        no_replenishment_count = sum(
            1
            for item in items
            if item.status is ReplenishmentItemStatus.NO_REPLENISHMENT
        )
        stopped_count = sum(
            1 for item in items if item.status is ReplenishmentItemStatus.STOPPED
        )
        failed_count = sum(
            1 for item in items if item.status is ReplenishmentItemStatus.FAILED
        )
        status = ReplenishmentScanStatus.COMPLETED
        error_message: str | None = None
        if items and failed_count == len(items):
            status = ReplenishmentScanStatus.FAILED
            first_error = next(
                (item.error_message for item in items if item.error_message), ""
            )
            error_message = (
                f"全部 SKU 扫描失败：{first_error}" if first_error else "全部 SKU 扫描失败"
            )
        if items:
            try:
                self._scans.save_items(items)
            except Exception as exc:
                return self._fail_scan(scan, _scan_error_text(exc))
        finished = replace(
            scan,
            status=status,
            scanned_count=len(items),
            suggested_count=suggested_count,
            no_replenishment_count=no_replenishment_count,
            stopped_count=stopped_count,
            failed_count=failed_count,
            error_message=error_message,
            finished_at=datetime.now(UTC),
        )
        return self._scans.save_scan(finished)

    def _load_scan_daily_avgs(
        self, skus: Sequence[str], as_of: date
    ) -> dict[str, Decimal | None | Exception]:
        """按配置并发度逐 SKU 查询日均销量；单 SKU 数据源异常记录为异常值。"""
        results: dict[str, Decimal | None | Exception] = {}
        if not skus:
            return results
        if self._scan_concurrency <= 1 or len(skus) == 1:
            for sku in skus:
                try:
                    results[sku] = self._sales.daily_avg(sku, as_of)
                except DataSourceError as exc:
                    results[sku] = exc
            return results
        workers = max(1, min(self._scan_concurrency, len(skus)))
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {
                executor.submit(self._sales.daily_avg, sku, as_of): sku
                for sku in skus
            }
            for future in as_completed(futures):
                sku = futures[future]
                try:
                    results[sku] = future.result()
                except DataSourceError as exc:
                    results[sku] = exc
        return results

    def _build_scan_item(
        self,
        scan: ReplenishmentScan,
        reference: ReplenishmentReferenceItem,
        daily_result: Decimal | None | Exception,
        context: ReplenishmentScanContext,
        active_policy: PolicyVersion,
    ) -> ReplenishmentScanItem:
        """根据销量结果与批量主数据生成单个 SKU 的扫描明细快照。"""
        base: dict[str, Any] = {
            "scan_id": scan.scan_id,
            "sku": reference.sku,
            "as_of": scan.as_of,
            "reference_suggested_qty": reference.suggested_qty,
            "reference_daily_sales": reference.daily_sales,
            "urgency": reference.urgency,
            "status_text": reference.status_text,
            "suggested_purchase_date": reference.suggested_purchase_date,
        }
        if isinstance(daily_result, Exception):
            return ReplenishmentScanItem(
                **base,
                status=ReplenishmentItemStatus.FAILED,
                error_message=_scan_error_text(daily_result),
            )
        if daily_result is None:
            reason = StopReason.MISSING_SALES
            return ReplenishmentScanItem(
                **base,
                status=ReplenishmentItemStatus.STOPPED,
                stop_reason=reason,
                explanation=build_explanation(sku=reference.sku, stop_reason=reason),
                policy_version=active_policy.version,
            )
        rule = context.rules.get(reference.sku)
        if rule is None:
            return ReplenishmentScanItem(
                **base,
                status=ReplenishmentItemStatus.FAILED,
                error_message="商品主数据缺失，无法计算补货规则",
            )
        inventory = context.inventories.get(
            reference.sku, InventorySnapshot(0, 0, 0, 0)
        )
        transfers = context.transfers.get(reference.sku, [])
        quotes = context.suppliers.get(reference.sku, [])
        try:
            decision = compute_replenishment(
                sku=reference.sku,
                as_of=scan.as_of,
                daily_avg=daily_result,
                inventory=inventory,
                in_transit=transfers,
                rule=rule,
                budget=self._budget,
                existing_draft_quantity=None,
                policy=active_policy,
            )
        except StopConditionError as exc:
            return ReplenishmentScanItem(
                **base,
                status=ReplenishmentItemStatus.STOPPED,
                stop_reason=exc.reason,
                explanation=build_explanation(sku=reference.sku, stop_reason=exc.reason),
                policy_version=active_policy.version,
            )
        decision_json = _json_dumps(_decision_to_dict(decision))
        if decision.suggested_qty == 0:
            explanation = build_explanation(sku=reference.sku, decision=decision)
            return ReplenishmentScanItem(
                **base,
                status=ReplenishmentItemStatus.NO_REPLENISHMENT,
                decision_json=decision_json,
                risk_level=decision.risk_level,
                approval_route=decision.approval_route,
                suggested_qty=0,
                policy_version=decision.policy_version,
                explanation=f"{explanation}建议补货量为 0，无需创建草稿或采购单。",
            )
        try:
            supplier = select_supplier(quotes)
        except StopConditionError as exc:
            return ReplenishmentScanItem(
                **base,
                status=ReplenishmentItemStatus.STOPPED,
                stop_reason=exc.reason,
                decision_json=decision_json,
                suggested_qty=decision.suggested_qty,
                risk_level=decision.risk_level,
                policy_version=active_policy.version,
                explanation=build_explanation(sku=reference.sku, stop_reason=exc.reason),
            )
        evaluation = evaluate_policy(
            ActionType.CREATE_PURCHASE_ORDER,
            decision.risk_level,
            active_policy.autonomy_level,
        )
        # 建议补货明细记录当前策略判定的实际审批路由（而非仅按风险映射）。
        effective_route = (
            None
            if evaluation.decision is PolicyDecision.DENY
            else ApprovalRoute(evaluation.decision.value)
        )
        decision_data = json.loads(decision_json)
        if isinstance(decision_data, dict):
            decision_data["approval_route"] = (
                effective_route.value if effective_route is not None else "deny"
            )
            decision_json = _json_dumps(decision_data)
        explanation = build_explanation(
            sku=reference.sku,
            decision=decision,
            supplier=supplier,
            policy_decision=evaluation.decision,
            autonomy_level=active_policy.autonomy_level,
        )
        return ReplenishmentScanItem(
            **base,
            status=ReplenishmentItemStatus.SUGGESTED,
            decision_json=decision_json,
            supplier_json=_json_dumps(_supplier_to_dict(supplier)),
            policy_decision=evaluation.decision,
            autonomy_level=active_policy.autonomy_level,
            policy_version=active_policy.version,
            risk_level=decision.risk_level,
            approval_route=effective_route,
            recommended_supplier=supplier.recommended.supplier_id,
            suggested_qty=decision.suggested_qty,
            explanation=explanation,
        )

    def _fail_scan(self, scan: ReplenishmentScan, message: str) -> ReplenishmentScan:
        """把扫描批次标记为失败并记录脱敏原因。"""
        if self._scans is None:
            raise ValueError("replenishment scan repository is not configured")
        finished = replace(
            scan,
            status=ReplenishmentScanStatus.FAILED,
            error_message=message[:500],
            finished_at=datetime.now(UTC),
        )
        return self._scans.save_scan(finished)

    def list_runs(self) -> list[Run]:
        """列出全部运行记录（按创建时间升序）。"""
        return self._runs.list()

    def get_run_checkpoint(self, run_id: str) -> RunCheckpoint | None:
        """取运行记录的最新检查点，不存在返回 None。"""
        return self._runs.get_checkpoint(run_id)

    def get_draft(self, draft_id: str) -> Draft | None:
        """按 ID 查询补货草稿，不存在返回 None。"""
        return self._drafts.get(draft_id)

    def list_drafts(self) -> list[Draft]:
        """列出全部补货草稿（按创建时间升序）。"""
        return self._drafts.list()

    def get_approval(self, approval_id: str) -> Approval | None:
        """按 ID 查询审批单，不存在返回 None。"""
        return self._approvals.get(approval_id)

    def list_approvals(self) -> list[Approval]:
        """列出全部审批单（按创建时间升序）。"""
        return self._approvals.list()

    def find_run_id_for_approval(self, approval: Approval) -> str | None:
        """按审批单关联的采购单/草稿定位所属运行 ID，找不到返回 None。"""
        po = self._purchase_orders.get(approval.po_id) if approval.po_id else None
        run = self._run_for_po(po)
        return run.run_id if run is not None else None

    def get_purchase_order(self, po_id: str) -> PurchaseOrder | None:
        """按 ID 查询采购订单，不存在返回 None。"""
        return self._purchase_orders.get(po_id)

    def list_purchase_orders(self, *, sku: str | None = None) -> list[PurchaseOrder]:
        """列出采购订单，可按 SKU 过滤（按创建时间升序）。"""
        return self._purchase_orders.list(sku=sku)

    def query_ledger(self, filters: LedgerFilter) -> LedgerQueryResult:
        """按过滤条件查询动作账本与聚合计数。"""
        return query_ledger(self._ledger, filters)

    def list_policy_versions(self) -> PolicyVersionsView:
        """返回当前生效策略版本与全部已登记策略版本。"""
        versions = self._policies.list()
        try:
            active: PolicyVersion | None = self._policies.get_active()
        except ValueError:
            active = None
        return PolicyVersionsView(active=active, versions=versions)

    def route_control_plane_action(
        self,
        *,
        module: str = "supply_chain",
        action: ActionType,
        amount: Decimal,
        agent: str = "",
        target: str = "",
        autonomy_level: AutonomyLevel | None = None,
    ) -> ControlPlaneRouteResult:
        """控制面路由判定：风险分级 → 策略矩阵 → 写动作账本（不改变业务状态）。

        只读动作始终 auto；付款动作始终 deny；其余写操作按当前生效策略阈值与
        自治档（可由调用方临时模拟覆盖，不写回策略）判定并记录一条账本。

        Args:
            module: 动作所属模块，当前仅支持 supply_chain。
            action: 动作类型。
            amount: 金额（非负有限 Decimal）。
            agent: 发起动作的 Agent 标识（空白时使用 procurement_agent）。
            target: 动作对象（可选）。
            autonomy_level: 可选模拟自治档；缺省使用当前生效策略版本自治档。

        Returns:
            ControlPlaneRouteResult（含风险、判定、审批人、策略版本与账本 ID）。

        Raises:
            ValueError: 模块不支持、动作/金额/自治档非法或没有生效策略版本。
        """
        cleaned_module = (module or "").strip()
        if cleaned_module != "supply_chain":
            raise ValueError("暂不支持该模块的控制面路由")
        if not isinstance(action, ActionType):
            raise ValueError("不支持的动作类型")
        if (
            not isinstance(amount, Decimal)
            or not amount.is_finite()
            or amount < 0
        ):
            raise ValueError("金额必须是非负有限数值")
        cleaned_agent = " ".join((agent or "").split()) or "procurement_agent"
        cleaned_target = " ".join((target or "").split())
        if len(cleaned_agent) > 64:
            raise ValueError("agent 长度不能超过 64")
        if len(cleaned_target) > 128:
            raise ValueError("target 长度不能超过 128")

        policy = self._policies.get_active()
        thresholds = policy.thresholds
        effective_autonomy = autonomy_level or policy.autonomy_level
        if not isinstance(effective_autonomy, AutonomyLevel):
            raise ValueError("不支持的自治档")
        autonomy_overridden = effective_autonomy is not policy.autonomy_level
        risk_level = classify_risk(amount, thresholds)
        evaluation = evaluate_policy(action, risk_level, effective_autonomy)
        approval_required = evaluation.decision in (
            PolicyDecision.APPROVAL,
            PolicyDecision.MULTI_APPROVAL,
        )
        if action is ActionType.READ:
            action_note = "只读动作始终自动放行（auto）"
        elif action is ActionType.PAYMENT:
            action_note = "付款动作始终拒绝自动执行（deny），需人工处理"
        else:
            action_note = (
                f"写操作在 {effective_autonomy.value} 自治档与 {risk_level.value} "
                f"风险下判定为 {evaluation.decision.value}"
            )
        approver_text = (
            f"，所需审批人：{'、'.join(evaluation.required_approvers)}"
            if approval_required
            else ""
        )
        explanation = (
            f"{action_note}（金额 {_fmt_decimal(amount)}，策略版本 {policy.version}"
            f"{approver_text}）"
        )
        ledger_object_id = _new_id("route")
        ledger = self._append_ledger(
            action_type=action,
            object_type="control_plane",
            object_id=ledger_object_id,
            result=evaluation.decision.value,
            idempotency_key=None,
            policy_version=policy.version,
            risk_level=risk_level,
            detail={
                "module": cleaned_module,
                "action": action.value,
                "amount": _decimal_str(amount),
                "agent": cleaned_agent,
                "target": cleaned_target,
                "riskLevel": risk_level.value,
                "decision": evaluation.decision.value,
                "approvalRequired": approval_required,
                "requiredApprovers": list(evaluation.required_approvers),
                "autonomyLevel": effective_autonomy.value,
                "policyAutonomyLevel": policy.autonomy_level.value,
                "autonomyOverridden": autonomy_overridden,
            },
        )
        return ControlPlaneRouteResult(
            module=cleaned_module,
            action=action,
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
            thresholds=thresholds,
            ledger_record_id=ledger.record_id,
            ledger_object_id=ledger_object_id,
            explanation=explanation,
        )

    def rollback_policy_version(self, version: str, *, role: Role) -> PolicyVersion:
        """回滚当前生效策略版本到指定已登记版本（FR-039）。

        Args:
            version: 目标策略版本号。
            role: 操作角色，需具备 rollback_policy 权限（仅 planner）。

        Returns:
            切换后成为当前生效版本的策略版本。

        Raises:
            PermissionDenied: 角色无 rollback_policy 权限。
            ValueError: 版本未登记。
        """
        check_permission(role, Permission.ROLLBACK_POLICY)
        return self._policies.rollback(version, role=role)

    def dashboard_overview(self, *, recent_limit: int = 5) -> DashboardOverview:
        """汇总仪表盘指标：草稿/建议数、审批路由分布、待审批数与最近运行。

        Args:
            recent_limit: 返回的最近运行条数上限。

        Returns:
            仪表盘概览数据。
        """
        distribution = {route.value: 0 for route in ApprovalRoute}
        runs = self._runs.list()
        for run in runs:
            if run.approval_route is not None:
                distribution[run.approval_route.value] += 1
        pending = sum(
            1 for item in self._approvals.list() if item.status is ApprovalStatus.PENDING
        )
        ordered = sorted(
            runs,
            key=lambda item: (
                item.created_at or datetime.min.replace(tzinfo=UTC),
                item.run_id,
            ),
            reverse=True,
        )
        return DashboardOverview(
            draft_count=len(self._drafts.list()),
            approval_route_distribution=distribution,
            pending_approval_count=pending,
            recent_runs=ordered[:recent_limit],
        )

    # ------------------------------------------------------------------
    # 补货决策与运行
    # ------------------------------------------------------------------

    def run_replenishment(
        self,
        *,
        sku: str,
        as_of: date,
        idempotency_key: str,
        role: Role,
        autonomy_level: AutonomyLevel | None = None,
    ) -> Run:
        """执行一次供应链补货运行（FR-033/034/036/041）。

        Args:
            sku: 目标 SKU。
            as_of: 观察日。
            idempotency_key: 客户端幂等键。
            role: 操作角色，用于 RBAC 校验。
            autonomy_level: 可选自治档覆盖；缺省使用生效策略的自治档。

        Returns:
            本次或已存在的运行记录。

        Raises:
            PermissionDenied: 当前角色无 run 权限。
            ValueError: SKU 或幂等键为空，或幂等记录指向缺失运行。
        """
        check_permission(role, Permission.RUN)
        if not sku.strip():
            raise ValueError("sku is required")
        if not idempotency_key.strip():
            raise ValueError("idempotency_key is required")

        payload_hash = _request_payload_hash(sku, as_of, autonomy_level)
        with _lock_for("run", idempotency_key):
            existing = self._idempotency_keys.get(idempotency_key)
            if existing is not None:
                if existing.payload_hash != payload_hash:
                    return self._create_conflict_run(
                        sku=sku, as_of=as_of, idempotency_key=idempotency_key, role=role
                    )
                run = self._runs.get(existing.ref_id)
                if run is None:
                    raise ValueError(
                        f"idempotency key points to missing run: {idempotency_key}"
                    )
                return run

            run_id = _new_id("run")
            record = IdempotencyRecord(
                key=idempotency_key,
                payload_hash=payload_hash,
                ref_type="run",
                ref_id=run_id,
                scope="run",
            )
            try:
                registered = self._idempotency_keys.insert(record)
            except IdempotencyConflictError:
                return self._create_conflict_run(
                    sku=sku, as_of=as_of, idempotency_key=idempotency_key, role=role
                )
            except ValueError:
                # 并发竞争落后：重新读取胜者的幂等映射。
                existing = self._idempotency_keys.get(idempotency_key)
                if existing is not None and existing.payload_hash == payload_hash:
                    run = self._runs.get(existing.ref_id)
                    if run is not None:
                        return run
                return self._create_conflict_run(
                    sku=sku, as_of=as_of, idempotency_key=idempotency_key, role=role
                )
            if registered.ref_id != run_id:
                run = self._runs.get(registered.ref_id)
                if run is not None:
                    return run
                raise ValueError(
                    f"idempotency key points to missing run: {idempotency_key}"
                )

            run = Run(
                run_id=run_id,
                sku=sku,
                as_of=as_of,
                idempotency_key=idempotency_key,
                status=RunStatus.RUNNING,
                created_by=role.value,
            )
            self._runs.save(run)
            try:
                return self._execute_run(
                    run, role=role, autonomy_level=autonomy_level
                )
            except StopConditionError as exc:
                return self._stop_run(run, exc.reason)
            except Exception as exc:
                # 失败前可能有中间状态已落库，重读当前 run 以保留决策信息。
                current = self._runs.get(run_id) or run
                return self._fail_run(current, exc)

    def _execute_run(
        self,
        run: Run,
        *,
        role: Role,
        autonomy_level: AutonomyLevel | None,
    ) -> Run:
        """运行前半段：读取主数据、补货决策、供应商推荐、策略判定与草稿落库。"""
        active_policy = self._policies.get_active()
        existing_draft = self._drafts.find_by_idempotency_key(run.idempotency_key)
        daily_avg = self._sales.daily_avg(run.sku, run.as_of)
        if daily_avg is None:
            # 销量缺失优先短路，不再读取可能不存在的库存/规则数据。
            raise StopConditionError(StopReason.MISSING_SALES)
        inventory = self._inventory.get_inventory(run.sku)
        in_transit = self._in_transit.list_transfers(run.sku)
        rule = self._rule.get_rule(run.sku)
        decision = compute_replenishment(
            sku=run.sku,
            as_of=run.as_of,
            daily_avg=daily_avg,
            inventory=inventory,
            in_transit=in_transit,
            rule=rule,
            budget=self._budget,
            existing_draft_quantity=existing_draft.quantity if existing_draft else None,
            policy=active_policy,
        )
        decision_json = _json_dumps(_decision_to_dict(decision))

        if decision.suggested_qty == 0:
            # 无需补货：不选供应商、不建草稿或采购单，直接完成。
            explanation = build_explanation(sku=run.sku, decision=decision)
            completed = replace(
                run,
                status=RunStatus.COMPLETED,
                decision_json=decision_json,
                supplier_json=None,
                approval_route=None,
                explanation=f"{explanation}建议补货量为 0，无需创建草稿或采购单。",
            )
            saved = self._runs.save(completed)
            self._save_checkpoint(
                run.run_id, "completed", {"suggested_qty": 0}
            )
            self._append_ledger(
                action_type=ActionType.READ,
                object_type="run",
                object_id=run.run_id,
                result="success",
                idempotency_key=run.idempotency_key,
                policy_version=active_policy.version,
                risk_level=decision.risk_level,
                detail={"suggested_qty": 0},
            )
            return saved

        quotes = self._supplier.list_suppliers(run.sku)
        recommendation = select_supplier(quotes)
        supplier_json = _json_dumps(_supplier_to_dict(recommendation))
        effective_autonomy = autonomy_level or active_policy.autonomy_level
        evaluation = evaluate_policy(
            ActionType.CREATE_PURCHASE_ORDER,
            decision.risk_level,
            effective_autonomy,
        )
        final_route = (
            None
            if evaluation.decision is PolicyDecision.DENY
            else ApprovalRoute(evaluation.decision.value)
        )
        explanation = build_explanation(
            sku=run.sku,
            decision=decision,
            supplier=recommendation,
            policy_decision=evaluation.decision,
            autonomy_level=effective_autonomy,
        )

        if existing_draft is not None:
            draft = existing_draft
        else:
            draft = Draft(
                draft_id=_new_id("drf"),
                sku=run.sku,
                supplier_id=recommendation.recommended.supplier_id,
                quantity=decision.suggested_qty,
                unit_cost=decision.unit_cost,
                cargo_value=decision.cargo_value,
                currency=decision.currency,
                status=DraftStatus.DRAFT,
                idempotency_key=run.idempotency_key,
                created_by=role.value,
                run_id=run.run_id,
            )
            draft = self._drafts.save(draft)

        self._append_ledger(
            action_type=ActionType.READ,
            object_type="run",
            object_id=run.run_id,
            result="success",
            idempotency_key=run.idempotency_key,
            policy_version=active_policy.version,
            risk_level=decision.risk_level,
            detail={
                "draft_id": draft.draft_id,
                "suggested_qty": decision.suggested_qty,
                "policy_decision": evaluation.decision.value,
            },
        )

        if evaluation.decision is PolicyDecision.DENY:
            stopped = replace(
                run,
                status=RunStatus.STOPPED,
                stop_reason=None,
                decision_json=decision_json,
                supplier_json=supplier_json,
                approval_route=None,
                explanation=explanation,
            )
            saved = self._runs.save(stopped)
            self._save_checkpoint(
                run.run_id,
                "denied",
                {"draft_id": draft.draft_id, "policy_decision": evaluation.decision.value},
            )
            self._append_ledger(
                action_type=ActionType.CREATE_PURCHASE_ORDER,
                object_type="draft",
                object_id=draft.draft_id,
                result="denied",
                idempotency_key=run.idempotency_key,
                policy_version=active_policy.version,
                risk_level=decision.risk_level,
                detail={
                    "run_id": run.run_id,
                    "policy_decision": evaluation.decision.value,
                    "autonomy_level": effective_autonomy.value,
                },
            )
            return saved

        running = replace(
            run,
            status=RunStatus.RUNNING,
            decision_json=decision_json,
            supplier_json=supplier_json,
            approval_route=final_route,
            explanation=explanation,
        )
        saved = self._runs.save(running)
        self._save_checkpoint(
            run.run_id,
            "decision_completed",
            {
                "draft_id": draft.draft_id,
                "risk_level": decision.risk_level.value,
                "approval_route": final_route.value if final_route else None,
                "required_approvers": list(evaluation.required_approvers),
            },
        )

        # 按审批路由生成采购单（需审批路由同步生成待审批审批单）。
        po = self.create_purchase_order_from_draft(
            draft.draft_id, role=role, order_date=run.as_of
        )

        if final_route is ApprovalRoute.AUTO:
            # 9.2.4：低风险 auto 路由无人工审批，直接执行 ERP 采购写入。
            try:
                return self._execute_purchase_order(
                    saved, po, approval=None, as_of=run.as_of, role=role
                )
            except Exception as exc:
                current = self._runs.get(run.run_id) or saved
                return self._fail_run(current, exc)

        approvals = self._approvals.find_by_po(po.po_id)
        approval = approvals[-1] if approvals else None
        required = approval.required_approvers if approval is not None else ()
        pending = replace(
            saved,
            status=RunStatus.PENDING_APPROVAL,
            explanation=(
                f"{explanation}待审批（审批单 {approval.approval_id if approval else ''}，"
                f"所需审批人：{'、'.join(required)}）。"
            ),
        )
        saved_pending = self._runs.save(pending)
        self._save_checkpoint(
            run.run_id,
            "pending_approval",
            {
                "po_id": po.po_id,
                "approval_id": approval.approval_id if approval is not None else None,
                "approval_route": final_route.value if final_route else None,
                "required_approvers": list(required),
            },
        )
        return saved_pending


    # ------------------------------------------------------------------
    # 采购执行与审批
    # ------------------------------------------------------------------

    def _find_po_by_idempotency_key(self, key: str) -> PurchaseOrder | None:
        """按幂等键在本地采购单中查找已有订单。"""
        for order in self._purchase_orders.list():
            if order.idempotency_key == key:
                return order
        return None

    def _find_po_for_draft(self, draft: Draft) -> PurchaseOrder | None:
        """查找草稿关联的采购单：优先按 draft_id，其次按草稿幂等键。"""
        for order in self._purchase_orders.list():
            if order.draft_id == draft.draft_id:
                return order
        return self._find_po_by_idempotency_key(draft.idempotency_key)

    @staticmethod
    def _risk_from_decision_json(decision_json: str | None) -> RiskLevel | None:
        """从运行决策 JSON 中读取风险等级，无法解析时返回 None。"""
        if not decision_json:
            return None
        try:
            data = json.loads(decision_json)
            return RiskLevel(data["risk_level"])
        except (KeyError, TypeError, ValueError):
            return None

    def _risk_for_po(self, po: PurchaseOrder | None) -> RiskLevel | None:
        """解析采购单风险等级：优先取关联运行决策，否则按金额实时分级。"""
        if po is None:
            return None
        if po.draft_id:
            draft = self._drafts.get(po.draft_id)
            if draft is not None and draft.run_id:
                run = self._runs.get(draft.run_id)
                risk = self._risk_from_decision_json(
                    run.decision_json if run is not None else None
                )
                if risk is not None:
                    return risk
        try:
            thresholds = self._policies.get_active().thresholds
        except Exception:
            thresholds = None
        return classify_risk(po.cargo_value, thresholds)

    def _ensure_approval_for_existing_po(self, po: PurchaseOrder) -> Approval | None:
        """为已存在但缺失审批单的待审批采购单补齐审批记录（异常中断恢复）。"""
        if po.approval_route is ApprovalRoute.AUTO:
            return None
        existing = self._approvals.find_by_po(po.po_id)
        if existing:
            return existing[-1]
        approval = Approval(
            approval_id=_new_id("apr"),
            po_id=po.po_id,
            route=po.approval_route,
            policy_version=po.policy_version,
            status=ApprovalStatus.PENDING,
            required_approvers=_REQUIRED_APPROVERS_BY_ROUTE.get(po.approval_route, ()),
        )
        return self._approvals.save(approval)

    def create_purchase_order_from_draft(
        self,
        draft_id: str,
        *,
        role: Role,
        order_date: date | None = None,
    ) -> PurchaseOrder:
        """由补货草稿生成采购订单；需审批路由同步创建待审批审批单（FR-027/029）。

        同一草稿幂等：重复调用返回已存在的采购单，不重复建单、建审批或记账本。

        Args:
            draft_id: 草稿 ID。
            role: 操作角色，需具备 run 权限（planner/buyer）。
            order_date: 下单日；缺省为当天。

        Returns:
            新建或已存在的采购订单。

        Raises:
            PermissionDenied: 角色无 run 权限。
            ValueError: 草稿不存在/已废弃/无可用审批路由，或策略拒绝创建。
        """
        check_permission(role, Permission.RUN)
        draft = self._drafts.get(draft_id)
        if draft is None:
            raise ValueError(f"draft not found: {draft_id}")
        if draft.status is DraftStatus.DISCARDED:
            raise ValueError(f"draft is discarded: {draft_id}")

        with _lock_for("po", draft.idempotency_key):
            existing = self._find_po_for_draft(draft)
            if existing is not None:
                if draft.status is not DraftStatus.PO_CREATED:
                    self._drafts.save(replace(draft, status=DraftStatus.PO_CREATED))
                self._ensure_approval_for_existing_po(existing)
                return existing

            active_policy = self._policies.get_active()
            run = self._runs.get(draft.run_id) if draft.run_id else None
            risk_level = (
                self._risk_from_decision_json(run.decision_json) if run is not None else None
            )
            if risk_level is None:
                cargo = draft.unit_cost * Decimal(draft.quantity)
                risk_level = classify_risk(cargo, active_policy.thresholds)
            policy_version = active_policy.version
            if run is not None and run.decision_json:
                try:
                    decision_data = json.loads(run.decision_json)
                    policy_version = str(
                        decision_data.get("policy_version") or active_policy.version
                    )
                except (TypeError, ValueError):
                    policy_version = active_policy.version

            if run is not None:
                if run.approval_route is None:
                    raise ValueError(
                        "关联运行没有可执行的审批路由（策略拒绝或审批路由缺失），无法生成采购订单"
                    )
                route = run.approval_route
                required_approvers = _REQUIRED_APPROVERS_BY_ROUTE.get(route, ())
            else:
                evaluation = evaluate_policy(
                    ActionType.CREATE_PURCHASE_ORDER,
                    risk_level,
                    active_policy.autonomy_level,
                )
                if evaluation.decision is PolicyDecision.DENY:
                    raise ValueError("policy denied purchase order creation")
                route = ApprovalRoute(evaluation.decision.value)
                required_approvers = evaluation.required_approvers

            order = create_purchase_order(
                po_id=_new_id("po"),
                sku=draft.sku,
                supplier_id=draft.supplier_id,
                quantity=draft.quantity,
                unit_cost=draft.unit_cost,
                approval_route=route,
                policy_version=policy_version,
                idempotency_key=draft.idempotency_key,
                order_date=order_date or date.today(),
                currency=draft.currency,
            )
            saved_po = self._purchase_orders.save(
                replace(order, draft_id=draft.draft_id)
            )

            approval: Approval | None = None
            if route in (ApprovalRoute.APPROVAL, ApprovalRoute.MULTI_APPROVAL):
                approval = self._approvals.save(
                    Approval(
                        approval_id=_new_id("apr"),
                        po_id=saved_po.po_id,
                        route=route,
                        policy_version=policy_version,
                        status=ApprovalStatus.PENDING,
                        required_approvers=required_approvers,
                    )
                )

            self._drafts.save(replace(draft, status=DraftStatus.PO_CREATED))
            self._append_ledger(
                action_type=ActionType.CREATE_PURCHASE_ORDER,
                object_type="purchase_order",
                object_id=saved_po.po_id,
                result="success",
                idempotency_key=draft.idempotency_key,
                policy_version=policy_version,
                risk_level=risk_level,
                approval_id=approval.approval_id if approval is not None else None,
                detail={
                    "draft_id": draft.draft_id,
                    "route": route.value,
                    "status": saved_po.status.value,
                    "approval_status": approval.status.value if approval else None,
                    "required_approvers": list(required_approvers),
                },
            )
            return saved_po

    def approve_approval(self, approval_id: str, *, role: Role) -> Approval:
        """批准待审批审批单并同步更新采购单状态与账本（FR-029/032）。

        Args:
            approval_id: 审批单 ID。
            role: 操作角色，仅 planner 具备 approve 权限。

        Returns:
            流转后的审批单。

        Raises:
            ValueError: 审批单不存在。
            IllegalTransitionError: 当前状态不允许迁移到 APPROVED。
            PermissionDenied: 操作角色无 approve 权限。
        """
        with _lock_for("approval", approval_id):
            approval = self._approvals.get(approval_id)
            if approval is None:
                raise ValueError(f"approval not found: {approval_id}")
            updated = transition_approval(
                approval, ApprovalStatus.APPROVED, actor_role=role
            )
            updated = replace(updated, decided_at=datetime.now(UTC))
            saved = self._approvals.save(updated)

            po = self._purchase_orders.get(saved.po_id) if saved.po_id else None
            if po is not None:
                po = replace(
                    po, status=purchase_order_status_from_approval(saved.status)
                )
                self._purchase_orders.save(po)

            self._append_ledger(
                action_type=ActionType.CREATE_PURCHASE_ORDER,
                object_type="approval",
                object_id=saved.approval_id,
                result="approved",
                idempotency_key=po.idempotency_key if po is not None else None,
                policy_version=saved.policy_version,
                risk_level=self._risk_for_po(po),
                approval_id=saved.approval_id,
                detail={
                    "decision": "approved",
                    "po_id": saved.po_id,
                    "approval_status": saved.status.value,
                    "po_status": po.status.value if po is not None else None,
                    "decided_by": saved.decided_by,
                },
            )
            return saved

    def reject_approval(self, approval_id: str, *, role: Role) -> Approval:
        """驳回待审批审批单，更新采购单状态并将关联运行置为终止（FR-029/032）。

        Args:
            approval_id: 审批单 ID。
            role: 操作角色，仅 planner 具备 reject 权限。

        Returns:
            流转后的审批单。

        Raises:
            ValueError: 审批单不存在。
            IllegalTransitionError: 当前状态不允许迁移到 REJECTED。
            PermissionDenied: 操作角色无 reject 权限。
        """
        with _lock_for("approval", approval_id):
            approval = self._approvals.get(approval_id)
            if approval is None:
                raise ValueError(f"approval not found: {approval_id}")
            updated = transition_approval(
                approval, ApprovalStatus.REJECTED, actor_role=role
            )
            updated = replace(updated, decided_at=datetime.now(UTC))
            saved = self._approvals.save(updated)

            po = self._purchase_orders.get(saved.po_id) if saved.po_id else None
            if po is not None:
                po = replace(
                    po, status=purchase_order_status_from_approval(saved.status)
                )
                self._purchase_orders.save(po)

            run = self._run_for_po(po)
            if run is not None and run.status in (
                RunStatus.PENDING_APPROVAL,
                RunStatus.RUNNING,
            ):
                stopped = replace(
                    run,
                    status=RunStatus.STOPPED,
                    explanation=f"{run.explanation}审批已驳回，运行终止。",
                )
                self._runs.save(stopped)
                self._save_checkpoint(
                    run.run_id,
                    "rejected",
                    {"approval_id": saved.approval_id, "po_id": saved.po_id},
                )

            self._append_ledger(
                action_type=ActionType.CREATE_PURCHASE_ORDER,
                object_type="approval",
                object_id=saved.approval_id,
                result="rejected",
                idempotency_key=po.idempotency_key if po is not None else None,
                policy_version=saved.policy_version,
                risk_level=self._risk_for_po(po),
                approval_id=saved.approval_id,
                detail={
                    "decision": "rejected",
                    "po_id": saved.po_id,
                    "approval_status": saved.status.value,
                    "po_status": po.status.value if po is not None else None,
                    "decided_by": saved.decided_by,
                },
            )
            return saved

    def _run_for_po(self, po: PurchaseOrder | None) -> Run | None:
        """通过采购单的草稿关联定位所属运行记录。"""
        if po is None or not po.draft_id:
            return None
        draft = self._drafts.get(po.draft_id)
        if draft is None or not draft.run_id:
            return None
        return self._runs.get(draft.run_id)

    # ------------------------------------------------------------------
    # 运行续跑与 ERP 执行
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_receipts(po: PurchaseOrder) -> dict[str, Any]:
        """解析采购单上已记录的 ERP 阶段回执字典，异常内容按空字典处理。"""
        if not po.erp_receipt_json:
            return {}
        try:
            data = json.loads(po.erp_receipt_json)
        except (TypeError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _receipt_to_dict(receipt: ERPReceipt) -> dict[str, Any]:
        """把 ERP 回执转为可落库 JSON 字典。"""
        return {
            "po_no": receipt.po_no,
            "status": receipt.status,
            "message": receipt.message,
        }

    def _latest_approval_for_po(self, po_id: str) -> Approval | None:
        """返回采购单最新的审批单，没有则返回 None。"""
        approvals = self._approvals.find_by_po(po_id)
        return approvals[-1] if approvals else None

    def _lead_time_for_po(self, po: PurchaseOrder) -> int:
        """取采购单供应商报价交期；报价缺失或读取失败时回退规则交期。"""
        try:
            for quote in self._supplier.list_suppliers(po.sku):
                if quote.supplier_id == po.supplier_id:
                    return int(quote.lead_time_days)
        except Exception:
            pass
        return int(self._rule.get_rule(po.sku).lead_time_days)

    def _fail_purchase_order(
        self,
        run: Run,
        po: PurchaseOrder,
        approval: Approval | None,
        *,
        stage: str,
        erp_status: str,
        message: str,
        receipt: ERPReceipt | None = None,
    ) -> Run:
        """记录 ERP 写入失败/拒绝：更新采购单、记账本、置 run FAILED 与检查点。"""
        receipts = self._parse_receipts(po)
        if receipt is not None:
            receipts[stage] = self._receipt_to_dict(receipt)
        new_status = purchase_order_status_from_erp(erp_status)
        updated_po = replace(
            po,
            status=new_status,
            erp_receipt_json=_json_dumps(receipts) if receipts else po.erp_receipt_json,
        )
        saved_po = self._purchase_orders.save(updated_po)
        ledger_result = "rejected" if new_status is PurchaseOrderStatus.REJECTED else "failed"
        approval_id = approval.approval_id if approval is not None else None
        self._append_ledger(
            action_type=_STAGE_ACTION_TYPE[stage],
            object_type="purchase_order",
            object_id=saved_po.po_id,
            result=ledger_result,
            idempotency_key=po.idempotency_key,
            policy_version=po.policy_version,
            risk_level=self._risk_for_po(saved_po),
            approval_id=approval_id,
            detail={
                "stage": f"erp_{stage}",
                "erp_status": erp_status,
                "message": message,
            },
        )
        if new_status is PurchaseOrderStatus.REJECTED:
            suffix = f"ERP {stage} 阶段被拒绝（rejected）：{message}"
        else:
            suffix = f"ERP {stage} 阶段失败：{message}"
        failed = replace(
            run,
            status=RunStatus.FAILED,
            explanation=f"{run.explanation}{suffix}",
        )
        saved_run = self._runs.save(failed)
        detail = {
            "stage": f"erp_{stage}",
            "erp_status": erp_status,
            "message": message,
            "po_id": po.po_id,
        }
        self._save_checkpoint(run.run_id, "failed", detail)
        self._append_ledger(
            action_type=ActionType.READ,
            object_type="run",
            object_id=run.run_id,
            result="failed",
            idempotency_key=run.idempotency_key,
            policy_version=po.policy_version,
            risk_level=self._risk_for_po(saved_po),
            approval_id=approval_id,
            detail=detail,
        )
        return saved_run

    def _execute_purchase_order(
        self,
        run: Run,
        po: PurchaseOrder,
        *,
        approval: Approval | None,
        as_of: date,
        role: Role,
        lead_time_days: int | None = None,
    ) -> Run:
        """执行采购单 ERP 创建、提交、下单与到货跟踪，完成后置 run COMPLETED。

        已记录回执的阶段会跳过，重复执行不会重复调用 ERP；每阶段成功/失败均记账本。

        Args:
            run: 待续跑/完成的运行记录。
            po: 本地采购订单。
            approval: 关联审批单；auto 路由为 None。
            as_of: 到货跟踪观察日。
            role: 执行角色（用于审批 EXECUTED 流转权限）。

        Returns:
            更新后的运行记录（COMPLETED 或 FAILED）。
        """
        receipts = self._parse_receipts(po)
        approval_id = approval.approval_id if approval is not None else None
        risk_level = self._risk_for_po(po)
        current = po

        # 阶段 1：在 ERP 创建采购单（同幂等键重试返回同一回执）。
        if not current.po_no or "create" not in receipts:
            request = PurchaseOrderRequest(
                sku=current.sku,
                supplier_id=current.supplier_id,
                quantity=current.quantity,
                unit_cost=current.unit_cost,
                idempotency_key=current.idempotency_key,
                currency=current.currency,
            )
            try:
                receipt = self._erp.create_purchase_order(request)
            except Exception as exc:
                return self._fail_purchase_order(
                    run,
                    current,
                    approval,
                    stage="create",
                    erp_status="failed",
                    message=f"{type(exc).__name__}: {exc}",
                )
            receipts["create"] = self._receipt_to_dict(receipt)
            if receipt.status.strip().lower() != "confirmed" or not receipt.po_no:
                erp_status = (
                    "rejected"
                    if receipt.status.strip().lower() == "rejected"
                    else "failed"
                )
                return self._fail_purchase_order(
                    run,
                    current,
                    approval,
                    stage="create",
                    erp_status=erp_status,
                    message=receipt.message,
                    receipt=receipt,
                )
            current = replace(
                current,
                po_no=receipt.po_no,
                status=PurchaseOrderStatus.CONFIRMED,
                erp_receipt_json=_json_dumps(receipts),
            )
            current = self._purchase_orders.save(current)
            self._append_ledger(
                action_type=ActionType.CREATE_PURCHASE_ORDER,
                object_type="purchase_order",
                object_id=current.po_id,
                result="success",
                idempotency_key=current.idempotency_key,
                policy_version=current.policy_version,
                risk_level=risk_level,
                approval_id=approval_id,
                detail={
                    "stage": "erp_create",
                    "po_no": receipt.po_no,
                    "erp_status": receipt.status,
                    "message": receipt.message,
                },
            )

        if not current.po_no:  # pragma: no cover - 防御：无 PO 号无法继续
            raise ValueError(f"purchase order has no erp po_no: {current.po_id}")

        # 阶段 2：提交采购单（ERP 审批/确认）。
        for stage in ("submit", "place"):
            if stage in receipts:
                continue
            try:
                if stage == "submit":
                    receipt = self._erp.submit_purchase_order(current.po_no)
                else:
                    receipt = self._erp.place_purchase_order(current.po_no)
            except Exception as exc:
                return self._fail_purchase_order(
                    run,
                    current,
                    approval,
                    stage=stage,
                    erp_status="failed",
                    message=f"{type(exc).__name__}: {exc}",
                )
            receipts[stage] = self._receipt_to_dict(receipt)
            if receipt.status.strip().lower() != "confirmed":
                erp_status = (
                    "rejected"
                    if receipt.status.strip().lower() == "rejected"
                    else "failed"
                )
                return self._fail_purchase_order(
                    run,
                    current,
                    approval,
                    stage=stage,
                    erp_status=erp_status,
                    message=receipt.message,
                    receipt=receipt,
                )
            current = replace(
                current,
                status=PurchaseOrderStatus.CONFIRMED,
                erp_receipt_json=_json_dumps(receipts),
            )
            current = self._purchase_orders.save(current)
            self._append_ledger(
                action_type=_STAGE_ACTION_TYPE[stage],
                object_type="purchase_order",
                object_id=current.po_id,
                result="success",
                idempotency_key=current.idempotency_key,
                policy_version=current.policy_version,
                risk_level=risk_level,
                approval_id=approval_id,
                detail={
                    "stage": f"erp_{stage}",
                    "po_no": current.po_no,
                    "erp_status": receipt.status,
                    "message": receipt.message,
                },
            )

        # 阶段 3：到货跟踪（ETA = 下单日 + 供应商交期）。
        lead_time = (
            lead_time_days
            if lead_time_days is not None
            else self._lead_time_for_po(current)
        )
        tracking = compute_arrival_tracking(current.order_date, lead_time, as_of)
        current = replace(
            current,
            status=PurchaseOrderStatus.CONFIRMED,
            eta=tracking.eta,
            arrival_status=tracking.status,
        )
        current = self._purchase_orders.save(current)

        # 阶段 4：审批单流转到 EXECUTED。
        final_approval = approval
        if approval is not None and approval.status is ApprovalStatus.APPROVED:
            final_approval = transition_approval(
                approval, ApprovalStatus.EXECUTED, actor_role=role
            )
            final_approval = self._approvals.save(final_approval)

        completed = replace(
            run,
            status=RunStatus.COMPLETED,
            explanation=(
                f"{run.explanation}采购单 {current.po_no} 已写入 ERP，"
                f"预计到货日 {tracking.eta.isoformat()}，"
                f"到货状态 {tracking.status.value}。"
            ),
        )
        saved_run = self._runs.save(completed)
        self._save_checkpoint(
            run.run_id,
            "completed",
            {
                "po_id": current.po_id,
                "po_no": current.po_no,
                "approval_id": (
                    final_approval.approval_id if final_approval is not None else None
                ),
                "eta": tracking.eta.isoformat(),
                "arrival_status": tracking.status.value,
            },
        )
        return saved_run

    def _stop_run_for_rejection(self, run: Run, approval: Approval) -> Run:
        """审批已驳回但运行仍未终止时，将运行置为 STOPPED 并写检查点。"""
        stopped = replace(
            run,
            status=RunStatus.STOPPED,
            explanation=f"{run.explanation}审批已驳回，运行终止。",
        )
        saved = self._runs.save(stopped)
        self._save_checkpoint(
            run.run_id,
            "rejected",
            {"approval_id": approval.approval_id, "po_id": approval.po_id},
        )
        return saved

    def resume_run(self, run_id: str, as_of: date, *, role: Role) -> Run:
        """审批通过后续跑运行：写 ERP 并生成到货跟踪（FR-035/037）。

        幂等与恢复规则：
        - COMPLETED/STOPPED/FAILED 直接返回原记录，不重试、不新增副作用；
        - 需审批路由在审批单未通过（PENDING/DRAFT）时保持 PENDING_APPROVAL，不写 ERP；
        - 审批驳回时将运行置为 STOPPED；
        - 审批通过后按已记录 ERP 回执阶段跳过已完成步骤，重复 resume 不重复写 ERP。

        Args:
            run_id: 运行记录 ID。
            as_of: 到货跟踪观察日。
            role: 操作角色，仅 planner 具备 resume 权限。

        Returns:
            续跑后的运行记录。

        Raises:
            PermissionDenied: 当前角色无 resume 权限。
            ValueError: 运行记录不存在。
        """
        check_permission(role, Permission.RESUME)
        with _lock_for("run", run_id):
            run = self._runs.get(run_id)
            if run is None:
                raise ValueError(f"run not found: {run_id}")
            if run.status in (
                RunStatus.COMPLETED,
                RunStatus.STOPPED,
                RunStatus.FAILED,
            ):
                return run

            draft = self._drafts.find_by_idempotency_key(run.idempotency_key)
            po = self._find_po_for_draft(draft) if draft is not None else None
            if po is None and draft is not None and run.approval_route is not None:
                # 异常恢复：决策已落库但采购单尚未创建。
                po = self.create_purchase_order_from_draft(
                    draft.draft_id, role=role, order_date=run.as_of
                )
            if po is None:
                return run

            approval: Approval | None = None
            if po.approval_route in (
                ApprovalRoute.APPROVAL,
                ApprovalRoute.MULTI_APPROVAL,
            ):
                approval = self._latest_approval_for_po(po.po_id)
                if approval is None:
                    return run
                if approval.status is ApprovalStatus.REJECTED:
                    return self._stop_run_for_rejection(run, approval)
                if approval.status not in (
                    ApprovalStatus.APPROVED,
                    ApprovalStatus.EXECUTED,
                ):
                    return run

            try:
                return self._execute_purchase_order(
                    run,
                    po,
                    approval=approval,
                    as_of=as_of,
                    role=role,
                    lead_time_days=_lead_time_from_supplier_json(run.supplier_json),
                )
            except Exception as exc:
                current = self._runs.get(run_id) or run
                return self._fail_run(current, exc)


def llm_explanation_payload(explanation: RunLLMExplanation) -> dict[str, Any]:
    """把运行级 LLM 解释转为落库/响应用的 camelCase 字典。"""
    return {
        "runId": explanation.run_id,
        "mode": explanation.mode,
        "text": explanation.text,
        "guarded": explanation.guarded,
        "replacedClaims": list(explanation.replaced_claims),
        "degraded": explanation.degraded,
        "message": explanation.message,
        "model": explanation.model,
        "savedAt": (
            explanation.saved_at.isoformat()
            if explanation.saved_at is not None
            else None
        ),
        "requestedBy": explanation.requested_by,
    }


def _load_saved_llm_explanation(
    run_id: str, raw: str | None
) -> RunLLMExplanation | None:
    """解析已落库的 LLM 解释 JSON；缺失或非法返回 None。"""
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    mode = data.get("mode")
    text = data.get("text")
    if mode not in ("llm", "deterministic") or not isinstance(text, str):
        return None
    saved_at: datetime | None = None
    raw_saved_at = data.get("savedAt")
    if isinstance(raw_saved_at, str) and raw_saved_at.strip():
        try:
            parsed = datetime.fromisoformat(raw_saved_at.strip().replace("Z", "+00:00"))
        except ValueError:
            parsed = None
        if parsed is not None:
            saved_at = parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    raw_replaced = data.get("replacedClaims")
    replaced = (
        tuple(str(item) for item in raw_replaced if isinstance(item, str))
        if isinstance(raw_replaced, list)
        else ()
    )
    raw_message = data.get("message")
    raw_model = data.get("model")
    raw_requested = data.get("requestedBy")
    return RunLLMExplanation(
        run_id=str(data.get("runId") or run_id),
        mode=mode,
        text=text,
        guarded=bool(data.get("guarded")),
        replaced_claims=replaced,
        degraded=bool(data.get("degraded")),
        message=raw_message if isinstance(raw_message, str) else "",
        model=raw_model if isinstance(raw_model, str) else "",
        saved_at=saved_at,
        requested_by=raw_requested if isinstance(raw_requested, str) else "",
    )


def _deterministic_run_explanation(run: Run) -> str:
    """确定性解释：优先复用运行已保存解释，缺失时按既有 build_explanation 兜底。"""
    text = run.explanation.strip() if isinstance(run.explanation, str) else ""
    if text:
        return text
    if run.stop_reason is not None:
        return build_explanation(sku=run.sku, stop_reason=run.stop_reason)
    return f"SKU {run.sku} 暂无补货决策结果，无法生成解释。"


__all__ = [
    "DashboardOverview",
    "DecisionPreview",
    "LedgerQueryResult",
    "PolicyVersionsView",
    "SupplyChainService",
    "build_explanation",
    "llm_explanation_payload",
    "query_ledger",
]


# === 第 205 轮 N3：LLM 解释生成后数字校验（三模块逐字一致代码块）===
_EXPLANATION_DATE_PATTERNS = (
    re.compile(
        r"(?<!\d)\d{4}[-/.](?:0?[1-9]|1[0-2])(?:[-/.](?:0?[1-9]|[12]\d|3[01]))?"
        r"(?:[T ]\d{1,2}:\d{2}(?::\d{2})?)?(?!\d)"
    ),
    re.compile(r"(?<!\d)\d{4}年\d{1,2}月(?:\d{1,2}日)?"),
)
_EXPLANATION_IDENTIFIER_PATTERN = re.compile(r"[A-Za-z0-9_]+(?:[-./][A-Za-z0-9_]+)*")
_EXPLANATION_NUMBER_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:\s*[%％])?"
)


def _explanation_mask_non_numbers(text: str) -> str:
    """屏蔽日期串与含字母标识符（SKU/单号/v2 等），避免其中数字被当作数值校验。"""

    def _mask_identifier(match: re.Match[str]) -> str:
        token = match.group(0)
        return " " if any(ch.isalpha() for ch in token) else token

    masked = text
    for pattern in _EXPLANATION_DATE_PATTERNS:
        masked = pattern.sub(" ", masked)
    return _EXPLANATION_IDENTIFIER_PATTERN.sub(_mask_identifier, masked)


def _explanation_parse_decimal(raw: str) -> Decimal | None:
    """把数值文本解析为有限 Decimal；非法返回 None。"""
    text = raw.strip()
    if not text:
        return None
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    return value if value.is_finite() else None


def _explanation_extract_numbers(text: str) -> list[tuple[str, Decimal, bool]]:
    """提取独立数字 token，返回 (原始 token, Decimal 值, 是否百分数)。"""
    if not isinstance(text, str) or not text:
        return []
    masked = _explanation_mask_non_numbers(text.replace("−", "-"))
    results: list[tuple[str, Decimal, bool]] = []
    for match in _EXPLANATION_NUMBER_PATTERN.finditer(masked):
        raw = match.group(0).strip()
        is_percent = raw.endswith("%") or raw.endswith("％")
        numeric_text = raw.rstrip("%％").strip()
        value = _explanation_parse_decimal(numeric_text.replace(",", ""))
        if value is None:
            continue
        results.append((raw, value, is_percent))
    return results


def _explanation_collect_fact_numbers(facts: Any) -> set[Decimal]:
    """递归收集事实 JSON 中全部数值（含数字字符串），用于溯源校验。"""
    collected: set[Decimal] = set()

    def visit(value: Any) -> None:
        if value is None or isinstance(value, bool):
            return
        if isinstance(value, (int, float, Decimal)):
            numeric = _explanation_parse_decimal(str(value))
            if numeric is not None:
                collected.add(numeric)
            return
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return
            if any(pattern.fullmatch(text) for pattern in _EXPLANATION_DATE_PATTERNS):
                return
            if _EXPLANATION_IDENTIFIER_PATTERN.fullmatch(text) and any(
                ch.isalpha() for ch in text
            ):
                return
            numeric = _explanation_parse_decimal(text.replace(",", ""))
            if numeric is not None:
                collected.add(numeric)
            return
        if isinstance(value, Mapping):
            for item in value.values():
                visit(item)
            return
        if isinstance(value, (list, tuple, set)):
            for item in value:
                visit(item)

    visit(facts)
    return collected


def explanation_number_mismatches(text: str, facts: Any, reference_text: str = "") -> list[str]:
    """校验解释文本中的数字是否全部可溯源至事实 JSON（生成后数字校验）。

    - 独立数字 token（整数/小数/千分位/负号/前导 +/百分号）参与校验；
    - 日期串与含字母标识符（SKU/单号/v2 等）不参与；
    - 允许格式变体：千分位、尾零精度（Decimal 等值）、±号；百分数按 ×100 显示约定
      可溯源（事实 0.38 允许 38%/38.00%，或事实 24 允许 24%）；
    - Decimal 精确等值，不允许四舍五入（事实 4.1667 写成 4.17 即不可溯源）；
    - reference_text（可信确定性解释）中的数字同样视为可溯源。

    Returns:
        不可溯源数字的原始 token 列表（按出现顺序）。
    """
    allowed = _explanation_collect_fact_numbers(facts)
    if reference_text:
        allowed |= {
            value for _raw, value, _percent in _explanation_extract_numbers(reference_text)
        }
    mismatches: list[str] = []
    for raw, value, is_percent in _explanation_extract_numbers(text):
        if value in allowed:
            continue
        if is_percent and (value / Decimal("100")) in allowed:
            continue
        mismatches.append(raw)
    return mismatches


# === 第 205 轮 N3 代码块结束 ===
