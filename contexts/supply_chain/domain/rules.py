"""供应链确定性领域规则：补货公式、在途抵扣、停止条件等（仅依赖标准库）。"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from contexts.supply_chain.domain.models import (
    ActionType,
    Approval,
    ApprovalRoute,
    ApprovalStatus,
    ArrivalStatus,
    ArrivalTracking,
    AutonomyLevel,
    IllegalTransitionError,
    InTransitItem,
    InventorySnapshot,
    Permission,
    PermissionDenied,
    PolicyDecision,
    PolicyEvaluation,
    PolicyThresholds,
    PolicyVersion,
    PurchaseOrder,
    PurchaseOrderStatus,
    ReplenishmentDecision,
    ReplenishmentRule,
    RiskLevel,
    Role,
    StopConditionError,
    StopReason,
    SupplierQuote,
    SupplierRecommendation,
    SupplierScore,
)

DEFAULT_POLICY_VERSION = "v1"
DEFAULT_POLICY = PolicyVersion(DEFAULT_POLICY_VERSION, PolicyThresholds())


def classify_risk(amount: Decimal, thresholds: PolicyThresholds | None = None) -> RiskLevel:
    """按金额档位划分风险等级。

    Args:
        amount: 货值金额（非负）。
        thresholds: 策略阈值；缺省使用默认 v1 阈值。

    Returns:
        风险等级 LOW / MEDIUM / HIGH。

    Raises:
        ValueError: 金额为负。
    """
    if amount < 0:
        raise ValueError("amount must be non-negative")
    active = thresholds or PolicyThresholds()
    if amount < active.auto_limit:
        return RiskLevel.LOW
    if amount <= active.approval_limit:
        return RiskLevel.MEDIUM
    return RiskLevel.HIGH


def approval_route_for_risk(risk_level: RiskLevel) -> ApprovalRoute:
    """风险等级映射审批路由：low→auto、medium→approval、high→multi_approval。"""
    if risk_level == RiskLevel.LOW:
        return ApprovalRoute.AUTO
    if risk_level == RiskLevel.MEDIUM:
        return ApprovalRoute.APPROVAL
    return ApprovalRoute.MULTI_APPROVAL


def effective_in_transit(items: Sequence[InTransitItem], target_arrival_date: date) -> int:
    """计算有效在途：按货件号去重（首次出现为准）、仅 confirmed、ETA ≤ 目标到仓日。

    Args:
        items: 在途货件列表。
        target_arrival_date: 目标到仓日（观察日 + 交期）。

    Returns:
        有效在途数量合计。
    """
    seen: set[str] = set()
    total = 0
    for item in items:
        if item.shipment_no in seen:
            continue
        seen.add(item.shipment_no)
        if item.status != "confirmed":
            continue
        if item.eta > target_arrival_date:
            continue
        total += item.quantity
    return total


def _suggested_quantity(net_gap: Decimal, moq: int, carton_qty: int) -> int:
    """净缺口按 MOQ 下限与箱规步长向上取整；净缺口为 0 时返回 0。"""
    if net_gap <= 0:
        return 0
    base = max(net_gap, Decimal(moq))
    carton = Decimal(carton_qty)
    cartons = (base / carton).to_integral_value(rounding=ROUND_CEILING)
    return int(cartons * carton)


def compute_replenishment(
    *,
    sku: str,
    as_of: date,
    daily_avg: Decimal | None,
    inventory: InventorySnapshot,
    in_transit: Sequence[InTransitItem],
    rule: ReplenishmentRule,
    budget: Decimal,
    existing_draft_quantity: int | None = None,
    policy: PolicyVersion | None = None,
    currency: str = "CNY",
) -> ReplenishmentDecision:
    """按确定性公式计算补货决策，遇到停止条件即抛出 StopConditionError。

    检测顺序：missing_sales → negative_inventory → invalid_carton（计算前）→
    budget_conflict → idempotency_conflict（计算后）。

    Args:
        sku: SKU 标识。
        as_of: 观察日。
        daily_avg: 日均销量；None 表示销量缺失。
        inventory: 库存快照。
        in_transit: 在途货件列表。
        rule: 补货规则参数。
        budget: 预算上限（CNY）。
        existing_draft_quantity: 同一幂等键已存在草稿的数量（无则 None）。
        policy: 生效策略版本；缺省使用默认 v1。
        currency: 币种。

    Returns:
        ReplenishmentDecision 计算通过的决策结果。

    Raises:
        StopConditionError: 命中任一停止条件。
    """
    # 计算前停止条件
    if daily_avg is None:
        raise StopConditionError(StopReason.MISSING_SALES)
    if (
        inventory.on_hand_available < 0
        or inventory.fba_available < 0
        or inventory.reserved < 0
        or inventory.unavailable < 0
    ):
        raise StopConditionError(StopReason.NEGATIVE_INVENTORY)
    if rule.carton_qty <= 0:
        raise StopConditionError(StopReason.INVALID_CARTON)

    active_policy = policy or DEFAULT_POLICY
    target_arrival_date = as_of + timedelta(days=rule.lead_time_days)
    transit_qty = effective_in_transit(in_transit, target_arrival_date)

    # 目标库存与净缺口
    target_qty = daily_avg * Decimal(rule.lead_time_days + rule.safety_days)
    net_gap = max(
        Decimal(0),
        target_qty
        - Decimal(inventory.on_hand_available)
        - Decimal(inventory.fba_available)
        - Decimal(transit_qty),
    )
    suggested_qty = _suggested_quantity(net_gap, rule.moq, rule.carton_qty)
    cargo_value = Decimal(suggested_qty) * rule.unit_cost

    # 计算后停止条件：超预算不擅自减量；同幂等键换数量须停止
    if cargo_value > budget:
        raise StopConditionError(StopReason.BUDGET_CONFLICT)
    if existing_draft_quantity is not None and existing_draft_quantity != suggested_qty:
        raise StopConditionError(StopReason.IDEMPOTENCY_CONFLICT)

    risk_level = classify_risk(cargo_value, active_policy.thresholds)
    return ReplenishmentDecision(
        sku=sku,
        as_of=as_of,
        daily_avg=daily_avg,
        lead_time_days=rule.lead_time_days,
        safety_days=rule.safety_days,
        target_arrival_date=target_arrival_date,
        target_qty=target_qty,
        on_hand=inventory.on_hand_available,
        fba=inventory.fba_available,
        effective_in_transit=transit_qty,
        net_gap=net_gap,
        moq=rule.moq,
        carton_qty=rule.carton_qty,
        suggested_qty=suggested_qty,
        unit_cost=rule.unit_cost,
        cargo_value=cargo_value,
        currency=currency,
        approval_route=approval_route_for_risk(risk_level),
        risk_level=risk_level,
        policy_version=active_policy.version,
    )


def _round2(value: Decimal) -> Decimal:
    """保留两位小数（四舍五入），用于供应商评分展示与比较。"""
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _lower_better_score(value: Decimal, best: Decimal) -> Decimal:
    """越低越优维度的归一化得分：最优者 100，其余 100 × 最优值 ÷ 当前值。"""
    if value <= 0:
        return Decimal("100.00")
    if best <= 0:
        return Decimal("0.00")
    return _round2(Decimal("100") * best / value)


def _quality_score(quote: SupplierQuote) -> Decimal:
    """质量维度：有质量备注（下降）记 60，否则 100。"""
    if quote.quality_note and quote.quality_note.strip():
        return Decimal("60.00")
    return Decimal("100.00")


def filter_compliant_suppliers(quotes: Sequence[SupplierQuote]) -> list[SupplierQuote]:
    """合规硬过滤：仅保留 compliance == "ok" 的供应商（保持输入顺序）。"""
    return [quote for quote in quotes if quote.compliance == "ok"]


def score_suppliers(quotes: Sequence[SupplierQuote]) -> list[SupplierScore]:
    """对合规供应商加权评分并按综合得分降序排序（同分按 supplier_id 升序）。

    权重：价格 40%、交期 30%、质量 20%、MOQ 10%；
    价格/交期/MOQ 越低越好，按 100 × 最优值 ÷ 当前值归一化。

    Args:
        quotes: 候选供应商报价列表。

    Returns:
        排序后的 SupplierScore 列表。

    Raises:
        StopConditionError: 无合规供应商（no_compliant_supplier）。
    """
    compliant = filter_compliant_suppliers(quotes)
    if not compliant:
        raise StopConditionError(StopReason.NO_COMPLIANT_SUPPLIER)

    min_price = min(quote.unit_price for quote in compliant)
    min_lead = min(Decimal(quote.lead_time_days) for quote in compliant)
    min_moq = min(Decimal(quote.moq) for quote in compliant)

    scores: list[SupplierScore] = []
    for quote in compliant:
        price_score = _lower_better_score(quote.unit_price, min_price)
        lead_score = _lower_better_score(Decimal(quote.lead_time_days), min_lead)
        quality_score = _quality_score(quote)
        moq_score = _lower_better_score(Decimal(quote.moq), min_moq)
        total_score = _round2(
            Decimal("0.4") * price_score
            + Decimal("0.3") * lead_score
            + Decimal("0.2") * quality_score
            + Decimal("0.1") * moq_score
        )
        scores.append(
            SupplierScore(
                supplier_id=quote.supplier_id,
                quote=quote,
                price_score=price_score,
                lead_time_score=lead_score,
                quality_score=quality_score,
                moq_score=moq_score,
                total_score=total_score,
            )
        )

    scores.sort(key=lambda score: (-score.total_score, score.supplier_id))
    return scores


def build_recommendation_reason(ranked: Sequence[SupplierScore]) -> str:
    """生成可解释推荐理由；胜者价高但交期有优势时点明「降缺货风险」的取舍。

    交期比较基准取「其他供应商中的最低交期」：胜者交期严格更短时使用「短于」文案；
    与其他供应商并列最短时使用「最短持平」文案，避免出现「N 天短于 N 天」的矛盾表述。

    Args:
        ranked: 已按综合得分降序排序的供应商评分列表（非空）。

    Returns:
        中文推荐理由文本。

    Raises:
        ValueError: 排序列表为空。
    """
    if not ranked:
        raise ValueError("ranked suppliers must not be empty")
    best = ranked[0]
    min_price = min(score.quote.unit_price for score in ranked)
    other_leads = [score.quote.lead_time_days for score in ranked[1:]]
    other_min_lead = (
        min(other_leads) if other_leads else best.quote.lead_time_days
    )
    if best.quote.unit_price > min_price:
        if best.quote.lead_time_days < other_min_lead:
            return (
                f"推荐 {best.supplier_id}：综合得分 {best.total_score} 最高；"
                f"报价 {best.quote.unit_price} 高于最低价 {min_price}，"
                f"但交期 {best.quote.lead_time_days} 天短于 {other_min_lead} 天，"
                "价高但交期短，以降缺货风险。"
            )
        if best.quote.lead_time_days == other_min_lead:
            return (
                f"推荐 {best.supplier_id}：综合得分 {best.total_score} 最高；"
                f"报价 {best.quote.unit_price} 高于最低价 {min_price}，"
                f"但交期 {best.quote.lead_time_days} 天为最短持平，"
                "价高但交期不拖后腿，以降缺货风险。"
            )
    return f"推荐 {best.supplier_id}：综合得分 {best.total_score} 最高。"


def select_supplier(quotes: Sequence[SupplierQuote]) -> SupplierRecommendation:
    """合规过滤 → 加权评分排序 → 生成推荐理由。

    Args:
        quotes: 候选供应商报价列表。

    Returns:
        SupplierRecommendation 推荐结果。

    Raises:
        StopConditionError: 无合规供应商（no_compliant_supplier）。
    """
    ranked = score_suppliers(quotes)
    return SupplierRecommendation(
        recommended=ranked[0],
        ranked=tuple(ranked),
        reason=build_recommendation_reason(ranked),
    )


# 各策略判定结果对应的审批人（规格 9.2.4）。
_REQUIRED_APPROVERS: dict[PolicyDecision, tuple[str, ...]] = {
    PolicyDecision.AUTO: (),
    PolicyDecision.APPROVAL: ("采购经理",),
    PolicyDecision.MULTI_APPROVAL: ("采购经理", "财务", "负责人"),
    PolicyDecision.DENY: (),
}

# 自治档 × 风险等级 → 写操作判定结果（规格 9.2.6）。
_WRITE_AUTONOMY_MATRIX: dict[AutonomyLevel, dict[RiskLevel, PolicyDecision]] = {
    AutonomyLevel.ASSISTED: {
        RiskLevel.LOW: PolicyDecision.DENY,
        RiskLevel.MEDIUM: PolicyDecision.DENY,
        RiskLevel.HIGH: PolicyDecision.DENY,
    },
    AutonomyLevel.SEMI_AUTO: {
        RiskLevel.LOW: PolicyDecision.APPROVAL,
        RiskLevel.MEDIUM: PolicyDecision.APPROVAL,
        RiskLevel.HIGH: PolicyDecision.MULTI_APPROVAL,
    },
    AutonomyLevel.AUTO: {
        RiskLevel.LOW: PolicyDecision.AUTO,
        RiskLevel.MEDIUM: PolicyDecision.APPROVAL,
        RiskLevel.HIGH: PolicyDecision.MULTI_APPROVAL,
    },
}

# 角色 → 允许的操作集合（FR-036）；finance 为利润与对账专属角色，供应链模块无权限。
_ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.PLANNER: frozenset(Permission),
    Role.BUYER: frozenset({Permission.READ, Permission.RUN}),
    Role.VIEWER: frozenset({Permission.READ}),
    Role.FINANCE: frozenset(),
}


def evaluate_policy(
    action: ActionType, risk_level: RiskLevel, autonomy: AutonomyLevel
) -> PolicyEvaluation:
    """按动作类型 + 风险等级 + 自治开关做策略判定（FR-031 / FR-038）。

    只读动作始终 auto；付款动作始终 deny；其余写操作按自治矩阵判定。

    Args:
        action: 动作类型。
        risk_level: 动作风险等级。
        autonomy: 当前自治档。

    Returns:
        PolicyEvaluation（判定结果与所需审批人）。
    """
    if action is ActionType.READ:
        decision = PolicyDecision.AUTO
    elif action is ActionType.PAYMENT:
        decision = PolicyDecision.DENY
    else:
        decision = _WRITE_AUTONOMY_MATRIX[autonomy][risk_level]
    return PolicyEvaluation(decision=decision, required_approvers=_REQUIRED_APPROVERS[decision])


def has_permission(role: Role, permission: Permission) -> bool:
    """判断角色是否拥有指定操作权限。"""
    return permission in _ROLE_PERMISSIONS[role]


def check_permission(role: Role, permission: Permission) -> None:
    """校验角色权限，越权时抛出 PermissionDenied。

    Args:
        role: 当前用户角色。
        permission: 所需操作权限。

    Raises:
        PermissionDenied: 角色不具备该权限（ACC-017）。
    """
    if not has_permission(role, permission):
        raise PermissionDenied(role, permission)


# 审批状态机允许的迁移（规格 9.2.5）：DRAFT→PENDING→APPROVED→EXECUTED，任一环节可 REJECTED。
_ALLOWED_APPROVAL_TRANSITIONS: dict[ApprovalStatus, frozenset[ApprovalStatus]] = {
    ApprovalStatus.DRAFT: frozenset({ApprovalStatus.PENDING, ApprovalStatus.REJECTED}),
    ApprovalStatus.PENDING: frozenset({ApprovalStatus.APPROVED, ApprovalStatus.REJECTED}),
    ApprovalStatus.APPROVED: frozenset({ApprovalStatus.EXECUTED, ApprovalStatus.REJECTED}),
    ApprovalStatus.REJECTED: frozenset(),
    ApprovalStatus.EXECUTED: frozenset(),
}

# 各目标状态对应的操作权限：提交=run，批准=approve，驳回=reject，执行=resume。
_TRANSITION_PERMISSIONS: dict[ApprovalStatus, Permission] = {
    ApprovalStatus.PENDING: Permission.RUN,
    ApprovalStatus.APPROVED: Permission.APPROVE,
    ApprovalStatus.REJECTED: Permission.REJECT,
    ApprovalStatus.EXECUTED: Permission.RESUME,
}


def create_purchase_order(
    *,
    po_id: str,
    sku: str,
    supplier_id: str,
    quantity: int,
    unit_cost: Decimal,
    approval_route: ApprovalRoute,
    policy_version: str,
    idempotency_key: str,
    order_date: date,
    currency: str = "CNY",
) -> PurchaseOrder:
    """创建采购订单：校验数量/单价/控制面字段，初始 pending_approval 且不可撤销。

    Args:
        po_id: 本地采购订单 ID。
        sku: 商品 SKU。
        supplier_id: 供应商 ID。
        quantity: 采购数量（必须 > 0）。
        unit_cost: 采购单价（不得为负）。
        approval_route: 控制面审批路由。
        policy_version: 策略版本。
        idempotency_key: 幂等键。
        order_date: 下单日。
        currency: 币种，默认 CNY。

    Returns:
        PurchaseOrder 实例。

    Raises:
        ValueError: 数量 ≤ 0、单价为负或必填字段为空。
    """
    return PurchaseOrder(
        po_id=po_id,
        sku=sku,
        supplier_id=supplier_id,
        quantity=quantity,
        unit_cost=unit_cost,
        cargo_value=unit_cost * quantity,
        currency=currency,
        approval_route=approval_route,
        policy_version=policy_version,
        idempotency_key=idempotency_key,
        order_date=order_date,
        status=PurchaseOrderStatus.PENDING_APPROVAL,
        po_no=None,
        reversible=False,
    )


def transition_approval(
    approval: Approval, target: ApprovalStatus, *, actor_role: Role
) -> Approval:
    """按审批状态机流转审批单，并校验操作角色权限。

    Args:
        approval: 当前审批单。
        target: 目标状态。
        actor_role: 操作人角色。

    Returns:
        流转后的新 Approval（不修改原对象）。

    Raises:
        IllegalTransitionError: 目标状态不在当前状态的合法迁移集合内。
        PermissionDenied: 操作角色不具备该迁移所需权限。
    """
    if target not in _ALLOWED_APPROVAL_TRANSITIONS[approval.status]:
        raise IllegalTransitionError(approval.status, target)
    check_permission(actor_role, _TRANSITION_PERMISSIONS[target])
    decided_by = approval.decided_by
    if target in (ApprovalStatus.APPROVED, ApprovalStatus.REJECTED):
        decided_by = actor_role.value
    return replace(approval, status=target, decided_by=decided_by)


def purchase_order_status_from_approval(status: ApprovalStatus) -> PurchaseOrderStatus:
    """审批状态 → 采购订单状态映射（FR-029）。

    DRAFT/PENDING → pending_approval；APPROVED/EXECUTED → confirmed；REJECTED → rejected。
    """
    if status in (ApprovalStatus.DRAFT, ApprovalStatus.PENDING):
        return PurchaseOrderStatus.PENDING_APPROVAL
    if status in (ApprovalStatus.APPROVED, ApprovalStatus.EXECUTED):
        return PurchaseOrderStatus.CONFIRMED
    if status is ApprovalStatus.REJECTED:
        return PurchaseOrderStatus.REJECTED
    raise ValueError(f"unknown approval status: {status}")


def purchase_order_status_from_erp(erp_status: str) -> PurchaseOrderStatus:
    """ERP 回执状态 → 采购订单状态：confirmed / rejected / 其余 failed。"""
    normalized = erp_status.strip().lower()
    if normalized == "confirmed":
        return PurchaseOrderStatus.CONFIRMED
    if normalized == "rejected":
        return PurchaseOrderStatus.REJECTED
    return PurchaseOrderStatus.FAILED


def compute_arrival_tracking(
    order_date: date, supplier_lead_time_days: int, as_of: date
) -> ArrivalTracking:
    """计算到货跟踪：ETA = 下单日 + 供应商交期；as_of ≥ ETA 视为已到货。

    Args:
        order_date: 采购下单日。
        supplier_lead_time_days: 供应商交期天数（不得为负）。
        as_of: 观察日。

    Returns:
        ArrivalTracking(eta, status)。

    Raises:
        ValueError: 供应商交期为负。
    """
    if supplier_lead_time_days < 0:
        raise ValueError("supplier_lead_time_days must not be negative")
    eta = order_date + timedelta(days=supplier_lead_time_days)
    status = ArrivalStatus.ARRIVED if as_of >= eta else ArrivalStatus.SCHEDULED
    return ArrivalTracking(eta=eta, status=status)


class PolicyVersionRegistry:
    """策略版本注册表（纯内存，不落库）：登记、激活、回滚与跨版本金额分级。

    默认登记 v1（默认阈值）并设为当前版本；回滚仅 planner 可操作。
    """

    def __init__(self) -> None:
        self._versions: dict[str, PolicyVersion] = {DEFAULT_POLICY_VERSION: DEFAULT_POLICY}
        self._active_version: str = DEFAULT_POLICY_VERSION

    @property
    def active(self) -> PolicyVersion:
        """当前生效的策略版本。"""
        return self._versions[self._active_version]

    def list(self) -> list[PolicyVersion]:
        """按登记顺序返回全部策略版本。"""
        return list(self._versions.values())

    def get(self, version: str) -> PolicyVersion:
        """按版本号取策略版本。

        Raises:
            ValueError: 版本未登记。
        """
        if version not in self._versions:
            raise ValueError(f"unknown policy version: {version}")
        return self._versions[version]

    def register(self, version: PolicyVersion) -> None:
        """登记新策略版本（不自动激活）。

        Raises:
            ValueError: 版本号已存在。
        """
        if version.version in self._versions:
            raise ValueError(f"duplicate policy version: {version.version}")
        self._versions[version.version] = version

    def activate(self, version: str) -> None:
        """将已登记版本设为当前生效版本。

        Raises:
            ValueError: 版本未登记。
        """
        self.get(version)
        self._active_version = version

    def rollback(self, version: str, *, role: Role) -> None:
        """回滚到指定已登记版本（要求 planner 权限）。

        Raises:
            PermissionDenied: 角色无 rollback_policy 权限。
            ValueError: 版本未登记。
        """
        check_permission(role, Permission.ROLLBACK_POLICY)
        self.activate(version)

    def set_autonomy(self, level: AutonomyLevel, *, role: Role) -> PolicyVersion:
        """实时切换当前生效版本的全局默认自治档（要求 configure_autonomy 权限）。

        Args:
            level: 目标自治档（assisted / semi_auto / auto）。
            role: 操作者角色。

        Returns:
            更新后的当前策略版本。

        Raises:
            PermissionDenied: 角色无 configure_autonomy 权限。
            ValueError: level 不是合法的 AutonomyLevel。
        """
        check_permission(role, Permission.CONFIGURE_AUTONOMY)
        if not isinstance(level, AutonomyLevel):
            raise ValueError("level must be an AutonomyLevel")
        current = self.active
        updated = replace(current, autonomy_level=level)
        self._versions[current.version] = updated
        return updated

    def classify_amount(self, amount: Decimal, version: str | None = None) -> RiskLevel:
        """按指定版本（缺省为当前版本）阈值对金额分级，用于跨版本复算。"""
        policy = self.active if version is None else self.get(version)
        return classify_risk(amount, policy.thresholds)


def parse_daily_time(value: str) -> tuple[int, int]:
    """解析每日执行时间 HH:MM（00:00~23:59）。

    Args:
        value: 时间字符串（严格两位时与分）。

    Returns:
        (hour, minute) 元组。

    Raises:
        ValueError: 非 HH:MM 格式或超出时间范围。
    """
    text = str(value or "").strip()
    parts = text.split(":")
    if (
        len(parts) != 2
        or len(parts[0]) != 2
        or len(parts[1]) != 2
        or not parts[0].isdigit()
        or not parts[1].isdigit()
    ):
        raise ValueError("dailyTime must be HH:MM")
    hour, minute = int(parts[0]), int(parts[1])
    if hour > 23 or minute > 59:
        raise ValueError("dailyTime must be HH:MM")
    return hour, minute


def compute_next_scan_run(
    daily_time: str, *, now: datetime, timezone: str = "Asia/Shanghai"
) -> datetime:
    """计算下一次定时扫描执行时间（UTC aware）。

    Args:
        daily_time: 每日执行时间 HH:MM（在 timezone 时区解释）。
        now: 当前时间（UTC 或任意带时区时间）。
        timezone: IANA 时区名，默认 Asia/Shanghai。

    Returns:
        下次执行时间（UTC aware）；今天该时刻未到取今天，否则取次日。

    Raises:
        ValueError: 时间格式非法或时区不存在。
    """
    hour, minute = parse_daily_time(daily_time)
    try:
        tz = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError, TypeError) as exc:
        raise ValueError(f"unknown timezone: {timezone}") from exc
    aware_now = now.astimezone(UTC) if now.tzinfo else now.replace(tzinfo=UTC)
    local_now = aware_now.astimezone(tz)
    candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= local_now:
        candidate = candidate + timedelta(days=1)
    return candidate.astimezone(UTC)


_EXPLANATION_GUARDS: tuple[tuple[str, str], ...] = (
    ("平台错误", "platform_error"),
    ("平台多收费", "platform_overcharge"),
    ("平台原因导致", "causal_claim"),
    ("由于平台", "causal_claim"),
    ("已收款", "payment_received"),
    ("已到账", "payment_arrived"),
    ("已冲回成本", "cost_reversed"),
    ("已证实", "confirmed_claim"),
    ("一定无效", "certain_ineffective"),
    ("完全无效", "certain_ineffective"),
    ("platform error", "platform_error"),
    ("platform fault", "platform_error"),
    ("platform overcharge", "platform_overcharge"),
    ("platform overcharged", "platform_overcharge"),
    ("overcharge", "platform_overcharge"),
    ("overcharged", "platform_overcharge"),
    ("caused by the platform", "causal_claim"),
    ("due to the platform", "causal_claim"),
    ("because of the platform", "causal_claim"),
    ("payment has been received", "payment_received"),
    ("payment received", "payment_received"),
    ("funds received", "payment_received"),
    ("cost has been reversed", "cost_reversed"),
    ("cost reversed", "cost_reversed"),
    ("confirmed ineffective", "certain_ineffective"),
)
_NEGATION_MARKERS: tuple[str, ...] = (
    "不",
    "未",
    "非",
    "无",
    "没有",
    "不能",
    "不得",
    "无法",
    "并非",
    "不代表",
    "不要",
    "禁止",
    "切勿",
)
_EN_NEGATION_RE = re.compile(
    r"\b(?:not|no|never|without|cannot|can't|isn't|aren't|doesn't|don't|didn't|"
    r"won't|shouldn't|mustn't|nor|neither|unable)\b|\bfail(?:s|ed)?\s+to\b",
    re.IGNORECASE,
)


def _is_negated(text: str, start: int, term: str) -> bool:
    """判断命中词前文是否存在否定语境，避免误伤「不认定平台多收费」等合规表述。"""
    if term.isascii():
        prefix = text[max(0, start - 36) : start]
        return bool(_EN_NEGATION_RE.search(prefix))
    prefix = text[max(0, start - 10) : start]
    return any(marker in prefix for marker in _NEGATION_MARKERS)


def guard_explanation(text: str) -> tuple[str, tuple[str, ...]]:
    """解释守卫：把无证据因果/确定结论替换为待验证提示，并返回命中词。

    第 203 轮用户批准语义变更（对齐利润纪律）：
    - 词表仅保留具体断言/领域短语，移除裸常用词（导致/证明/浪费/必然/caused/proves）；
    - 命中位置前文为否定语境时不替换；hits 仅记录至少有一次非否定命中的词表原词；
    - 按词长降序应用（最长优先），避免 "platform overcharged" 被 "overcharged" 先撕碎；
    - 检测与替换大小写不敏感；替换文案固定为「【待验证假设】」。

    Args:
        text: 模型生成的解释文本。

    Returns:
        (守卫后的文本, 命中的替换词元组)。
    """
    cleaned = str(text or "")
    hit_phrases: set[str] = set()
    for phrase, _code in sorted(
        _EXPLANATION_GUARDS, key=lambda item: len(item[0]), reverse=True
    ):
        pattern = re.compile(re.escape(phrase), re.IGNORECASE)
        pieces: list[str] = []
        last = 0
        replaced_any = False
        for match in pattern.finditer(cleaned):
            if _is_negated(cleaned, match.start(), phrase):
                continue
            pieces.append(cleaned[last : match.start()])
            pieces.append("【待验证假设】")
            last = match.end()
            replaced_any = True
        if not replaced_any:
            continue
        pieces.append(cleaned[last:])
        cleaned = "".join(pieces)
        hit_phrases.add(phrase)
    hits = tuple(phrase for phrase, _ in _EXPLANATION_GUARDS if phrase in hit_phrases)
    return cleaned, hits
