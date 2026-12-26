"""供应链应用编排服务：补货决策、采购执行、运行续跑、解释与审计查询。

本模块位于应用层，只依赖领域模型、领域规则与领域端口（Protocol），
具体仓储、ERP 适配器由接口层注入。所有写操作都遵守幂等、审批与账本约束。
"""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from contexts.supply_chain.domain.models import (
    ActionLedgerEntry,
    ActionType,
    Approval,
    ApprovalRoute,
    ApprovalStatus,
    AutonomyLevel,
    DataSourceError,
    Draft,
    DraftStatus,
    ERPReceipt,
    IdempotencyConflictError,
    IdempotencyRecord,
    LedgerAggregate,
    LedgerFilter,
    Permission,
    PolicyDecision,
    PolicyThresholds,
    PolicyVersion,
    PurchaseOrder,
    PurchaseOrderRequest,
    PurchaseOrderStatus,
    ReplenishmentDecision,
    ReplenishmentReferenceItem,
    RiskLevel,
    Role,
    Run,
    RunCheckpoint,
    RunStatus,
    StopConditionError,
    StopReason,
    SupplierRecommendation,
)
from contexts.supply_chain.domain.ports import (
    ActionLedgerRepository,
    ApprovalRepository,
    DraftRepository,
    ERPPort,
    IdempotencyKeyRepository,
    InTransitRepository,
    InventoryRepository,
    PolicyVersionRepository,
    PurchaseOrderRepository,
    ReplenishmentRecommendationRepository,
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
    compute_replenishment,
    create_purchase_order,
    evaluate_policy,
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
    """待补货 SKU 扫描结果：返回上限与命中的 ERP 补货参考条目。"""

    limit: int
    items: list[ReplenishmentReferenceItem]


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

    parts = [
        f"SKU {sku}（观察日 {decision.as_of.isoformat()}，策略版本 {decision.policy_version}）：",
        f"目标库存 {_fmt_decimal(decision.target_qty)} 件，"
        f"现存 {decision.on_hand} 件、FBA 可售 {decision.fba} 件、"
        f"有效在途 {_fmt_decimal(decision.effective_in_transit)} 件，"
        f"净缺口 {_fmt_decimal(decision.net_gap)} 件；",
        f"按 MOQ {decision.moq}、箱规 {decision.carton_qty} 取整后，"
        f"建议补货 {decision.suggested_qty} 件，"
        f"货值 {_fmt_decimal(decision.cargo_value)} {decision.currency}；",
        f"风险等级 {decision.risk_level.value}，"
        f"审批路由 {decision.approval_route.value}。",
    ]
    if supplier is not None:
        parts.append(f"供应商推荐：{supplier.reason}")
    if policy_decision is not None:
        policy_text = _POLICY_DECISION_TEXT.get(
            policy_decision, f"策略判定：{policy_decision.value}"
        )
        parts.append(policy_text)
    if autonomy_level is not None:
        parts.append(f"当前自治档：{autonomy_level.value}。")
    return "".join(parts)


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
        drafts: DraftRepository,
        purchase_orders: PurchaseOrderRepository,
        approvals: ApprovalRepository,
        ledger: ActionLedgerRepository,
        runs: RunRepository,
        idempotency_keys: IdempotencyKeyRepository,
        policies: PolicyVersionRepository,
        budget: Decimal = Decimal("10000"),
    ) -> None:
        """注入读写端口与预算配置。"""
        self._sales = sales
        self._inventory = inventory
        self._in_transit = in_transit
        self._rule = rule
        self._supplier = supplier
        self._erp = erp
        self._replenishment_source = replenishment_source
        self._drafts = drafts
        self._purchase_orders = purchase_orders
        self._approvals = approvals
        self._ledger = ledger
        self._runs = runs
        self._idempotency_keys = idempotency_keys
        self._policies = policies
        self._budget = budget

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

    def list_replenishment_candidates(
        self, *, limit: int = 10
    ) -> ReplenishmentCandidateScan:
        """读取 ERP 补货参考清单并提前校验销量可查性（只读，不落库）。

        从补货参考清单取建议补货 SKU 后，按每条的建议补货日期调用销量端口
        ``daily_avg`` 预校验：无建议补货日期或查不到销量的 SKU 不返回；最多检查
        前 50 个清单条目直到凑满 ``limit`` 个可试算 SKU。

        Args:
            limit: 最多返回的待补货 SKU 数量，必须为正整数。

        Returns:
            返回上限与通过销量预校验的 ERP 补货参考条目。

        Raises:
            ValueError: limit 非正或未配置补货参考清单端口。
            DataSourceError: ERP 补货清单读取失败，或所有已校验 SKU 的销量查询均失败。
        """
        if limit < 1:
            raise ValueError("limit must be positive")
        if self._replenishment_source is None:
            raise ValueError("replenishment source is not configured")
        raw_items = self._replenishment_source.list_replenishment_items(
            limit=min(50, max(limit * 5, 20))
        )
        items: list[ReplenishmentReferenceItem] = []
        seen: set[str] = set()
        checked = 0
        failed = 0
        last_error: DataSourceError | None = None
        for item in raw_items:
            if len(items) >= limit:
                break
            sku = str(item.sku or "").strip()
            if not sku or sku in seen or item.suggested_qty <= 0:
                continue
            seen.add(sku)
            if item.suggested_purchase_date is None:
                continue
            checked += 1
            try:
                daily_avg = self._sales.daily_avg(sku, item.suggested_purchase_date)
            except DataSourceError as exc:
                failed += 1
                last_error = exc
                continue
            if daily_avg is None:
                continue
            items.append(item)
        if checked > 0 and failed == checked and last_error is not None:
            raise last_error
        return ReplenishmentCandidateScan(limit=limit, items=items)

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
                        f"linked run has no executable approval route: {run.run_id}"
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
        lead_time_days = self._lead_time_for_po(current)
        tracking = compute_arrival_tracking(current.order_date, lead_time_days, as_of)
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
                    run, po, approval=approval, as_of=as_of, role=role
                )
            except Exception as exc:
                current = self._runs.get(run_id) or run
                return self._fail_run(current, exc)


__all__ = [
    "DashboardOverview",
    "DecisionPreview",
    "LedgerQueryResult",
    "PolicyVersionsView",
    "SupplyChainService",
    "build_explanation",
    "query_ledger",
]
