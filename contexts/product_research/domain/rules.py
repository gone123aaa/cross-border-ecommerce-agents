"""选品调研领域规则。

包含意图归一化与路由、趋势判定、利润测算、综合评分、九步 Pipeline 状态机与 RBAC 映射。
所有规则均为确定性纯函数（Pipeline 状态函数会就地更新传入状态对象）。
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from contexts.product_research.domain.models import (
    DEFAULT_MARKETPLACE,
    DEFAULT_TARGET_MARGIN,
    FBA_FEE_TABLE,
    GRADE_RECOMMENDATIONS,
    GRADE_THRESHOLDS,
    MIN_REFERRAL_FEE,
    PIPELINE_ORDER,
    SCORE_WEIGHTS,
    CategoryNode,
    Confidence,
    DataSource,
    DomainError,
    ExecutionPath,
    Grade,
    Intent,
    IntentResult,
    KeywordCompetition,
    Marketplace,
    Permission,
    PipelineState,
    PipelineStep,
    ProfitBreakdown,
    ProfitInput,
    ReviewItem,
    Role,
    RunStatus,
    ScoreDimension,
    ScoreDimensions,
    ScoreResult,
    StepState,
    StepStatus,
    StopReason,
    SupplierItem,
    SupplierPlatform,
    TrendDirection,
    TrendEvaluation,
)

_FOUR_PLACES = Decimal("0.0001")
_TWO_PLACES = Decimal("0.01")

# 意图到单步 Pipeline 的映射（FULL_PIPELINE / QNA 单独处理）。
_SINGLE_INTENT_STEP: dict[Intent, PipelineStep] = {
    Intent.MARKET_OVERVIEW: PipelineStep.MARKET_OVERVIEW,
    Intent.TREND: PipelineStep.TREND,
    Intent.CATEGORY: PipelineStep.CATEGORY,
    Intent.COMPETITOR: PipelineStep.COMPETITOR,
    Intent.REVIEW: PipelineStep.REVIEW,
    Intent.KEYWORD: PipelineStep.KEYWORD,
    Intent.PROFIT: PipelineStep.PROFIT,
    Intent.SUPPLIER: PipelineStep.SUPPLIER,
    Intent.SCORE: PipelineStep.SCORE,
}

# 选品调研 RBAC 映射（FR-017）：查看所有角色；运行 planner/buyer；缓存管理仅 planner；
# finance 为利润与对账专属角色，选品调研模块无权限。
_ROLE_PERMISSIONS: dict[Role, set[Permission]] = {
    Role.PLANNER: {Permission.READ, Permission.RUN, Permission.MANAGE_CACHE},
    Role.BUYER: {Permission.READ, Permission.RUN},
    Role.VIEWER: {Permission.READ},
    Role.FINANCE: set(),
}


def execution_path_for(intent: Intent) -> ExecutionPath:
    """根据意图返回执行路径。

    Args:
        intent: 已归一化的调研意图。

    Returns:
        ExecutionPath.PIPELINE / SINGLE_STEP / QNA。
    """
    if intent is Intent.FULL_PIPELINE:
        return ExecutionPath.PIPELINE
    if intent is Intent.QNA:
        return ExecutionPath.QNA
    return ExecutionPath.SINGLE_STEP


def normalize_intent(raw: str | Intent | None) -> Intent:
    """归一化意图；无法识别或为空时默认 qna。

    Args:
        raw: 原始意图字符串或 Intent。

    Returns:
        合法的 Intent。
    """
    if isinstance(raw, Intent):
        return raw
    if not raw or not str(raw).strip():
        return Intent.QNA
    try:
        return Intent(str(raw).strip().lower())
    except ValueError:
        return Intent.QNA


def build_intent_result(
    query: str,
    intent: str | Intent | None = None,
    keyword: str = "",
    marketplace: str | Marketplace | None = None,
    additional_params: Mapping[str, Any] | None = None,
) -> IntentResult:
    """构造归一化后的意图识别结果。

    Args:
        query: 用户原始输入，不能为空。
        intent: 原始意图，未知值回退 qna。
        keyword: 提取出的关键词；为空时回退为原始输入。
        marketplace: 目标站点；为空时默认 US，仅支持 US/UK/DE/JP/CA。
        additional_params: 附加参数。

    Returns:
        IntentResult。

    Raises:
        DomainError: query 为空或站点不受支持。
    """
    cleaned_query = (query or "").strip()
    if not cleaned_query:
        raise DomainError("用户输入不能为空")
    cleaned_keyword = (keyword or "").strip() or cleaned_query
    resolved_marketplace = _resolve_marketplace(marketplace)
    params = dict(additional_params) if additional_params else {}
    return IntentResult(
        query=cleaned_query,
        intent=normalize_intent(intent),
        keyword=cleaned_keyword,
        marketplace=resolved_marketplace,
        additional_params=params,
    )


def _resolve_marketplace(value: str | Marketplace | None) -> Marketplace:
    """解析站点；空值返回默认 US，非法值抛 DomainError。"""
    if value is None or (isinstance(value, str) and not value.strip()):
        return DEFAULT_MARKETPLACE
    if isinstance(value, Marketplace):
        return value
    candidate = str(value).strip().upper()
    try:
        return Marketplace(candidate)
    except ValueError as exc:
        supported = "/".join(item.value for item in Marketplace)
        raise DomainError(f"不支持的站点: {value}（支持 {supported}）") from exc


def plan_for_intent(intent: Intent) -> list[PipelineStep]:
    """按意图返回待执行步骤列表。

    Args:
        intent: 已归一化的意图。

    Returns:
        full_pipeline 返回固定九步；单工具意图返回对应一步；qna 返回空列表。
    """
    if intent is Intent.FULL_PIPELINE:
        return list(PIPELINE_ORDER)
    if intent is Intent.QNA:
        return []
    return [_SINGLE_INTENT_STEP[intent]]


def evaluate_trend(
    points: Sequence[Decimal | float | int] | None,
    *,
    available: bool = True,
) -> TrendEvaluation:
    """评估趋势方向。

    判定规则：后半段均值 / 前半段均值 > 1.1 为 up，< 0.9 为 down，其余为 stable。
    数据不可用、点不足或前半段均值非正时返回 stable + Low 置信度。

    Args:
        points: 时间序列（旧 -> 新）。
        available: 数据源是否可用。

    Returns:
        TrendEvaluation。
    """
    converted = tuple(Decimal(str(item)) for item in (points or ()))
    if not available or len(converted) < 2:
        return TrendEvaluation(
            direction=TrendDirection.STABLE,
            growth_rate=Decimal("0"),
            confidence=Confidence.LOW,
            available=False,
            points=converted,
        )

    mid = len(converted) // 2
    first_half = converted[:mid]
    second_half = converted[mid:]
    first_mean = sum(first_half, Decimal("0")) / Decimal(len(first_half))
    second_mean = sum(second_half, Decimal("0")) / Decimal(len(second_half))
    if first_mean <= 0:
        return TrendEvaluation(
            direction=TrendDirection.STABLE,
            growth_rate=Decimal("0"),
            confidence=Confidence.LOW,
            available=False,
            points=converted,
        )

    ratio = second_mean / first_mean
    growth_rate = (ratio - Decimal("1")).quantize(_FOUR_PLACES, rounding=ROUND_HALF_UP)
    if ratio > Decimal("1.1"):
        direction = TrendDirection.UP
    elif ratio < Decimal("0.9"):
        direction = TrendDirection.DOWN
    else:
        direction = TrendDirection.STABLE

    if len(converted) >= 8:
        confidence = Confidence.HIGH
    elif len(converted) >= 4:
        confidence = Confidence.MEDIUM
    else:
        confidence = Confidence.LOW
    return TrendEvaluation(
        direction=direction,
        growth_rate=growth_rate,
        confidence=confidence,
        available=True,
        points=converted,
    )


def trend_stop_reason(evaluation: TrendEvaluation) -> StopReason | None:
    """趋势下行时返回提前终止原因，否则返回 None。

    Args:
        evaluation: 趋势评估结果。

    Returns:
        下行返回 StopReason.TREND_DOWN，其余返回 None。
    """
    if evaluation.direction is TrendDirection.DOWN:
        return StopReason.TREND_DOWN
    return None


def calculate_profit(
    profit_input: ProfitInput,
    target_margin: Decimal = DEFAULT_TARGET_MARGIN,
) -> ProfitBreakdown:
    """确定性计算利润明细与利润率。

    公式：
        referral_fee = max(selling_price * commission_rate, MIN_REFERRAL_FEE)
        fba_fulfillment = 基础费 + 每磅续重费 * weight_lb
        import_duty = cost_price * duty_rate
        total_fees = referral + fba + storage + shipping + import_duty
        net_profit = selling_price - cost_price - total_fees
        profit_margin_rate = net_profit / selling_price

    Args:
        profit_input: 测算输入。
        target_margin: 目标利润率（小数，默认 0.25）。

    Returns:
        ProfitBreakdown。

    Raises:
        DomainError: 输入参数非法（售价非正、费用为负、比例越界）。
    """
    _validate_profit_input(profit_input, target_margin)

    referral_fee = max(
        (profit_input.selling_price * profit_input.commission_rate).quantize(
            _FOUR_PLACES, rounding=ROUND_HALF_UP
        ),
        MIN_REFERRAL_FEE,
    )
    base_fee, per_lb_fee = FBA_FEE_TABLE[profit_input.size_tier]
    fba_fulfillment = (base_fee + per_lb_fee * profit_input.weight_lb).quantize(
        _FOUR_PLACES, rounding=ROUND_HALF_UP
    )
    import_duty = (profit_input.cost_price * profit_input.duty_rate).quantize(
        _FOUR_PLACES, rounding=ROUND_HALF_UP
    )
    total_fees = (
        referral_fee
        + fba_fulfillment
        + profit_input.storage_fee
        + profit_input.shipping_cost
        + import_duty
    ).quantize(_FOUR_PLACES, rounding=ROUND_HALF_UP)
    net_profit = (
        profit_input.selling_price - profit_input.cost_price - total_fees
    ).quantize(_FOUR_PLACES, rounding=ROUND_HALF_UP)
    margin_rate = (net_profit / profit_input.selling_price).quantize(
        _FOUR_PLACES, rounding=ROUND_HALF_UP
    )
    margin_percent = (margin_rate * Decimal("100")).quantize(
        _TWO_PLACES, rounding=ROUND_HALF_UP
    )
    return ProfitBreakdown(
        selling_price=profit_input.selling_price,
        cost_price=profit_input.cost_price,
        referral_fee=referral_fee,
        fba_fulfillment=fba_fulfillment,
        storage_fee=profit_input.storage_fee,
        shipping_cost=profit_input.shipping_cost,
        import_duty=import_duty,
        total_fees=total_fees,
        net_profit=net_profit,
        profit_margin_rate=margin_rate,
        profit_margin_percent=margin_percent,
        target_margin_rate=target_margin,
        meets_target=margin_rate >= target_margin,
    )


def _validate_profit_input(profit_input: ProfitInput, target_margin: Decimal) -> None:
    """校验利润测算输入，非法时抛 DomainError。"""
    if profit_input.selling_price <= 0:
        raise DomainError("售价必须大于 0")
    non_negative_fields = {
        "成本": profit_input.cost_price,
        "仓储费": profit_input.storage_fee,
        "运费": profit_input.shipping_cost,
        "重量": profit_input.weight_lb,
        "佣金费率": profit_input.commission_rate,
        "关税税率": profit_input.duty_rate,
    }
    for name, value in non_negative_fields.items():
        if value < 0:
            raise DomainError(f"{name}不能为负数")
    if not (Decimal("0") <= target_margin <= Decimal("1")):
        raise DomainError("目标利润率必须在 0 到 1 之间")


def profit_stop_reason(
    breakdown: ProfitBreakdown,
    target_margin: Decimal | None = None,
) -> StopReason | None:
    """利润率低于目标时返回提前终止原因，否则返回 None。

    等于目标利润率时不终止（严格小于才终止）。

    Args:
        breakdown: 利润测算结果。
        target_margin: 覆盖目标利润率；默认使用 breakdown 中的目标值。

    Returns:
        低于目标返回 StopReason.PROFIT_BELOW_TARGET，否则返回 None。
    """
    threshold = breakdown.target_margin_rate if target_margin is None else target_margin
    if breakdown.profit_margin_rate < threshold:
        return StopReason.PROFIT_BELOW_TARGET
    return None


def score_product(dimensions: ScoreDimensions) -> ScoreResult:
    """按固定权重计算五维加权总分、等级、推荐动作与建议。

    Args:
        dimensions: 五维得分，每维 0~100。

    Returns:
        ScoreResult。

    Raises:
        DomainError: 任一维度超出 [0, 100]。
    """
    raw_scores: dict[ScoreDimension, Decimal] = {
        ScoreDimension.MARKET_DEMAND: dimensions.market_demand,
        ScoreDimension.TREND: dimensions.trend,
        ScoreDimension.COMPETITION: dimensions.competition,
        ScoreDimension.PROFIT: dimensions.profit,
        ScoreDimension.SUPPLY_CHAIN: dimensions.supply_chain,
    }
    for dimension, value in raw_scores.items():
        if value < 0 or value > 100:
            raise DomainError(f"维度 {dimension.value} 得分必须在 0 到 100 之间")

    overall = sum(
        (raw_scores[dimension] * weight for dimension, weight in SCORE_WEIGHTS.items()),
        Decimal("0"),
    ).quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
    grade = grade_for_score(overall)
    recommendation, advice = GRADE_RECOMMENDATIONS[grade]
    return ScoreResult(
        overall_score=overall,
        breakdown=raw_scores,
        weights=dict(SCORE_WEIGHTS),
        grade=grade,
        recommendation=recommendation,
        advice=advice,
    )


def grade_for_score(overall_score: Decimal) -> Grade:
    """按阈值把总分映射为等级：>=80 A，>=65 B，>=50 C，否则 D。

    Args:
        overall_score: 加权总分。

    Returns:
        Grade。
    """
    if overall_score < 0 or overall_score > 100:
        raise DomainError("总分必须在 0 到 100 之间")
    for grade, threshold in GRADE_THRESHOLDS:
        if overall_score >= threshold:
            return grade
    return Grade.D


def keyword_word_count(keyword: str) -> int:
    """按空白分隔的 token 统计关键词词数（中文无空格按 1 个词处理）。

    Args:
        keyword: 关键词文本。

    Returns:
        词数；空白输入返回 0。
    """
    return len(keyword.split())


def keyword_competition(keyword: str) -> KeywordCompetition:
    """按词数启发式评估关键词竞争度。

    规则：词数 >=5 低竞争，>=3 中等，其余高竞争。

    Args:
        keyword: 关键词文本。

    Returns:
        KeywordCompetition。

    Raises:
        DomainError: 关键词为空或仅含空白。
    """
    word_count = keyword_word_count(keyword)
    if word_count == 0:
        raise DomainError("关键词不能为空")
    if word_count >= 5:
        return KeywordCompetition.LOW
    if word_count >= 3:
        return KeywordCompetition.MEDIUM
    return KeywordCompetition.HIGH


def is_long_tail_keyword(keyword: str) -> bool:
    """判断关键词是否为长尾词（词数 >=3）。

    Args:
        keyword: 关键词文本。

    Returns:
        长尾词返回 True，否则 False。
    """
    return keyword_word_count(keyword) >= 3


# 关键词搜索量与建议 CPC 的启发式估算值（按竞争度分档，非真实平台数据）
_KEYWORD_SEARCH_VOLUME_TIERS: dict[KeywordCompetition, int] = {
    KeywordCompetition.HIGH: 20_000,
    KeywordCompetition.MEDIUM: 8_000,
    KeywordCompetition.LOW: 3_000,
}
_KEYWORD_CPC_TIERS: dict[KeywordCompetition, Decimal] = {
    KeywordCompetition.HIGH: Decimal("1.20"),
    KeywordCompetition.MEDIUM: Decimal("0.85"),
    KeywordCompetition.LOW: Decimal("0.50"),
}


def estimate_keyword_search_volume(keyword: str) -> int:
    """按竞争度启发式估算关键词月搜索量（非真实平台数据）。

    Args:
        keyword: 关键词文本。

    Returns:
        预估月搜索量。

    Raises:
        DomainError: 关键词为空或仅含空白。
    """
    return _KEYWORD_SEARCH_VOLUME_TIERS[keyword_competition(keyword)]


def estimate_keyword_cpc(keyword: str) -> Decimal:
    """按竞争度启发式估算建议 CPC（非真实平台数据）。

    Args:
        keyword: 关键词文本。

    Returns:
        预估建议 CPC（保留两位小数）。

    Raises:
        DomainError: 关键词为空或仅含空白。
    """
    return _KEYWORD_CPC_TIERS[keyword_competition(keyword)]


SUPPLIER_LEAD_NOTE = "供应商搜索结果为线索，不代表已通过资质/样品审核"


def normalize_supplier_platform(platform: SupplierPlatform | str) -> SupplierPlatform:
    """将供应商平台枚举或字符串规范化为 SupplierPlatform。

    Args:
        platform: 平台枚举或字符串（1688/alibaba，大小写不敏感）。

    Returns:
        规范化后的 SupplierPlatform。

    Raises:
        DomainError: 平台非字符串/枚举或不在支持列表中。
    """
    if isinstance(platform, SupplierPlatform):
        return platform
    if not isinstance(platform, str):
        raise DomainError(f"不支持的供应商平台: {platform}")
    cleaned = platform.strip().lower()
    try:
        return SupplierPlatform(cleaned)
    except ValueError as exc:
        supported = "/".join(item.value for item in SupplierPlatform)
        raise DomainError(f"不支持的供应商平台: {platform}（支持 {supported}）") from exc


def _validate_supplier_price_bound(name: str, value: Decimal | None) -> None:
    """校验供应商价格筛选边界必须为非负有限 Decimal。"""
    if value is None:
        return
    if isinstance(value, bool) or not isinstance(value, Decimal):
        raise DomainError(f"参数 {name} 必须是数值")
    if not value.is_finite():
        raise DomainError(f"参数 {name} 必须是有限数值")
    if value < 0:
        raise DomainError(f"参数 {name} 不能为负数")


def select_suppliers(
    suppliers: Sequence[SupplierItem],
    *,
    min_price: Decimal | None = None,
    max_price: Decimal | None = None,
    min_order_quantity: int | None = None,
    limit: int | None = None,
) -> tuple[SupplierItem, ...]:
    """按价格区间与起订量筛选供应商，并按价格升序返回。

    筛选语义：
    - 价格区间为闭区间；设置任一价格边界时排除缺失价格的供应商；
    - min_order_quantity 表示买方目标起订量上限，仅保留供应商起订量 <= 该值且
      起订量已知的记录；
    - 排序按价格升序，缺失价格的供应商排在最后，价格相同保持原顺序；
    - limit 在筛选与排序后截断。

    Args:
        suppliers: 原始供应商列表。
        min_price: 目标最低价（可选，非负）。
        max_price: 目标最高价（可选，非负且不低于 min_price）。
        min_order_quantity: 可接受的最小起订量筛选值（可选，正整数）。
        limit: 最多返回数量（可选，正整数）。

    Returns:
        筛选、排序并截断后的供应商元组。

    Raises:
        DomainError: 价格边界、起订量筛选值或数量限制非法。
    """
    _validate_supplier_price_bound("min_price", min_price)
    _validate_supplier_price_bound("max_price", max_price)
    if min_price is not None and max_price is not None and min_price > max_price:
        raise DomainError("参数 min_price 不能高于 max_price")
    if min_order_quantity is not None and (
        isinstance(min_order_quantity, bool)
        or not isinstance(min_order_quantity, int)
        or min_order_quantity < 1
    ):
        raise DomainError("参数 min_order_quantity 必须是正整数")
    if limit is not None and (
        isinstance(limit, bool) or not isinstance(limit, int) or limit < 1
    ):
        raise DomainError("参数 limit 必须是正整数")

    filtered: list[SupplierItem] = []
    for item in suppliers:
        if min_price is not None or max_price is not None:
            # 设置价格边界时，缺失报价无法判断是否在目标区间内
            if item.price is None:
                continue
            if min_price is not None and item.price < min_price:
                continue
            if max_price is not None and item.price > max_price:
                continue
        if min_order_quantity is not None:
            # 起订量不明的供应商无法确认能否承接目标起订量
            if item.min_order_quantity is None:
                continue
            if item.min_order_quantity > min_order_quantity:
                continue
        filtered.append(item)

    ordered = sorted(
        filtered,
        key=lambda item: (
            item.price is None,
            item.price if item.price is not None else Decimal("0"),
        ),
    )
    if limit is not None:
        ordered = ordered[:limit]
    return tuple(ordered)


def supplier_price_range(
    suppliers: Sequence[SupplierItem],
) -> tuple[Decimal | None, Decimal | None]:
    """统计供应商报价区间（忽略缺失价格）。

    Args:
        suppliers: 供应商列表。

    Returns:
        (最低价, 最高价)；无有效价格时均为 None。
    """
    prices = [item.price for item in suppliers if item.price is not None]
    if not prices:
        return (None, None)
    return (min(prices), max(prices))


def score_supply_chain(supplier_count: int | None) -> Decimal:
    """按可用供应商数量计算供应链维度得分。

    规则：>=5 家 90 分、3-4 家 75 分、1-2 家 60 分、0 家或不可用 0 分。

    Args:
        supplier_count: 可用供应商数量；None 表示供应商数据不可用。

    Returns:
        供应链维度得分（0-100）。
    """
    if supplier_count is None or supplier_count <= 0:
        return Decimal("0")
    if supplier_count >= 5:
        return Decimal("90")
    if supplier_count >= 3:
        return Decimal("75")
    return Decimal("60")


# 评论关键词词典（FR-008：好评/差评关键词基于关键词匹配提取）
_POSITIVE_REVIEW_KEYWORDS: tuple[str, ...] = (
    "quiet",
    "easy to clean",
    "durable",
    "sturdy",
    "great",
    "love",
    "perfect",
    "works great",
    "good quality",
    "recommend",
    "excellent",
    "awesome",
)
_NEGATIVE_REVIEW_KEYWORDS: tuple[str, ...] = (
    "noisy",
    "loud",
    "leak",
    "leaks",
    "leaking",
    "broke",
    "broken",
    "stopped working",
    "hard to clean",
    "difficult to clean",
    "poor quality",
    "bad quality",
    "cheap",
    "flimsy",
    "weak",
    "defective",
    "smell",
    "odor",
    "returned",
)

# 差评关键词到改进建议的通用映射
_PAIN_IMPROVEMENT_MAP: dict[str, str] = {
    "noisy": "优化降噪结构，降低运行噪音",
    "loud": "优化降噪结构，降低运行噪音",
    "leak": "改进密封与水箱结构，解决漏水问题",
    "leaks": "改进密封与水箱结构，解决漏水问题",
    "leaking": "改进密封与水箱结构，解决漏水问题",
    "broke": "加强耐用性与品控，减少故障率",
    "broken": "加强耐用性与品控，减少故障率",
    "stopped working": "加强耐用性与品控，减少故障率",
    "defective": "加强耐用性与品控，减少故障率",
    "hard to clean": "优化可拆洗结构，便于日常清洁",
    "difficult to clean": "优化可拆洗结构，便于日常清洁",
    "poor quality": "提升用料与做工质量",
    "bad quality": "提升用料与做工质量",
    "cheap": "提升用料与做工质量",
    "flimsy": "提升用料与做工质量",
    "weak": "提升用料与做工质量",
    "smell": "改进材料与除味工艺",
    "odor": "改进材料与除味工艺",
    "returned": "核对图文描述，减少货不对板引发的退货",
}


def _count_keyword_matches(text_lower: str, keyword: str) -> int:
    """统计关键词在文本中的整词出现次数（英文按字母边界匹配）。"""
    pattern = rf"(?<![a-z]){re.escape(keyword)}(?![a-z])"
    return len(re.findall(pattern, text_lower))


def classify_review_sentiment(text: str) -> str:
    """基于关键词词典判定单条评论文本的情感倾向。

    正面关键词命中数大于负面为 positive，小于为 negative，持平或均未命中为 neutral。

    Args:
        text: 评论标题与正文拼接文本。

    Returns:
        "positive" / "neutral" / "negative"。
    """
    lowered = (text or "").lower()
    positive = sum(
        _count_keyword_matches(lowered, keyword)
        for keyword in _POSITIVE_REVIEW_KEYWORDS
    )
    negative = sum(
        _count_keyword_matches(lowered, keyword)
        for keyword in _NEGATIVE_REVIEW_KEYWORDS
    )
    if positive > negative:
        return "positive"
    if negative > positive:
        return "negative"
    return "neutral"


def _extract_keyword_points(
    texts: Sequence[str],
    keywords: Sequence[str],
    limit: int,
) -> list[dict[str, Any]]:
    """从评论文本中统计关键词命中次数，按次数降序、关键词升序返回前 limit 项。"""
    counts: dict[str, int] = {}
    for text in texts:
        lowered = (text or "").lower()
        for keyword in keywords:
            matched = _count_keyword_matches(lowered, keyword)
            if matched:
                counts[keyword] = counts.get(keyword, 0) + matched
    ranked = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))
    return [
        {"keyword": keyword, "count": count}
        for keyword, count in ranked[:limit]
    ]


def extract_praise_points(
    reviews: Sequence[ReviewItem], *, limit: int = 5
) -> list[dict[str, Any]]:
    """从好评（评分 >=4）中按正面关键词匹配提取称赞点。

    Args:
        reviews: 评论列表。
        limit: 最多返回的称赞点数量，必须为正整数。

    Returns:
        [{"keyword": 关键词, "count": 命中次数}, ...]，按次数降序、关键词升序。

    Raises:
        DomainError: limit 非正数。
    """
    if limit <= 0:
        raise DomainError("limit 必须大于 0")
    texts = [
        f"{review.title} {review.body}"
        for review in reviews
        if review.rating >= 4
    ]
    return _extract_keyword_points(texts, _POSITIVE_REVIEW_KEYWORDS, limit)


def extract_pain_points(
    reviews: Sequence[ReviewItem], *, limit: int = 5
) -> list[dict[str, Any]]:
    """从差评（评分 <=2）中按负面关键词匹配提取抱怨点。

    Args:
        reviews: 评论列表。
        limit: 最多返回的抱怨点数量，必须为正整数。

    Returns:
        [{"keyword": 关键词, "count": 命中次数}, ...]，按次数降序、关键词升序。

    Raises:
        DomainError: limit 非正数。
    """
    if limit <= 0:
        raise DomainError("limit 必须大于 0")
    texts = [
        f"{review.title} {review.body}"
        for review in reviews
        if review.rating <= 2
    ]
    return _extract_keyword_points(texts, _NEGATIVE_REVIEW_KEYWORDS, limit)


def map_pain_points_to_suggestions(
    pain_points: Sequence[Mapping[str, Any]],
) -> list[str]:
    """将抱怨点关键词按映射表转换为去重后的改进建议（保持输入顺序）。

    Args:
        pain_points: 抱怨点列表，每项含 keyword 字段。

    Returns:
        改进建议文本列表；未知关键词忽略。
    """
    suggestions: list[str] = []
    seen: set[str] = set()
    for item in pain_points:
        keyword = str(item.get("keyword", "")).strip().lower()
        suggestion = _PAIN_IMPROVEMENT_MAP.get(keyword)
        if suggestion is None or suggestion in seen:
            continue
        seen.add(suggestion)
        suggestions.append(suggestion)
    return suggestions


# 类目穿透约束与估计分档：BSR 基准线为进入头部参考排名（越深阈值越大）。
MAX_CATEGORY_DEPTH = 5
MAX_CATEGORY_NODES = 30
_CATEGORY_BSR_TIERS: tuple[tuple[int, int], ...] = (
    (1, 1000),
    (2, 5000),
    (3, 20000),
)
_CATEGORY_BSR_DEEP_FLOOR = 50000
_CATEGORY_SIZE_TIERS: tuple[tuple[int, str], ...] = (
    (1, "大（估计月销量 5 万+）"),
    (2, "中（估计月销量 1 万–5 万）"),
    (3, "小（估计月销量 1 千–1 万）"),
)
_CATEGORY_SIZE_DEEP = "细分（估计月销量 1 千以下）"


def normalize_category_name(name: str) -> str:
    """归一化类目节点名称：合并空白并忽略大小写。

    Args:
        name: 原始类目名称。

    Returns:
        用于匹配的归一化名称。
    """
    return " ".join((name or "").split()).casefold()


def match_category_name(candidates: Sequence[str], category_name: str) -> int | None:
    """在候选类目名称中匹配目标名称。

    优先匹配归一化后的精确名称；未命中时按包含关系部分匹配并返回首个命中项。

    Args:
        candidates: 候选项名称列表（按页面顺序）。
        category_name: 目标类目节点名称。

    Returns:
        命中的下标；未指定名称或无匹配时返回 None。
    """
    target = normalize_category_name(category_name)
    if not target:
        return None
    normalized = [normalize_category_name(item) for item in candidates]
    for index, item in enumerate(normalized):
        if item == target:
            return index
    for index, item in enumerate(normalized):
        if item and (target in item or item in target):
            return index
    return None


def _validate_category_level(level: int) -> int:
    """校验类目层级为正整数，否则抛 DomainError。"""
    if isinstance(level, bool) or not isinstance(level, int) or level < 1:
        raise DomainError("类目层级必须是大于 0 的整数")
    return level


def estimate_category_bsr_benchmark(level: int) -> int:
    """按类目层级估算 BSR 基准线（参考值，层级越深阈值越大）。

    Args:
        level: 类目层级（从 1 开始）。

    Returns:
        估算的 BSR 基准排名。

    Raises:
        DomainError: 层级非法。
    """
    checked = _validate_category_level(level)
    for upper_level, benchmark in _CATEGORY_BSR_TIERS:
        if checked == upper_level:
            return benchmark
    return _CATEGORY_BSR_DEEP_FLOOR


def estimate_category_market_size(level: int) -> str:
    """按类目层级估算类目规模描述（显式标注为估计值）。

    Args:
        level: 类目层级（从 1 开始）。

    Returns:
        带“估计”标注的规模描述。

    Raises:
        DomainError: 层级非法。
    """
    checked = _validate_category_level(level)
    for upper_level, description in _CATEGORY_SIZE_TIERS:
        if checked == upper_level:
            return description
    return _CATEGORY_SIZE_DEEP


def _validate_category_depth(depth: int) -> int:
    """校验下钻深度为 1..MAX_CATEGORY_DEPTH 的整数。"""
    if (
        isinstance(depth, bool)
        or not isinstance(depth, int)
        or depth < 1
        or depth > MAX_CATEGORY_DEPTH
    ):
        raise DomainError(f"depth 必须是 1 到 {MAX_CATEGORY_DEPTH} 之间的整数")
    return depth


def limit_category_tree(
    nodes: Sequence[CategoryNode],
    *,
    depth: int,
    max_nodes: int = MAX_CATEGORY_NODES,
) -> tuple[CategoryNode, ...]:
    """按下钻深度与节点上限裁剪类目树。

    深度表示从传入节点起保留的最大层级数；节点上限按层级广度优先计数，
    优先保留浅层节点，预算耗尽后丢弃剩余节点及其子树。

    Args:
        nodes: 原始类目树根节点序列。
        depth: 最大保留层级数（1..MAX_CATEGORY_DEPTH）。
        max_nodes: 最多保留的节点总数。

    Returns:
        裁剪后的新类目树元组，不修改传入节点。

    Raises:
        DomainError: depth 或 max_nodes 非法。
    """
    _validate_category_depth(depth)
    if isinstance(max_nodes, bool) or not isinstance(max_nodes, int) or max_nodes < 1:
        raise DomainError("max_nodes 必须是大于 0 的整数")

    # 先按层级收集节点路径（子节点下标序列），广度优先决定保留哪些路径
    levels: list[list[tuple[tuple[int, ...], CategoryNode]]] = []
    current = [((index,), node) for index, node in enumerate(nodes)]
    level = 1
    while current and level <= depth:
        levels.append(current)
        if level == depth:
            break
        next_level: list[tuple[tuple[int, ...], CategoryNode]] = []
        for path, node in current:
            for child_index, child in enumerate(node.children):
                next_level.append((path + (child_index,), child))
        current = next_level
        level += 1

    selected: set[tuple[int, ...]] = set()
    for row in levels:
        for path, _node in row:
            if len(selected) >= max_nodes:
                break
            selected.add(path)
        if len(selected) >= max_nodes:
            break

    def _build(items: Sequence[CategoryNode], prefix: tuple[int, ...], level: int):
        kept: list[CategoryNode] = []
        for index, node in enumerate(items):
            path = prefix + (index,)
            if path not in selected:
                continue
            children: tuple[CategoryNode, ...] = ()
            if level < depth and node.children:
                children = tuple(_build(node.children, path, level + 1))
            kept.append(replace(node, children=children))
        return kept

    return tuple(_build(nodes, (), 1))


def create_pipeline_state() -> PipelineState:
    """创建初始 Pipeline 状态（九步全部 pending）。

    Returns:
        PipelineState。
    """
    return PipelineState(steps=[StepState(step=step) for step in PIPELINE_ORDER])


def start_step(state: PipelineState, step: PipelineStep) -> StepState:
    """开始执行下一个待执行步骤。

    Args:
        state: Pipeline 状态。
        step: 期望开始的步骤，必须等于下一个待执行步骤。

    Returns:
        更新为 running 的 StepState。

    Raises:
        DomainError: Pipeline 非运行中、已有运行中步骤、或步骤顺序不符。
    """
    if state.status is not RunStatus.RUNNING:
        raise DomainError("Pipeline 已结束，不能开始新步骤")
    if any(item.status is StepStatus.RUNNING for item in state.steps):
        raise DomainError("已有步骤正在运行")
    expected = state.next_pending_step()
    if expected is None:
        raise DomainError("没有待执行步骤")
    if expected is not step:
        raise DomainError(f"步骤顺序错误：期望 {expected.value}，实际 {step.value}")
    target = state.get_step(step)
    target.status = StepStatus.RUNNING
    return target


def complete_step(
    state: PipelineState,
    step: PipelineStep,
    *,
    source: DataSource = DataSource.LIVE,
    confidence: Confidence | None = None,
    message: str = "",
) -> None:
    """标记运行中的步骤完成；全部步骤结束后 Pipeline 自动完成。

    Args:
        state: Pipeline 状态。
        step: 步骤。
        source: 数据来源。
        confidence: 置信度。
        message: 补充说明。

    Raises:
        DomainError: 步骤不存在或未处于 running 状态。
    """
    target = _require_running_step(state, step)
    target.status = StepStatus.COMPLETED
    target.source = source
    target.confidence = confidence
    target.message = message
    _refresh_completion(state)


def fail_step(state: PipelineState, step: PipelineStep, message: str = "") -> None:
    """标记运行中的步骤失败，不中断 Pipeline（ACC-021）。

    Args:
        state: Pipeline 状态。
        step: 步骤。
        message: 失败说明。

    Raises:
        DomainError: 步骤不存在或未处于 running 状态。
    """
    target = _require_running_step(state, step)
    target.status = StepStatus.FAILED
    target.message = message
    _refresh_completion(state)


def stop_pipeline(state: PipelineState, reason: StopReason) -> None:
    """提前终止 Pipeline：剩余 pending/running 步骤标记为 skipped。

    Args:
        state: Pipeline 状态。
        reason: 终止原因。

    Raises:
        DomainError: Pipeline 已结束。
    """
    if state.status is not RunStatus.RUNNING:
        raise DomainError("Pipeline 已结束，不能重复终止")
    state.status = RunStatus.STOPPED
    state.stop_reason = reason
    for item in state.steps:
        if item.status in (StepStatus.PENDING, StepStatus.RUNNING):
            item.status = StepStatus.SKIPPED


def _require_running_step(state: PipelineState, step: PipelineStep) -> StepState:
    """校验 Pipeline 和指定步骤均处于 running 状态。"""
    if state.status is not RunStatus.RUNNING:
        raise DomainError("Pipeline 已结束")
    target = state.get_step(step)
    if target.status is not StepStatus.RUNNING:
        raise DomainError(f"步骤未在运行中: {step.value}")
    return target


def _refresh_completion(state: PipelineState) -> None:
    """没有剩余 pending/running 步骤时把 Pipeline 标记为 completed。"""
    if state.status is not RunStatus.RUNNING:
        return
    if all(
        item.status in (StepStatus.COMPLETED, StepStatus.FAILED, StepStatus.SKIPPED)
        for item in state.steps
    ):
        state.status = RunStatus.COMPLETED


def skip_step(state: PipelineState, step: PipelineStep, message: str = "") -> None:
    """把未选择的待执行步骤标记为 skipped，并刷新 Pipeline 完成状态。

    Args:
        state: Pipeline 状态。
        step: 待跳过步骤（必须处于 pending）。
        message: 跳过说明。

    Raises:
        DomainError: Pipeline 已结束或步骤不处于 pending 状态。
    """
    if state.status is not RunStatus.RUNNING:
        raise DomainError("Pipeline 已结束，不能跳过步骤")
    target = state.get_step(step)
    if target.status is not StepStatus.PENDING:
        raise DomainError(f"步骤不在待执行状态: {step.value}")
    target.status = StepStatus.SKIPPED
    target.message = message or "未选择该分析维度"
    _refresh_completion(state)


def check_permission(role: Role, permission: Permission) -> bool:
    """检查角色是否拥有指定权限。

    Args:
        role: 平台角色。
        permission: 操作权限。

    Returns:
        有权限返回 True，否则 False。
    """
    return permission in _ROLE_PERMISSIONS.get(role, set())


def ensure_permission(role: Role, permission: Permission) -> None:
    """校验权限，不足时抛 PermissionError。

    Args:
        role: 平台角色。
        permission: 操作权限。

    Raises:
        PermissionError: 角色无该权限。
    """
    if not check_permission(role, permission):
        raise PermissionError(f"角色 {role.value} 无权执行 {permission.value} 操作")


# 选品调研缓存键前缀（运行级缓存：同一组输入参数 + 站点 + 语言复用结果）。
RESEARCH_CACHE_KEY_PREFIX = "product_research:run:"
# 默认缓存 TTL（小时，与需求 FR-016 口径一致）。
DEFAULT_RESEARCH_CACHE_TTL_HOURS = 6


def _normalize_cache_marketplace(marketplace: Marketplace | str | None) -> str:
    """规范化缓存键中的站点：缺省按默认站点 US，字符串转大写。"""
    if marketplace is None:
        return DEFAULT_MARKETPLACE.value
    if isinstance(marketplace, Marketplace):
        return marketplace.value
    text = marketplace.strip().upper()
    return text or DEFAULT_MARKETPLACE.value


def build_research_cache_key(
    query: str,
    marketplace: Marketplace | str | None = None,
    language: str | None = None,
    options: str = "",
) -> str:
    """按运行级缓存口径生成缓存键：执行路径/意图不可预知，故使用规范化输入参数。

    规则：查询文本收拢空白并大小写不敏感；站点缺省按 US；语言去空白且空值等价；
    使用 JSON 稳定序列化后做 SHA-256，保证同参数稳定同键、不同参数不同键。

    Args:
        query: 用户调研问题或关键词。
        marketplace: 可选显式站点（枚举或字符串）；None 按默认站点 US。
        language: 可选输出语言；None 或空白等价为空字符串。

    Returns:
        形如 ``product_research:run:<sha256>`` 的缓存键。

    Raises:
        DomainError: 查询为空或仅含空白。
    """
    normalized_query = " ".join((query or "").split()).casefold()
    if not normalized_query:
        raise DomainError("用户输入不能为空")
    payload = {
        "query": normalized_query,
        "marketplace": _normalize_cache_marketplace(marketplace),
        "language": (language or "").strip(),
        "options": (options or "").strip(),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return f"{RESEARCH_CACHE_KEY_PREFIX}{digest}"


def is_cache_expired(
    created_at: datetime,
    ttl_hours: float,
    now: datetime,
) -> bool:
    """判断缓存条目是否已过期：到达 TTL 边界即过期；TTL 非正数视为过期。

    Args:
        created_at: 条目写入时间（naive 时间按 UTC 解释）。
        ttl_hours: 缓存有效期（小时）。
        now: 当前时间（naive 时间按 UTC 解释）。

    Returns:
        已过期返回 True，否则 False。
    """
    if ttl_hours <= 0:
        return True
    created = created_at if created_at.tzinfo is not None else created_at.replace(tzinfo=UTC)
    current = now if now.tzinfo is not None else now.replace(tzinfo=UTC)
    return current >= created + timedelta(hours=ttl_hours)
