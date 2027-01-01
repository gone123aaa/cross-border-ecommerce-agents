"""广告与经营领域规则（纯函数、可复算）：

- 漏斗指标（零分母返回 None）；
- 按归因窗口与币种分组，缺失即阻断；
- 同一币种+归因窗口内加权合计（先加金额再相除）与错误行均值对比；
- 数据质量反例检查；
- 拒绝未审批/平台不执行的广告修改。
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from contexts.ads_operations.domain.models import (
    AdDimension,
    AdsPermission,
    AdsPermissionDenied,
    AdsRole,
    AdTrafficQuery,
    AdTrafficRow,
    BlockedRecord,
    BrandKeywordSeparation,
    BrandScopeMetrics,
    BudgetCapResult,
    DataQualityIssue,
    DecisionOption,
    DiagnosisDirection,
    FunnelMetrics,
    IncomparableAggregationError,
    InventoryAdDecisionCard,
    MetricGroup,
    ObservationCutoff,
    OperatingMode,
    OperatingModeDecision,
    RefusalRecord,
    SearchTermReviewItem,
    SearchTermReviewResult,
    StockoutRisk,
    WeightedAggregate,
)

_SIX_PLACES = Decimal("0.000001")


def build_observation_cutoff(query: AdTrafficQuery) -> ObservationCutoff:
    """构造观察截点（G2）：dateTo 取查询截止日，附归因成熟度提示。

    ERP 广告行不返回 business_date，不能伪造行级日期；以请求的查询窗口边界
    （date_to）与请求的归因窗口（attribution_window_days）为观察截点。

    Args:
        query: 广告查询条件。

    Returns:
        观察截点：查询截止日、归因窗口天数与成熟度提示文案。
    """
    window = query.attribution_window_days
    if window is not None:
        note = (
            f"最近 {window} 天订单归因可能未成熟，勿对未成熟区间下确定性结论"
        )
    else:
        note = "归因窗口未指定，最近订单归因可能未成熟，勿对未成熟区间下确定性结论"
    return ObservationCutoff(
        date_to=query.date_to,
        attribution_window_days=window,
        maturity_note=note,
    )


def _ratio(numerator: int | Decimal, denominator: int | Decimal) -> Decimal | None:
    """安全比率：分母 <= 0 返回 None；结果保留 6 位小数。"""
    if denominator <= 0:
        return None
    return (Decimal(numerator) / Decimal(denominator)).quantize(
        _SIX_PLACES, rounding=ROUND_HALF_UP
    )


def compute_funnel_metrics(
    impressions: int,
    clicks: int,
    attributed_orders: int,
    spend_cents: int,
    attributed_sales_cents: int,
) -> FunnelMetrics:
    """计算 CTR / CPC / CVR / ACOS / ROAS（FR-057）。

    Args:
        impressions: 曝光数。
        clicks: 点击数。
        attributed_orders: 归因订单数。
        spend_cents: 花费（分）。
        attributed_sales_cents: 归因销售（分）。

    Returns:
        漏斗指标；分母为 0 的指标返回 None，并写入 null_flags。
    """
    ctr = _ratio(clicks, impressions)
    cvr = _ratio(attributed_orders, clicks)
    cpc = _ratio(Decimal(spend_cents) / Decimal(100), clicks)
    acos = _ratio(spend_cents, attributed_sales_cents)
    roas = _ratio(attributed_sales_cents, spend_cents)
    flags: list[str] = []
    if ctr is None:
        flags.append("ctr")
    if cvr is None:
        flags.append("cvr")
    if cpc is None:
        flags.append("cpc")
    if acos is None:
        flags.append("acos")
    if roas is None:
        flags.append("roas")
    return FunnelMetrics(
        impressions=impressions,
        clicks=clicks,
        attributed_orders=attributed_orders,
        spend_cents=spend_cents,
        attributed_sales_cents=attributed_sales_cents,
        ctr=ctr,
        cpc=cpc,
        cvr=cvr,
        acos=acos,
        roas=roas,
        null_flags=tuple(flags),
    )


def _dimension_parts(row: AdTrafficRow) -> tuple[str, dict[str, object]]:
    """返回 (group_key 片段, 分组字段字典)；自动投放关键词为空时保持 null。"""
    dimension = row.dimension or AdDimension.KEYWORDS.value
    if dimension == AdDimension.SEARCH_TERMS.value:
        value = row.search_term
        return f"search_term:{value or ''}", {"search_term": value}
    if dimension == AdDimension.PLACEMENT.value:
        value = row.placement
        return f"placement:{value or ''}", {"placement": value}
    keyword = row.keyword_text
    match_type = row.match_type
    return (
        f"keyword:{keyword or ''}|match:{match_type or ''}",
        {"keyword_text": keyword, "match_type": match_type},
    )


def group_rows_by_window_currency(
    rows: Sequence[AdTrafficRow],
) -> tuple[list[MetricGroup], list[BlockedRecord]]:
    """按归因窗口与币种分组汇总，并阻断缺失窗口或币种的行（FR-058/059）。

    Args:
        rows: ERP 广告事实聚合行。

    Returns:
        (指标分组列表, 阻断记录列表)。同一分组内先累加原始金额/数量再计算指标。
    """
    buckets: dict[tuple[str, int, str], dict[str, object]] = {}
    blocked: list[BlockedRecord] = []
    for row in rows:
        currency = (row.currency or "").strip().upper()
        window = row.attribution_window_days
        detail = {
            "campaign_id": row.campaign_id,
            "campaign_name": row.campaign_name,
            "dimension": row.dimension,
            "keyword_text": row.keyword_text,
            "match_type": row.match_type,
            "search_term": row.search_term,
            "placement": row.placement,
            "currency": row.currency,
            "attribution_window_days": window,
        }
        if not currency:
            blocked.append(
                BlockedRecord(
                    reason_code="missing_currency",
                    message="币种缺失，已阻断该记录的金额分析",
                    detail=detail,
                )
            )
            continue
        if window is None or window <= 0:
            blocked.append(
                BlockedRecord(
                    reason_code="missing_attribution_window",
                    message="归因窗口缺失或非法，已阻断该记录的金额分析",
                    detail=detail,
                )
            )
            continue
        part_key, part_fields = _dimension_parts(row)
        group_key = f"campaign:{row.campaign_id}|{part_key}"
        bucket_key = (currency, int(window), group_key)
        bucket = buckets.get(bucket_key)
        if bucket is None:
            group: dict[str, object] = {
                "campaign_id": row.campaign_id,
                "campaign_name": row.campaign_name,
            }
            group.update(part_fields)
            bucket = {
                "dimension": row.dimension or AdDimension.KEYWORDS.value,
                "group": group,
                "impressions": 0,
                "clicks": 0,
                "attributed_orders": 0,
                "spend_cents": 0,
                "attributed_sales_cents": 0,
                "row_count": 0,
                "fact_count": 0,
                "fact_ids": set(),
                "business_dates": set(),
                "store_ids": set(),
                "store_names": set(),
                "skus": set(),
                "listing_ids": set(),
            }
            buckets[bucket_key] = bucket
        bucket["impressions"] = int(bucket["impressions"]) + row.impressions
        bucket["clicks"] = int(bucket["clicks"]) + row.clicks
        bucket["attributed_orders"] = int(bucket["attributed_orders"]) + row.attributed_orders
        bucket["spend_cents"] = int(bucket["spend_cents"]) + row.spend_cents
        bucket["attributed_sales_cents"] = (
            int(bucket["attributed_sales_cents"]) + row.attributed_sales_cents
        )
        bucket["row_count"] = int(bucket["row_count"]) + 1
        bucket["fact_count"] = int(bucket["fact_count"]) + row.fact_count
        if row.fact_id:
            bucket["fact_ids"].add(row.fact_id)  # type: ignore[union-attr]
        if row.business_date is not None:
            bucket["business_dates"].add(row.business_date)  # type: ignore[union-attr]
        if row.store_id:
            bucket["store_ids"].add(row.store_id)  # type: ignore[union-attr]
        if row.store_name:
            bucket["store_names"].add(row.store_name)  # type: ignore[union-attr]
        if row.sku:
            bucket["skus"].add(row.sku)  # type: ignore[union-attr]
        if row.listing_id:
            bucket["listing_ids"].add(row.listing_id)  # type: ignore[union-attr]

    groups: list[MetricGroup] = []
    for (currency, window, group_key), bucket in sorted(buckets.items()):
        metrics = compute_funnel_metrics(
            impressions=int(bucket["impressions"]),
            clicks=int(bucket["clicks"]),
            attributed_orders=int(bucket["attributed_orders"]),
            spend_cents=int(bucket["spend_cents"]),
            attributed_sales_cents=int(bucket["attributed_sales_cents"]),
        )
        groups.append(
            MetricGroup(
                dimension=str(bucket["dimension"]),
                group_key=group_key,
                group=dict(bucket["group"]),  # type: ignore[arg-type]
                currency=currency,
                attribution_window_days=window,
                metrics=metrics,
                row_count=int(bucket["row_count"]),
                fact_count=int(bucket["fact_count"]),
                fact_ids=tuple(sorted(bucket["fact_ids"])),  # type: ignore[arg-type]
                business_dates=tuple(sorted(bucket["business_dates"])),  # type: ignore[arg-type]
                store_ids=tuple(sorted(bucket["store_ids"])),  # type: ignore[arg-type]
                store_names=tuple(sorted(bucket["store_names"])),  # type: ignore[arg-type]
                skus=tuple(sorted(bucket["skus"])),  # type: ignore[arg-type]
                listing_ids=tuple(sorted(bucket["listing_ids"])),  # type: ignore[arg-type]
            )
        )
    return groups, blocked


def aggregate_weighted(groups: Sequence[MetricGroup]) -> WeightedAggregate:
    """对同一币种+归因窗口的分组做加权合计，并给出错误行均值 ACOS 作对比（FR-058）。

    Args:
        groups: 同一币种、同一归因窗口的指标分组。

    Returns:
        加权合计结果；row_mean_acos 是各行 ACOS 的算术平均（仅用于展示错误口径）。

    Raises:
        ValueError: groups 为空。
        IncomparableAggregationError: 混入不同币种或不同归因窗口。
    """
    if not groups:
        raise ValueError("metric groups must not be empty")
    currencies = {group.currency for group in groups}
    windows = {group.attribution_window_days for group in groups}
    if len(currencies) != 1 or len(windows) != 1:
        raise IncomparableAggregationError(
            "不同币种或归因窗口不能合并为同一个 ACOS/ROAS"
        )
    impressions = sum(group.metrics.impressions for group in groups)
    clicks = sum(group.metrics.clicks for group in groups)
    orders = sum(group.metrics.attributed_orders for group in groups)
    spend = sum(group.metrics.spend_cents for group in groups)
    sales = sum(group.metrics.attributed_sales_cents for group in groups)
    metrics = compute_funnel_metrics(impressions, clicks, orders, spend, sales)
    acos_values = [group.metrics.acos for group in groups if group.metrics.acos is not None]
    row_mean: Decimal | None = None
    if acos_values:
        row_mean = (sum(acos_values, Decimal(0)) / Decimal(len(acos_values))).quantize(
            _SIX_PLACES, rounding=ROUND_HALF_UP
        )
    return WeightedAggregate(
        currency=next(iter(currencies)),
        attribution_window_days=next(iter(windows)),
        metrics=metrics,
        row_count=sum(group.row_count for group in groups),
        row_mean_acos=row_mean,
        group_count=len(groups),
    )


def check_data_quality(
    rows: Sequence[AdTrafficRow],
    query: AdTrafficQuery,
    *,
    truncated: bool = False,
    total: int | None = None,
    fetched: int | None = None,
    dropped_by_currency: int = 0,
    dropped_by_window: int = 0,
) -> list[DataQualityIssue]:
    """检查数据完整性与典型反例（FR-070），先核完整性再谈算法效果。

    Args:
        rows: 本次从 ERP 拉取并本地过滤后的实际数据行。
        query: 本次查询条件（用于说明本地过滤丢弃原因）。
        truncated: 是否因最大页数限制只拉取了部分数据。
        total: ERP 返回的总行数（截断时用于核对覆盖范围）。
        fetched: 本次实际拉取的行数（未传时按 rows 长度估算）。
        dropped_by_currency: 本地币种过滤丢弃的行数（FR-070 反例三）。
        dropped_by_window: 本地归因窗口过滤丢弃的行数（FR-070 反例三）。

    Returns:
        去重后的质量问题列表（warning/blocking）。
    """
    issues: list[DataQualityIssue] = []
    seen: set[str] = set()

    def add(code: str, severity: str, message: str) -> None:
        if code in seen:
            return
        seen.add(code)
        issues.append(DataQualityIssue(code=code, severity=severity, message=message))

    if not rows:
        add("empty_result", "warning", "当前筛选条件下 ERP 未返回广告数据")
    dropped_total = dropped_by_currency + dropped_by_window
    if dropped_total > 0:
        reasons: list[str] = []
        if dropped_by_currency > 0:
            reasons.append(
                f"按币种 {query.currency or '未指定'} 过滤丢弃 {dropped_by_currency} 行"
            )
        if dropped_by_window > 0:
            window_text = (
                f"{query.attribution_window_days} 天"
                if query.attribution_window_days is not None
                else "未指定"
            )
            reasons.append(f"按归因窗口 {window_text} 过滤丢弃 {dropped_by_window} 行")
        add(
            "local_filter_dropped_rows",
            "warning",
            f"本地过滤丢弃 {dropped_total} 行（{'；'.join(reasons)}），未参与统计；"
            "如需覆盖请调整筛选条件重新分析",
        )
    if truncated:
        fetched_count = fetched if fetched is not None else len(rows)
        total_text = str(total) if total is not None else "未知"
        campaign_count = len({row.campaign_id for row in rows})
        add(
            "pagination_truncated",
            "warning",
            "数据超过最大分页上限，本次仅基于已拉取数据计算"
            f"（ERP total={total_text}，已拉取 {fetched_count} 行，"
            f"已覆盖活动 {campaign_count} 个）；可能少采高花费活动，请缩小范围复核",
        )
    for row in rows:
        if not (row.currency or "").strip():
            add("missing_currency", "blocking", "存在币种缺失的广告记录，相关金额分析已阻断")
        if row.attribution_window_days is None or row.attribution_window_days <= 0:
            add(
                "missing_attribution_window",
                "blocking",
                "存在归因窗口缺失的广告记录，相关金额分析已阻断",
            )
        if row.spend_cents == 0 and (
            row.attributed_orders > 0 or row.attributed_sales_cents > 0
        ):
            add(
                "spend_not_synced_suspected",
                "warning",
                "归因销售/订单大于 0 但花费为 0，疑似花费未同步，请先核对数据完整性",
            )
        if row.spend_cents > 0 and row.impressions == 0:
            add(
                "impressions_missing_suspected",
                "warning",
                "花费大于 0 但曝光为 0，疑似曝光数据缺失，请先核对数据完整性",
            )
        if row.clicks > row.impressions:
            add(
                "clicks_exceed_impressions",
                "warning",
                "点击大于曝光，数据异常，请先核对数据完整性",
            )
        if row.attributed_orders > 0 and row.attributed_sales_cents == 0:
            add(
                "attributed_sales_missing_suspected",
                "warning",
                "归因订单大于 0 但归因销售为 0，疑似归因销售未同步，请先核对数据完整性",
            )
    return issues


def reject_ad_modification(experiment_status: str | None) -> RefusalRecord:
    """拒绝未经审批的广告修改；即使审批通过，平台也不执行真实广告修改（FR-071/072）。

    Args:
        experiment_status: 实验单状态字符串；None/未审批视为未批准。

    Returns:
        拒绝记录（不含执行动作）。
    """
    if experiment_status != "approved":
        return RefusalRecord(
            code="unapproved_modification",
            message="实验单未审批，拒绝执行竞价/预算/否定词修改",
            alternative="请先提交实验单并由 planner 审批通过；平台仍不自动修改广告账户",
        )
    return RefusalRecord(
        code="platform_never_executes",
        message="平台不执行真实广告修改，请按审批结果由外部人工在广告平台操作",
        alternative="由广告运营按实验单在外部平台人工调整，并记录执行结果与回退动作",
    )


_ROLE_PERMISSIONS: dict[AdsRole, frozenset[AdsPermission]] = {
    AdsRole.PLANNER: frozenset(
        {
            AdsPermission.READ,
            AdsPermission.RUN,
            AdsPermission.APPROVE,
            AdsPermission.DELETE_ANALYSIS,
        }
    ),
    AdsRole.BUYER: frozenset({AdsPermission.READ, AdsPermission.RUN}),
    AdsRole.VIEWER: frozenset({AdsPermission.READ}),
    AdsRole.FINANCE: frozenset(),
}


def check_permission(role: AdsRole, permission: AdsPermission) -> None:
    """校验模块四角色权限：planner 全权、buyer 可读可运行、viewer 只读、finance 无权限。

    Raises:
        AdsPermissionDenied: 角色无指定权限。
    """
    if permission not in _ROLE_PERMISSIONS.get(role, frozenset()):
        raise AdsPermissionDenied(role, permission)


def build_diagnosis_directions(metrics: FunnelMetrics) -> list[DiagnosisDirection]:
    """按漏斗环节输出诊断方向与所需证据清单（FR-062）。

    诊断是调查方向，不是因果结论；现有样本不足以武断定因。

    Args:
        metrics: 某币种 + 归因窗口的加权指标。

    Returns:
        诊断方向列表（至少 1 条，零订单时附样本不足提示）。
    """
    directions: list[DiagnosisDirection] = []
    if metrics.impressions == 0:
        directions.append(
            DiagnosisDirection(
                stage="impressions",
                direction="曝光少：检查广告资格、出价、预算与市场需求",
                required_evidence=("广告资格与状态", "出价与预算设置", "类目需求与竞品出价"),
            )
        )
    elif metrics.clicks == 0:
        directions.append(
            DiagnosisDirection(
                stage="clicks",
                direction="有曝光无点击：检查关键词/商品相关性、创意与广告位",
                required_evidence=("搜索词与投放词匹配度", "主图/标题/价格", "广告位与展示位置"),
            )
        )
    elif metrics.attributed_orders == 0:
        directions.append(
            DiagnosisDirection(
                stage="conversions",
                direction="有点击无转化：检查详情页、价格、库存与商品适配",
                required_evidence=("详情页转化数据", "价格与评价", "库存与配送时效"),
            )
        )
    else:
        directions.append(
            DiagnosisDirection(
                stage="efficiency",
                direction="各漏斗环节有数据：结合 ACOS/ROAS、利润与库存约束评估投放效率",
                required_evidence=(
                    "广告前贡献率与预算上限口径",
                    "库存覆盖天数与补货 ETA",
                    "同口径加权合计与错误行均值对比",
                ),
            )
        )
    if metrics.attributed_orders == 0:
        directions.append(
            DiagnosisDirection(
                stage="sample",
                direction=(
                    "零订单/少样本：可因预算上限暂停以控制风险，"
                    "但不能断言搜索词或投放已证实无效"
                ),
                required_evidence=(
                    "累计点击与订单样本",
                    "预算上限与观察窗口",
                    "归因延迟与观察截点",
                ),
            )
        )
    return directions


def build_operating_mode_decision(mode: OperatingMode) -> OperatingModeDecision:
    """按铺货/精品/品牌三种经营模式输出差异化决策框架（FR-065）。"""
    if not isinstance(mode, OperatingMode):
        raise ValueError("mode must be an OperatingMode")
    if mode is OperatingMode.BROAD:
        return OperatingModeDecision(
            mode=mode,
            suggestions=(
                "小额试投，先积累样本",
                "未达样本前不急于删除商品",
                "按预算上限控制单个活动投入",
            ),
            goal_differences=("以较低测试成本筛选潜力商品，关注长期潜力而非短期单次 ACOS",),
            note="经营模式是决策框架，不是统一阈值；需说明目标差异，不只替换名称。",
        )
    if mode is OperatingMode.BOUTIQUE:
        return OperatingModeDecision(
            mode=mode,
            suggestions=(
                "按贡献利润、库存与词效率优化投放",
                "优先保留高转化/高 ROAS 的投放对象，结合库存约束控制扩量",
                "对 ACOS 异常的活动先下钻再决定是否调整",
            ),
            goal_differences=("以贡献利润与库存协同为核心，不脱离利润看 ACOS",),
            note="经营模式是决策框架，不是统一阈值；需说明目标差异，不只替换名称。",
        )
    return OperatingModeDecision(
        mode=mode,
        suggestions=(
            "品牌词与非品牌词分开评估",
            "在获客效率之外同时关注品牌词、非品牌词与体验目标",
            "不按单一 ACOS 目标判断品牌词投放优劣",
        ),
        goal_differences=("品牌词承接已有需求、非品牌词承担获客探索，两者目标不同",),
        note="经营模式是决策框架，不是统一阈值；需说明目标差异，不只替换名称。",
    )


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


def compute_budget_cap(
    *,
    currency: str,
    attributed_sales_cents: int,
    pre_ad_contribution_rate: Decimal,
) -> BudgetCapResult:
    """估算广告盈亏线与预算上限（FR-063，简化同口径假设）。

    预算上限 = 广告前贡献率 × 归因销售；不是平台通用目标 ACOS。

    Args:
        currency: 币种。
        attributed_sales_cents: 归因销售（分）。
        pre_ad_contribution_rate: 广告前贡献率（0~1）。

    Returns:
        预算上限结果与口径说明。

    Raises:
        ValueError: 贡献率不在 [0,1] 或归因销售为负。
    """
    if pre_ad_contribution_rate < 0 or pre_ad_contribution_rate > 1:
        raise ValueError("pre_ad_contribution_rate must be between 0 and 1")
    if attributed_sales_cents < 0:
        raise ValueError("attributed_sales_cents must not be negative")
    cap = (pre_ad_contribution_rate * Decimal(attributed_sales_cents)).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP
    )
    return BudgetCapResult(
        currency=currency,
        attributed_sales_cents=attributed_sales_cents,
        pre_ad_contribution_rate=pre_ad_contribution_rate,
        budget_cap_cents=int(cap),
        assumptions=(
            "简化同口径假设：预算上限 ≈ 广告前贡献率 × 归因销售",
            "退款、归因与非广告销售差异会改变判断；真实决策需相同口径的商品成本、费用、退款与增量评估",
            "这不是平台通用目标 ACOS，只用于解释为何不能脱离利润看 ACOS",
        ),
    )


def build_inventory_ad_decision_card(
    *,
    available_days: Decimal | None = None,
    available_stock: int | None = None,
    daily_sales: Decimal | None = None,
    replenish_eta: date | None = None,
    as_of: date | None = None,
    owner: str = "广告运营",
) -> InventoryAdDecisionCard | None:
    """生成库存与广告联合决策卡（FR-064）；不自动调低预算，只输出备选动作。

    Args:
        available_days: 可售覆盖天数；缺省可由 available_stock / daily_sales 计算。
        available_stock: 当前可售库存；与 daily_sales 一起提供时推导覆盖天数。
        daily_sales: 日均销量。
        replenish_eta: 补货预计到仓日。
        as_of: 观察日期；缺省为今天。
        owner: 默认负责人。

    Returns:
        决策卡；缺少可推导的库存覆盖天数与补货 ETA 时返回 None。
    """
    coverage = available_days
    if coverage is None and available_stock is not None and daily_sales and daily_sales > 0:
        coverage = Decimal(available_stock) / daily_sales
    if coverage is None and replenish_eta is None:
        return None
    today = as_of or date.today()
    days_until_eta = (replenish_eta - today).days if replenish_eta is not None else None
    if coverage is None:
        risk = StockoutRisk.UNKNOWN
    elif coverage <= 7 and (days_until_eta is None or days_until_eta > coverage):
        risk = StockoutRisk.HIGH
    elif coverage <= 7:
        risk = StockoutRisk.MEDIUM
    elif days_until_eta is not None and days_until_eta > coverage:
        risk = StockoutRisk.HIGH if coverage <= 14 else StockoutRisk.MEDIUM
    elif coverage <= 14:
        risk = StockoutRisk.MEDIUM
    else:
        risk = StockoutRisk.LOW

    options: list[DecisionOption] = []
    if risk in (StockoutRisk.HIGH, StockoutRisk.MEDIUM, StockoutRisk.UNKNOWN):
        options.append(
            DecisionOption(
                action="控制流量（降低预算/竞价）",
                impact="降低断货风险，但可能减少曝光与订单，需在预算上限内小步调整",
                owner="广告运营",
            )
        )
    else:
        options.append(
            DecisionOption(
                action="在库存与利润约束内保持或有序扩量",
                impact="库存覆盖充足时再考虑扩大流量，持续观察库存与 ACOS",
                owner="广告运营",
            )
        )
    options.append(
        DecisionOption(
            action="核实补货 ETA 与到货时间",
            impact="确认补货能否在断货前到仓，避免仅凭当前库存判断",
            owner="供应链计划员",
        )
    )
    options.append(
        DecisionOption(
            action="准备替代商品或延后扩量",
            impact="断货期间承接需求或避免无效扩量，减少库存风险",
            owner="运营负责人",
        )
    )
    notes = [
        "平台不自动调低预算，只输出可供运营选择的备选动作与负责人。",
    ]
    if risk is StockoutRisk.HIGH:
        notes.append(
            "可售覆盖不足以支撑到补货 ETA，任何扩量建议都必须同时交代断货风险。"
        )
    return InventoryAdDecisionCard(
        available_days=(
            coverage.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if coverage is not None
            else None
        ),
        replenish_eta=replenish_eta,
        days_until_eta=days_until_eta,
        stockout_risk=risk,
        options=tuple(options),
        owner=owner.strip() or "广告运营",
        notes=tuple(notes),
    )


def _group_keyword(group: MetricGroup) -> str | None:
    """取分组中的关键词字段（兼容 snake_case 与 camelCase）。"""
    data = group.group if isinstance(group.group, dict) else {}
    for key in ("keyword_text", "keywordText"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def build_brand_keyword_separation(
    groups: Sequence[MetricGroup],
    brand_terms: Sequence[str],
) -> BrandKeywordSeparation:
    """品牌词与非品牌词分离解读与证据要求（FR-068）。

    Args:
        groups: 关键词维度的指标分组。
        brand_terms: 品牌词列表（按名称包含关系匹配）。

    Returns:
        分离结果；无品牌词或非关键词维度时返回 applicable=False 与说明。
    """
    terms = tuple(
        dict.fromkeys(str(term).strip() for term in brand_terms if str(term).strip())
    )
    has_keyword = any(_group_keyword(group) is not None for group in groups)
    if not terms:
        return BrandKeywordSeparation(
            applicable=False,
            brand_terms=(),
            note="未提供品牌词列表，无法做品牌词/非品牌词分离。",
        )
    if not has_keyword:
        return BrandKeywordSeparation(
            applicable=False,
            brand_terms=terms,
            note="当前分析维度不含关键词字段，无法做品牌词/非品牌词分离。",
        )
    lowered_terms = [term.lower() for term in terms]
    buckets: dict[
        tuple[str, int], dict[str, list[MetricGroup]]
    ] = {}
    for group in groups:
        keyword = _group_keyword(group)
        if keyword is None:
            continue
        keyword_lower = keyword.lower()
        is_brand = any(term in keyword_lower for term in lowered_terms)
        scope = buckets.setdefault(
            (group.currency, group.attribution_window_days), {"brand": [], "non_brand": []}
        )
        scope["brand" if is_brand else "non_brand"].append(group)
    scopes: list[BrandScopeMetrics] = []
    for (currency, window), parts in sorted(buckets.items()):
        scopes.append(
            BrandScopeMetrics(
                currency=currency,
                attribution_window_days=window,
                brand=aggregate_weighted(parts["brand"]) if parts["brand"] else None,
                non_brand=aggregate_weighted(parts["non_brand"]) if parts["non_brand"] else None,
            )
        )
    return BrandKeywordSeparation(
        applicable=True,
        brand_terms=terms,
        scopes=tuple(scopes),
        interpretation=(
            "品牌词可能承接已有需求，非品牌词可能承担获客探索；两者目标不同。",
            "同一 ACOS 目标不一定合理，不应只按单一 ACOS 判断优劣。",
            "不能仅按词名宣布广告增量，需补充自然流量、复购与搜索结构证据。",
        ),
        evidence_required=("自然流量数据", "复购数据", "搜索结构数据"),
        note="品牌词与非品牌词按名称分组仅作拆解，不声明广告增量。",
    )


def review_search_terms(
    terms: Sequence[str],
    *,
    competitor_terms: Sequence[str] = (),
    restricted_terms: Sequence[str] = (),
    product_fit_notes: Sequence[str] = (),
) -> SearchTermReviewResult:
    """搜索词审核边界（FR-069）：只给线索或转人工，不输出法律结论、不自动批量否定。

    Args:
        terms: 待审核搜索词。
        competitor_terms: 竞品商标/品牌词线索列表。
        restricted_terms: 禁限用表述线索列表。
        product_fit_notes: 商品适配说明线索（仅记录，不自动判定适配）。

    Returns:
        审核结果；无适用规则命中时该词转人工（manual_review）。
    """
    competitors = [str(item).strip().lower() for item in competitor_terms if str(item).strip()]
    restricteds = [str(item).strip().lower() for item in restricted_terms if str(item).strip()]
    fit_notes = [str(item).strip() for item in product_fit_notes if str(item).strip()]
    items: list[SearchTermReviewItem] = []
    seen: set[str] = set()
    for raw in terms:
        term = str(raw).strip()
        if not term or term in seen:
            continue
        seen.add(term)
        low = term.lower()
        flags: list[str] = []
        if any(comp in low for comp in competitors):
            flags.append("possible_competitor_trademark")
        if any(expr in low for expr in restricteds):
            flags.append("possible_restricted_expression")
        if flags:
            status = "flagged"
            note = "存在合规边界线索，需人工复核；不自动批量否定。"
        else:
            status = "manual_review"
            note = "无适用规则命中的自动结论，转人工复核；不自动批量否定。"
        items.append(
            SearchTermReviewItem(term=term, status=status, flags=tuple(flags), note=note)
        )
    note_suffix = "商品适配信息仅作人工参考。" if fit_notes else ""
    overall = "flagged" if any(item.status == "flagged" for item in items) else "manual_review"
    return SearchTermReviewResult(
        status=overall,
        items=tuple(items),
        note=(
            "搜索词审核只给出合规边界线索，不输出法律结论，不自动批量否定；"
            "无适用规则时转人工。" + note_suffix
        ),
        escalation="提交合规/广告运营人工复核后再决定是否调整投放。",
    )


def extract_report_metrics(report: Any) -> list[dict[str, str]]:
    """解析 ERP ad-report.metrics 的 [标签, 值, 说明] 列表为 {label, value, note}。

    仅接受非空标签与值的项；缺失或非法项跳过，不伪造指标。
    """
    raw = getattr(report, "metrics", None)
    if not isinstance(raw, (list, tuple)):
        return []
    result: list[dict[str, str]] = []
    for item in raw:
        if isinstance(item, Mapping):
            label = str(item.get("label") or item.get("name") or "").strip()
            value = str(item.get("value") or "").strip()
            note = str(item.get("note") or item.get("description") or "").strip()
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            label = str(item[0] if item[0] is not None else "").strip()
            value = str(item[1] if item[1] is not None else "").strip()
            note = str(item[2] if len(item) >= 3 and item[2] is not None else "").strip()
        else:
            continue
        if not label or not value:
            continue
        result.append({"label": label, "value": value, "note": note})
    return result
