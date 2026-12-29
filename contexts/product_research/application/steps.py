"""选品调研确定性分析步骤。

趋势分析：原始趋势点按月聚合，计算峰值月份、同比增速并调用领域规则判定方向。
利润测算：基于默认参数与附加参数覆盖值，调用领域规则计算 FBA 费用与利润率。
本模块不调用 LLM，数值计算全部由确定性代码完成。
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from statistics import median
from typing import Any

from contexts.product_research.application.dto import StepOutput
from contexts.product_research.domain.models import (
    DEFAULT_CATEGORY_DEPTH,
    DEFAULT_CURRENCY,
    DEFAULT_KEYWORD_COUNT,
    DEFAULT_PRODUCT_COUNT,
    DEFAULT_REVIEW_COUNT,
    DEFAULT_SUPPLIER_COUNT,
    DEFAULT_TARGET_MARGIN,
    AmazonProduct,
    AmazonProductDetail,
    AmazonSearchResult,
    CategoryNode,
    CategoryTreeResult,
    Confidence,
    DataSource,
    DomainError,
    IntentResult,
    KeywordCompetition,
    KeywordSuggestionResult,
    Marketplace,
    PipelineStep,
    ProfitInput,
    ReviewFetchResult,
    ScoreDimension,
    ScoreDimensions,
    SizeTier,
    StepStatus,
    SupplierItem,
    SupplierPlatform,
    SupplierSearchResult,
    TrendSeries,
)
from contexts.product_research.domain.ports import (
    AmazonProductPort,
    CategoryPort,
    KeywordPort,
    ReviewPort,
    SupplierPort,
    TrendPort,
)
from contexts.product_research.domain.rules import (
    MAX_CATEGORY_DEPTH,
    SUPPLIER_LEAD_NOTE,
    calculate_profit,
    classify_review_sentiment,
    estimate_keyword_cpc,
    estimate_keyword_search_volume,
    evaluate_trend,
    extract_pain_points,
    extract_praise_points,
    is_long_tail_keyword,
    keyword_competition,
    map_pain_points_to_suggestions,
    normalize_supplier_platform,
    profit_stop_reason,
    score_product,
    score_supply_chain,
    select_suppliers,
    supplier_price_range,
)

_TWO_PLACES = Decimal("0.01")
_FOUR_PLACES = Decimal("0.0001")

# 新品数量与占比依赖上架时间，搜索结果不包含该字段，显式标注不可得
NEW_PRODUCT_NOTE = "搜索结果不含上架时间，新品数量与占比暂不可得"

# BSR 估算月销量的分档表（排名上限 -> 预估月销量）
_BSR_SALES_TIERS: tuple[tuple[int, int], ...] = (
    (100, 3000),
    (1_000, 1200),
    (5_000, 400),
    (20_000, 120),
    (50_000, 40),
)
_BSR_SALES_FLOOR = 10
_REVIEW_TO_MONTHLY_SALES = Decimal("0.05")

_DECIMAL_PROFIT_PARAMS: tuple[str, ...] = (
    "selling_price",
    "cost_price",
    "weight_lb",
    "storage_fee",
    "shipping_cost",
    "duty_rate",
    "commission_rate",
    "target_margin",
)


def run_trend_step(trend: TrendPort, intent_result: IntentResult) -> StepOutput:
    """执行趋势分析步骤（确定性）。

    Args:
        trend: 趋势数据源端口。
        intent_result: 意图识别结果，提供关键词、站点与附加参数。

    Returns:
        StepOutput，data 含 direction、growth_rate、yoy_growth、peak_months、
        peak_months_detail、evidence、formula、trend_data、source、source_name、
        fetched_at、available、message。

    Raises:
        DomainError: 趋势点日期格式非法。
        Exception: 趋势适配器抛出的调用异常，由编排层统一降级。
    """
    timeframe = _resolve_timeframe(intent_result.additional_params)
    series = trend.fetch_trend(
        intent_result.keyword, intent_result.marketplace, timeframe
    )
    return _build_trend_output(series, timeframe)


def _resolve_timeframe(params: dict[str, Any]) -> str:
    """从附加参数读取时间范围，未提供或为空时使用 12m。"""
    raw = params.get("timeframe")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    return "12m"


def _month_key(raw_date: str) -> str:
    """把 ISO 日期转换为 YYYY-MM 月份键；格式非法时抛 DomainError。"""
    text = (raw_date or "").strip()
    parts = text.split("-")
    if len(parts) < 2:
        raise DomainError(f"趋势点日期格式非法: {raw_date}")
    try:
        year = int(parts[0])
        month = int(parts[1][:2] if len(parts[1]) > 2 else parts[1])
    except ValueError as exc:
        raise DomainError(f"趋势点日期格式非法: {raw_date}") from exc
    if not 1 <= month <= 12:
        raise DomainError(f"趋势点日期格式非法: {raw_date}")
    return f"{year:04d}-{month:02d}"


def _build_trend_output(series: TrendSeries, timeframe: str) -> StepOutput:
    """聚合月度趋势并生成步骤输出快照。"""
    monthly_sums: dict[str, Decimal] = {}
    monthly_counts: dict[str, int] = {}
    for point in series.points:
        key = _month_key(point.date)
        monthly_sums[key] = monthly_sums.get(key, Decimal("0")) + Decimal(str(point.value))
        monthly_counts[key] = monthly_counts.get(key, 0) + 1

    sorted_months = sorted(monthly_sums)
    monthly_values = [
        (monthly_sums[month] / Decimal(monthly_counts[month])).quantize(
            _TWO_PLACES, rounding=ROUND_HALF_UP
        )
        for month in sorted_months
    ]
    trend_data = [
        {"date": month, "value": float(value)}
        for month, value in zip(sorted_months, monthly_values, strict=True)
    ]

    peak_months: list[str] = []
    if monthly_values:
        max_value = max(monthly_values)
        peak_months = [
            month
            for month, value in zip(sorted_months, monthly_values, strict=True)
            if value == max_value
        ]

    yoy_growth = _calculate_yoy_growth(sorted_months, monthly_values)
    evaluation = evaluate_trend(monthly_values, available=series.available)
    available = evaluation.available and series.available
    peak_months_detail = _build_peak_months_detail(sorted_months, monthly_values)
    evidence, formula = _build_trend_evidence(sorted_months, monthly_values)

    if available:
        message = series.message
    else:
        message = series.message or "趋势数据不可用，已按稳定方向降级（Low 置信度）"

    data: dict[str, Any] = {
        "keyword": series.keyword,
        "marketplace": series.marketplace.value,
        "timeframe": series.timeframe or timeframe,
        "direction": evaluation.direction.value,
        "growth_rate": float(evaluation.growth_rate),
        "yoy_growth": None if yoy_growth is None else float(yoy_growth),
        "evidence": evidence,
        "formula": formula,
        "peak_months": peak_months,
        "peak_months_detail": peak_months_detail,
        "trend_data": trend_data,
        "source": series.source.value,
        "source_name": series.source_name,
        "fetched_at": series.fetched_at.isoformat(),
        "available": available,
        "message": message,
    }
    return StepOutput(
        step=PipelineStep.TREND,
        status=StepStatus.COMPLETED,
        source=series.source,
        confidence=evaluation.confidence if available else Confidence.LOW,
        message=message,
        data=data,
        llm_calls=0,
    )


def _build_peak_months_detail(
    months: list[str], values: list[Decimal]
) -> list[dict[str, Any]]:
    """构建峰值月份 Top3 明细。

    Args:
        months: 按时间升序排列的 YYYY-MM 月份键。
        values: 与 months 对齐、保留 2 位小数的月度均值。

    Returns:
        按月度值降序、同值按月份升序排列的前 3 名列表，每项含
        rank/month/year/value；有效月份不足 3 个时返回空列表。
    """
    if len(months) < 3:
        return []
    ranked = sorted(
        zip(months, values, strict=True),
        key=lambda item: (-item[1], item[0]),
    )
    return [
        {
            "rank": rank,
            "month": month,
            "year": int(month[:4]),
            "value": float(value),
        }
        for rank, (month, value) in enumerate(ranked[:3], start=1)
    ]


def _build_trend_evidence(
    months: list[str], values: list[Decimal]
) -> tuple[dict[str, Any] | None, str]:
    """按 evaluate_trend 的前后半段口径生成证据区间与公式说明。

    Args:
        months: 按时间升序排列的 YYYY-MM 月份键。
        values: 与 months 对齐的月度均值。

    Returns:
        (evidence, formula)：有效月份 >= 2 且前半段均值 > 0 时返回区间与
        4 位小数均值（ROUND_HALF_UP）及公式说明；否则返回 (None, "")。
    """
    if len(months) < 2:
        return None, ""
    mid = len(months) // 2
    earlier_mean = sum(values[:mid], Decimal("0")) / Decimal(mid)
    if earlier_mean <= 0:
        return None, ""
    recent_mean = sum(values[mid:], Decimal("0")) / Decimal(len(months) - mid)
    earlier_avg = earlier_mean.quantize(_FOUR_PLACES, rounding=ROUND_HALF_UP)
    recent_avg = recent_mean.quantize(_FOUR_PLACES, rounding=ROUND_HALF_UP)
    evidence = {
        "earlier_period": f"{months[0]}~{months[mid - 1]}",
        "recent_period": f"{months[mid]}~{months[-1]}",
        "earlier_avg": float(earlier_avg),
        "recent_avg": float(recent_avg),
    }
    formula = (
        "growth_rate = (recent_avg / earlier_avg - 1)"
        f" = ({recent_avg} / {earlier_avg} - 1)"
    )
    return evidence, formula


def _calculate_yoy_growth(
    months: list[str], values: list[Decimal]
) -> Decimal | None:
    """计算最新月份相对去年同月的同比增长率；无法计算时返回 None。"""
    if not months:
        return None
    latest_month, latest_value = months[-1], values[-1]
    year = int(latest_month[:4])
    prior_key = f"{year - 1:04d}-{latest_month[5:7]}"
    if prior_key not in months:
        return None
    prior_value = values[months.index(prior_key)]
    if prior_value <= 0:
        return None
    return ((latest_value - prior_value) / prior_value).quantize(
        _FOUR_PLACES, rounding=ROUND_HALF_UP
    )


def run_profit_step(intent_result: IntentResult) -> StepOutput:
    """执行利润测算步骤（确定性）。

    Args:
        intent_result: 意图识别结果；默认值可被 additional_params 中的
            selling_price、cost_price、weight_lb、size_tier、storage_fee、
            shipping_cost、duty_rate、commission_rate、target_margin、currency 覆盖。

    Returns:
        StepOutput，data 含完整费用明细、净利润、利润率与是否达标。

    Raises:
        DomainError: 参数无法解析、取值非法或利润率输入越界。
    """
    params = intent_result.additional_params
    profit_input = _build_profit_input(params, intent_result.marketplace)
    target_margin = _resolve_target_margin(params)

    breakdown = calculate_profit(profit_input, target_margin)
    stop_reason = profit_stop_reason(breakdown, target_margin)
    meets_target = stop_reason is None

    data: dict[str, Any] = {
        "selling_price": float(breakdown.selling_price),
        "cost_price": float(breakdown.cost_price),
        "referral_fee": float(breakdown.referral_fee),
        "fba_fulfillment": float(breakdown.fba_fulfillment),
        "storage_fee": float(breakdown.storage_fee),
        "shipping_cost": float(breakdown.shipping_cost),
        "import_duty": float(breakdown.import_duty),
        "total_fees": float(breakdown.total_fees),
        "net_profit": float(breakdown.net_profit),
        "profit_margin_rate": float(breakdown.profit_margin_rate),
        "profit_margin_percent": float(breakdown.profit_margin_percent),
        "target_margin_rate": float(breakdown.target_margin_rate),
        "meets_target": meets_target,
        "marketplace": profit_input.marketplace.value,
        "currency": profit_input.currency,
    }
    message = "" if meets_target else "利润率低于目标利润率"
    return StepOutput(
        step=PipelineStep.PROFIT,
        status=StepStatus.COMPLETED,
        source=DataSource.NONE,
        confidence=Confidence.HIGH,
        message=message,
        data=data,
        llm_calls=0,
    )


def _build_profit_input(params: dict[str, Any], marketplace: Marketplace) -> ProfitInput:
    """由默认参数与附加参数构造 ProfitInput。"""
    values: dict[str, Any] = {
        "marketplace": marketplace,
        "currency": DEFAULT_CURRENCY,
    }
    for key in _DECIMAL_PROFIT_PARAMS:
        if key in params and key != "target_margin":
            values[key] = _to_decimal(key, params[key])
    if "size_tier" in params:
        values["size_tier"] = _to_size_tier(params["size_tier"])
    if "currency" in params and isinstance(params["currency"], str):
        currency = params["currency"].strip().upper()
        if currency:
            values["currency"] = currency
    try:
        return ProfitInput(**values)
    except TypeError as exc:
        raise DomainError(f"利润参数非法: {exc}") from exc


def _resolve_target_margin(params: dict[str, Any]) -> Decimal:
    """解析目标利润率；未提供时使用默认 25%。"""
    if "target_margin" in params:
        return _to_decimal("target_margin", params["target_margin"])
    return DEFAULT_TARGET_MARGIN


def _to_decimal(key: str, value: Any) -> Decimal:
    """把附加参数转换为有限 Decimal；布尔值与非数值抛 DomainError。"""
    if isinstance(value, bool) or value is None:
        raise DomainError(f"参数 {key} 必须是数值")
    try:
        converted = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise DomainError(f"参数 {key} 必须是数值") from exc
    if not converted.is_finite():
        raise DomainError(f"参数 {key} 必须是有限数值")
    return converted


def _to_size_tier(value: Any) -> SizeTier:
    """解析 FBA 尺寸档位；非法值抛 DomainError。"""
    if isinstance(value, SizeTier):
        return value
    if not isinstance(value, str):
        raise DomainError(f"参数 size_tier 非法: {value}")
    try:
        return SizeTier(value.strip().lower())
    except ValueError as exc:
        supported = "/".join(item.value for item in SizeTier)
        raise DomainError(f"参数 size_tier 非法: {value}（支持 {supported}）") from exc


def _resolve_product_count(params: dict[str, Any]) -> int:
    """从附加参数读取样本数量，未提供时使用默认 10；非法值抛 DomainError。"""
    if "product_count" not in params:
        return DEFAULT_PRODUCT_COUNT
    raw = params["product_count"]
    if isinstance(raw, bool):
        raise DomainError("参数 product_count 必须是正整数")
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise DomainError("参数 product_count 必须是正整数") from exc
    if isinstance(raw, float) and not raw.is_integer():
        raise DomainError("参数 product_count 必须是正整数")
    if str(raw).strip() != str(value) and not isinstance(raw, int):
        raise DomainError("参数 product_count 必须是正整数")
    if value <= 0:
        raise DomainError("参数 product_count 必须是正整数")
    return value


def _quantize2(value: Decimal) -> Decimal:
    """金额/统计值统一保留两位小数（四舍五入）。"""
    return value.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def _empty_market_stats() -> dict[str, Any]:
    """市场概览兜底空统计结构。"""
    return {
        "total_product_count": 0,
        "price_stats": {
            "count": 0,
            "average": None,
            "median": None,
            "min": None,
            "max": None,
            "std_dev": None,
        },
        "rating_stats": {"count": 0, "average": None, "min": None, "max": None},
        "review_stats": {
            "count": 0,
            "total": 0,
            "average": None,
            "median": None,
            "max": None,
        },
        "brand_count": 0,
        "brand_concentration": None,
        "top_brands": [],
        "new_product_count": None,
        "new_product_ratio": None,
        "new_product_note": NEW_PRODUCT_NOTE,
    }


def run_market_overview_step(
    amazon: AmazonProductPort,
    intent_result: IntentResult,
    *,
    overseas: Any = None,
    overseas_sources: tuple[str, ...] = (),
) -> StepOutput:
    """执行市场概览步骤（确定性统计）。

    Args:
        amazon: Amazon 数据源端口。
        intent_result: 意图识别结果，提供关键词、站点与 product_count 参数。

    Returns:
        StepOutput，data 含商品总数、价格/评分/评论统计、品牌数量与集中度、
        Top 品牌、新品占比占位说明、来源与置信度。

    Raises:
        DomainError: product_count 参数非法。
        Exception: Amazon 适配器抛出的调用异常，由编排层统一降级。
    """
    limit = _resolve_product_count(intent_result.additional_params)
    search = amazon.search_products(
        intent_result.keyword, intent_result.marketplace, limit
    )
    overseas_payload: dict[str, Any] | None = None
    if overseas is not None and overseas_sources:
        try:
            overseas_result = overseas.fetch_overseas(
                intent_result.keyword,
                intent_result.marketplace,
                list(overseas_sources),
                limit=10,
            )
            overseas_payload = _serialize_overseas_result(overseas_result)
        except Exception as exc:  # noqa: BLE001 - 海外补充失败不阻断主步骤
            overseas_payload = {
                "available": False,
                "message": f"海外补充数据不可用：{exc.__class__.__name__}",
                "blocks": [],
            }
    output = _build_market_overview_output(search)
    if overseas_payload is not None:
        output.data["overseas"] = overseas_payload
    return output


def _serialize_overseas_result(result: Any) -> dict[str, Any]:
    """把 OverseasResult 序列化为步骤 data 中的 overseas 结构。"""
    blocks: list[dict[str, Any]] = []
    for block in result.blocks:
        blocks.append(
            {
                "key": block.key,
                "label": block.label,
                "source": block.source.value,
                "source_name": block.source_name,
                "fetched_at": block.fetched_at.isoformat(),
                "available": block.available,
                "message": block.message,
                "items": [
                    {
                        "title": item.title,
                        "url": item.url,
                        "price": float(item.price) if item.price is not None else None,
                        "currency": item.currency,
                        "rating": item.rating,
                        "sold": item.sold,
                        "reviews": item.reviews,
                        "shop": item.shop,
                    }
                    for item in block.items
                ],
            }
        )
    return {
        "available": any(block.available for block in result.blocks),
        "keyword": result.keyword,
        "marketplace": result.marketplace.value,
        "message": "",
        "blocks": blocks,
    }


def _build_market_overview_output(search: AmazonSearchResult) -> StepOutput:
    """根据搜索结果生成市场概览步骤输出。"""
    available = search.available and len(search.products) > 0
    if not available:
        message = search.message or "搜索数据不可用，已返回空统计结构（Low 置信度）"
        data: dict[str, Any] = {
            "keyword": search.keyword,
            "marketplace": search.marketplace.value,
            **_empty_market_stats(),
            "source": search.source.value,
            "source_name": search.source_name,
            "fetched_at": search.fetched_at.isoformat(),
            "available": False,
            "message": message,
        }
        return StepOutput(
            step=PipelineStep.MARKET_OVERVIEW,
            status=StepStatus.COMPLETED,
            source=search.source,
            confidence=Confidence.LOW,
            message=message,
            data=data,
            llm_calls=0,
        )

    products = search.products
    prices = [Decimal(str(p.price)) for p in products if p.price is not None]
    price_stats = _price_stats(prices)
    ratings = [Decimal(str(p.rating)) for p in products if p.rating is not None]
    rating_stats = _rating_stats(ratings)
    reviews = [int(p.review_count) for p in products if p.review_count is not None]
    review_stats = _review_stats(reviews)
    brand_stats = _brand_stats(products)

    data = {
        "keyword": search.keyword,
        "marketplace": search.marketplace.value,
        "total_product_count": len(products),
        "price_stats": price_stats,
        "rating_stats": rating_stats,
        "review_stats": review_stats,
        "brand_count": brand_stats["brand_count"],
        "brand_concentration": brand_stats["brand_concentration"],
        "top_brands": brand_stats["top_brands"],
        "new_product_count": None,
        "new_product_ratio": None,
        "new_product_note": NEW_PRODUCT_NOTE,
        "source": search.source.value,
        "source_name": search.source_name,
        "fetched_at": search.fetched_at.isoformat(),
        "available": True,
        "message": search.message,
    }
    return StepOutput(
        step=PipelineStep.MARKET_OVERVIEW,
        status=StepStatus.COMPLETED,
        source=search.source,
        confidence=search.confidence,
        message=search.message,
        data=data,
        llm_calls=0,
    )


def _price_stats(prices: list[Decimal]) -> dict[str, Any]:
    """计算价格样本的均值、中位数、极值与总体标准差。"""
    if not prices:
        return {
            "count": 0,
            "average": None,
            "median": None,
            "min": None,
            "max": None,
            "std_dev": None,
        }
    count = Decimal(len(prices))
    mean_raw = sum(prices, Decimal("0")) / count
    variance = sum(((price - mean_raw) ** 2 for price in prices), Decimal("0")) / count
    std_dev = variance.sqrt().quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
    return {
        "count": len(prices),
        "average": float(_quantize2(mean_raw)),
        "median": float(_quantize2(Decimal(str(median(prices))))),
        "min": float(min(prices)),
        "max": float(max(prices)),
        "std_dev": float(std_dev),
    }


def _rating_stats(ratings: list[Decimal]) -> dict[str, Any]:
    """计算评分样本的数量、均值与极值。"""
    if not ratings:
        return {"count": 0, "average": None, "min": None, "max": None}
    average = sum(ratings, Decimal("0")) / Decimal(len(ratings))
    return {
        "count": len(ratings),
        "average": float(_quantize2(average)),
        "min": float(min(ratings)),
        "max": float(max(ratings)),
    }


def _review_stats(reviews: list[int]) -> dict[str, Any]:
    """计算评论数样本的数量、合计、均值、中位数与最大值。"""
    if not reviews:
        return {"count": 0, "total": 0, "average": None, "median": None, "max": None}
    total = sum(reviews)
    average = Decimal(total) / Decimal(len(reviews))
    return {
        "count": len(reviews),
        "total": total,
        "average": float(_quantize2(average)),
        "median": float(Decimal(str(median(reviews)))),
        "max": max(reviews),
    }


def _brand_stats(products: tuple[AmazonProduct, ...]) -> dict[str, Any]:
    """统计品牌数量、CR3 集中度与 Top 品牌份额。"""
    counts: dict[str, int] = {}
    for product in products:
        brand = (product.brand or "").strip()
        if brand:
            counts[brand] = counts.get(brand, 0) + 1
    if not counts:
        return {"brand_count": 0, "brand_concentration": None, "top_brands": []}
    branded_total = sum(counts.values())
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    top3_count = sum(count for _, count in ordered[:3])
    concentration = (Decimal(top3_count) / Decimal(branded_total)).quantize(
        _FOUR_PLACES, rounding=ROUND_HALF_UP
    )
    top_brands = [
        {
            "brand": brand,
            "count": count,
            "share": float(
                (Decimal(count) / Decimal(branded_total)).quantize(
                    _FOUR_PLACES, rounding=ROUND_HALF_UP
                )
            ),
        }
        for brand, count in ordered[:5]
    ]
    return {
        "brand_count": len(counts),
        "brand_concentration": float(concentration),
        "top_brands": top_brands,
    }


def score_listing_quality(
    *,
    title: str,
    bullet_count: int,
    image_count: int,
    has_video: bool,
    has_a_plus: bool,
) -> int:
    """计算 Listing 完整度评分（满分 100）。

    评分档位：标题长度（>=120:20、>=80:15、>=40:10、>0:5）、
    五点数量（>=5:25、>=3:18、>=1:10）、图片数（>=7:25、>=4:18、>=1:10）、
    视频 15、A+ 页面 15。

    Args:
        title: 商品标题。
        bullet_count: 五点描述数量。
        image_count: 图片数量。
        has_video: 是否有视频。
        has_a_plus: 是否有 A+ 页面。

    Returns:
        0~100 的整数得分。
    """
    title_len = len((title or "").strip())
    if title_len >= 120:
        score = 20
    elif title_len >= 80:
        score = 15
    elif title_len >= 40:
        score = 10
    elif title_len > 0:
        score = 5
    else:
        score = 0

    if bullet_count >= 5:
        score += 25
    elif bullet_count >= 3:
        score += 18
    elif bullet_count >= 1:
        score += 10

    if image_count >= 7:
        score += 25
    elif image_count >= 4:
        score += 18
    elif image_count >= 1:
        score += 10

    if has_video:
        score += 15
    if has_a_plus:
        score += 15
    return max(0, min(100, score))


def estimate_monthly_sales(bsr: int | None, review_count: int | None) -> tuple[int | None, str]:
    """估算竞品月销量。

    优先按 BSR 分档估算；无有效 BSR 时按评论数的固定比例估算；
    两者都缺失时返回 (None, "none")。

    Args:
        bsr: 畅销排名，可为 None。
        review_count: 评论数，可为 None。

    Returns:
        (预估月销量, 估算依据 bsr/review_count/none)。
    """
    if bsr is not None and bsr > 0:
        for threshold, sales in _BSR_SALES_TIERS:
            if bsr <= threshold:
                return sales, "bsr"
        return _BSR_SALES_FLOOR, "bsr"
    if review_count is not None:
        estimated = (Decimal(max(0, int(review_count))) * _REVIEW_TO_MONTHLY_SALES).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
        return int(estimated), "review_count"
    return None, "none"


def run_competitor_step(
    amazon: AmazonProductPort, intent_result: IntentResult
) -> StepOutput:
    """执行竞品分析步骤（确定性）。

    Args:
        amazon: Amazon 数据源端口。
        intent_result: 意图识别结果，提供关键词、站点与 product_count 参数。

    Returns:
        StepOutput，data 含竞品列表（价格、评分、评论数、BSR、预估销量、
        Listing 完整度评分）、价格区间、平均评分与样本数量。

    Raises:
        DomainError: product_count 参数非法。
        Exception: Amazon 搜索抛出的异常，由编排层统一降级；单个详情异常按条降级。
    """
    limit = _resolve_product_count(intent_result.additional_params)
    search = amazon.search_products(
        intent_result.keyword, intent_result.marketplace, limit
    )
    return _build_competitor_output(amazon, search)


def _build_competitor_output(
    amazon: AmazonProductPort, search: AmazonSearchResult
) -> StepOutput:
    """根据搜索结果与商品详情生成竞品步骤输出。"""
    available = search.available and len(search.products) > 0
    if not available:
        message = search.message or "搜索数据不可用，已返回空竞品结构（Low 置信度）"
        data: dict[str, Any] = {
            "keyword": search.keyword,
            "marketplace": search.marketplace.value,
            "competitor_count": 0,
            "competitors": [],
            "price_range": {"min": None, "max": None},
            "average_rating": None,
            "source": search.source.value,
            "source_name": search.source_name,
            "fetched_at": search.fetched_at.isoformat(),
            "available": False,
            "message": message,
        }
        return StepOutput(
            step=PipelineStep.COMPETITOR,
            status=StepStatus.COMPLETED,
            source=search.source,
            confidence=Confidence.LOW,
            message=message,
            data=data,
            llm_calls=0,
        )

    competitors: list[dict[str, Any]] = []
    degraded_count = 0
    for product in search.products:
        detail = _safe_fetch_detail(amazon, product, search.marketplace)
        if detail is not None and detail.available:
            competitors.append(_competitor_item(product, detail))
        else:
            degraded_count += 1
            competitors.append(_competitor_item_from_product(product))

    item_prices = [
        Decimal(str(item["price"])) for item in competitors if item["price"] is not None
    ]
    price_range = {
        "min": float(min(item_prices)) if item_prices else None,
        "max": float(max(item_prices)) if item_prices else None,
    }
    item_ratings = [
        Decimal(str(item["rating"])) for item in competitors if item["rating"] is not None
    ]
    average_rating = (
        float(_quantize2(sum(item_ratings, Decimal("0")) / Decimal(len(item_ratings))))
        if item_ratings
        else None
    )

    if degraded_count == 0:
        source = search.source
        confidence = search.confidence
        message = search.message
    else:
        source = DataSource.MIXED
        confidence = Confidence.LOW
        message = f"{degraded_count} 个竞品详情不可用，已使用搜索结果基础字段降级"

    data = {
        "keyword": search.keyword,
        "marketplace": search.marketplace.value,
        "competitor_count": len(competitors),
        "competitors": competitors,
        "price_range": price_range,
        "average_rating": average_rating,
        "source": source.value,
        "source_name": search.source_name,
        "fetched_at": search.fetched_at.isoformat(),
        "available": True,
        "message": message,
    }
    return StepOutput(
        step=PipelineStep.COMPETITOR,
        status=StepStatus.COMPLETED,
        source=source,
        confidence=confidence,
        message=message,
        data=data,
        llm_calls=0,
    )


def _safe_fetch_detail(
    amazon: AmazonProductPort, product: AmazonProduct, marketplace: Marketplace
) -> AmazonProductDetail | None:
    """获取单个商品详情；无 ASIN 或调用异常时返回 None 以按条降级。"""
    if not (product.asin or "").strip():
        return None
    try:
        return amazon.fetch_product_detail(product.asin, marketplace)
    except Exception:
        # 单条详情失败不影响整体竞品步骤，标记为详情不可用由上层说明
        return None


def _competitor_item(
    product: AmazonProduct, detail: AmazonProductDetail
) -> dict[str, Any]:
    """组合搜索结果与商品详情字段，计算 Listing 评分与预估销量。"""
    price = detail.price if detail.price is not None else product.price
    rating = detail.rating if detail.rating is not None else product.rating
    review_count = (
        detail.review_count if detail.review_count is not None else product.review_count
    )
    estimated_sales, basis = estimate_monthly_sales(detail.bsr, review_count)
    quality = score_listing_quality(
        title=detail.title or product.title,
        bullet_count=detail.bullet_count,
        image_count=detail.image_count,
        has_video=detail.has_video,
        has_a_plus=detail.has_a_plus,
    )
    return {
        "asin": detail.asin or product.asin,
        "title": detail.title or product.title,
        "price": float(price) if price is not None else None,
        "rating": float(rating) if rating is not None else None,
        "review_count": review_count,
        "bsr": detail.bsr,
        "estimated_sales": estimated_sales,
        "estimated_sales_basis": basis,
        "brand": detail.brand or product.brand,
        "listing_quality_score": quality,
        "detail_available": True,
        "source": detail.source.value,
    }


def _competitor_item_from_product(product: AmazonProduct) -> dict[str, Any]:
    """详情不可用时仅用搜索结果基础字段构造竞品项。"""
    estimated_sales, basis = estimate_monthly_sales(None, product.review_count)
    return {
        "asin": product.asin,
        "title": product.title,
        "price": float(product.price) if product.price is not None else None,
        "rating": float(product.rating) if product.rating is not None else None,
        "review_count": product.review_count,
        "bsr": None,
        "estimated_sales": estimated_sales,
        "estimated_sales_basis": basis,
        "brand": product.brand,
        "listing_quality_score": None,
        "detail_available": False,
        "source": product.source.value,
    }


_KEYWORD_FALLBACK_SOURCE_NAME = "预设扩展词（兜底）"
_KEYWORD_HEURISTIC_NOTE = "搜索量与建议 CPC 为词数启发式估算，竞争度按词长划分"

# 通用预设扩展词修饰模板；搜索建议不可获取时按 FR-009 兜底并显式标记 fallback
_PRESET_KEYWORD_MODIFIERS: tuple[str, ...] = (
    "",
    "for home",
    "best for home",
    "for home use",
    "for large pets with stand",
    "with filter for home",
    "quiet for bedroom and office",
    "stainless steel for large pets with filter",
    "portable for travel and outdoor",
    "replacement filters and accessories",
    "easy to clean for daily use",
    "with led light for night use",
)


def run_keyword_step(keyword_adapter: KeywordPort, intent_result: IntentResult) -> StepOutput:
    """执行关键词研究步骤（确定性）。

    Args:
        keyword_adapter: 关键词搜索建议端口。
        intent_result: 意图识别结果，提供关键词、站点与 keyword_count 参数。

    Returns:
        StepOutput，data 含关键词列表（搜索量、竞争度、建议 CPC、是否长尾）、
        核心词/长尾词/低竞争词分组、来源与置信度。搜索建议不可获取时使用
        预设扩展词兜底并显式标记 source=fallback。

    Raises:
        DomainError: 关键词为空或 keyword_count 参数非法。
        Exception: 关键词适配器抛出的异常，由编排层统一降级。
    """
    keyword = " ".join((intent_result.keyword or "").split())
    if not keyword:
        raise DomainError("关键词不能为空")
    limit = _resolve_keyword_count(intent_result.additional_params)
    # 至少请求默认数量的建议，便于去重后再截断到用户要求的最大关键词数
    suggestion_result = keyword_adapter.fetch_keyword_suggestions(
        keyword,
        intent_result.marketplace,
        max(limit, DEFAULT_KEYWORD_COUNT),
    )
    return _build_keyword_output(keyword, limit, suggestion_result)


def _resolve_keyword_count(params: dict[str, Any]) -> int:
    """从附加参数读取最大关键词数，未提供时使用默认 20；非法值抛 DomainError。"""
    if "keyword_count" not in params:
        return DEFAULT_KEYWORD_COUNT
    raw = params["keyword_count"]
    if isinstance(raw, bool):
        raise DomainError("参数 keyword_count 必须是正整数")
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise DomainError("参数 keyword_count 必须是正整数") from exc
    if isinstance(raw, float) and not raw.is_integer():
        raise DomainError("参数 keyword_count 必须是正整数")
    if str(raw).strip() != str(value) and not isinstance(raw, int):
        raise DomainError("参数 keyword_count 必须是正整数")
    if value <= 0:
        raise DomainError("参数 keyword_count 必须是正整数")
    return value


def _dedupe_keywords(candidates: list[str], limit: int) -> list[str]:
    """合并空白、大小写不敏感去重并截断到最大关键词数。"""
    seen: set[str] = set()
    result: list[str] = []
    for raw in candidates:
        cleaned = " ".join((raw or "").split())
        if not cleaned:
            continue
        key = cleaned.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(cleaned)
        if len(result) >= limit:
            break
    return result


def _keyword_item(keyword: str, volume: int | None = None) -> dict[str, Any]:
    """计算单个关键词的搜索量（优先真实搜索量）、竞争度、建议 CPC 与长尾标记。"""
    competition = keyword_competition(keyword)
    item: dict[str, Any] = {
        "keyword": keyword,
        "search_volume": volume if volume is not None else estimate_keyword_search_volume(keyword),
        "competition": competition.value,
        # 步骤 data 会以 json.dumps 落库，金额统一转 float 保持 JSON 原生类型
        "suggested_cpc": float(estimate_keyword_cpc(keyword)),
        "is_long_tail": is_long_tail_keyword(keyword),
    }
    if volume is not None:
        item["search_volume_source"] = "okdata"
    return item


def _preset_keywords(keyword: str) -> list[str]:
    """基于种子词生成通用预设扩展词列表。"""
    return [f"{keyword} {modifier}".strip() for modifier in _PRESET_KEYWORD_MODIFIERS]


def _build_keyword_output(
    keyword: str,
    limit: int,
    suggestion_result: KeywordSuggestionResult,
) -> StepOutput:
    """根据搜索建议结果生成关键词研究步骤输出。"""
    use_fallback = (
        not suggestion_result.available or not suggestion_result.suggestions
    )
    if use_fallback:
        keywords = _dedupe_keywords(_preset_keywords(keyword), limit)
        source = DataSource.FALLBACK
        confidence = Confidence.LOW
        source_name = _KEYWORD_FALLBACK_SOURCE_NAME
        reason = (suggestion_result.message or "搜索建议不可获取").strip()
        message = f"搜索建议不可获取，已使用预设扩展词兜底（source=fallback）：{reason}"
    else:
        candidates = [keyword, *suggestion_result.suggestions]
        keywords = _dedupe_keywords(candidates, limit)
        source = suggestion_result.source
        confidence = suggestion_result.confidence
        source_name = suggestion_result.source_name
        base = (
            suggestion_result.message.strip()
            or f"仅基于 {source_name} 搜索建议"
        )
        message = (
            base
            if _KEYWORD_HEURISTIC_NOTE in base
            else f"{base}；{_KEYWORD_HEURISTIC_NOTE}"
        )

    volume_map = dict(suggestion_result.volumes)
    items = [_keyword_item(item, volume_map.get(item)) for item in keywords]
    core_keywords = [item["keyword"] for item in items if not item["is_long_tail"]]
    long_tail_keywords = [item["keyword"] for item in items if item["is_long_tail"]]
    low_competition_keywords = [
        item["keyword"]
        for item in items
        if item["competition"] == KeywordCompetition.LOW.value
    ]
    data: dict[str, Any] = {
        "keyword": keyword,
        "marketplace": suggestion_result.marketplace.value,
        "keyword_count": len(items),
        "keywords": items,
        "core_keywords": core_keywords,
        "long_tail_keywords": long_tail_keywords,
        "low_competition_keywords": low_competition_keywords,
        "source": source.value,
        "confidence": confidence.value,
        "source_name": source_name,
        "fetched_at": suggestion_result.fetched_at.isoformat(),
        "available": True,
        "message": message,
        "keyword_volumes": {kw: vol for kw, vol in suggestion_result.volumes},
    }
    return StepOutput(
        step=PipelineStep.KEYWORD,
        status=StepStatus.COMPLETED,
        source=source,
        confidence=confidence,
        message=message,
        data=data,
        llm_calls=0,
    )


_REVIEW_NO_ASIN_SOURCE_NAME = "评论数据（未指定 ASIN）"
_REVIEW_TOP_POINTS_LIMIT = 5


def run_review_step(
    review_adapter: ReviewPort,
    intent_result: IntentResult,
    outputs: dict[PipelineStep, StepOutput] | None = None,
) -> StepOutput:
    """执行评论分析步骤（确定性）。

    ASIN 来源优先级：附加参数 asins > 已完成竞品步骤的 competitors[].asin >
    单工具意图的关键词（视为单个 ASIN）。基于抓取评论统计评分分布与词典情感，
    提取称赞点/抱怨点并映射改进建议；无评论数据时返回空结构与 Low 置信度。

    Args:
        review_adapter: 评论数据源端口。
        intent_result: 意图识别结果，提供关键词、站点与 asins/max_reviews 参数。
        outputs: 已完成步骤输出，用于复用竞品步骤 ASIN（可选）。

    Returns:
        StepOutput，data 含 asins、reviews、review_count、avg_rating、
        rating_distribution、sentiment_scores、top_praise_points、top_pain_points、
        improvement_suggestions、来源与置信度等。

    Raises:
        DomainError: asins 参数类型非法或 max_reviews 参数非法。
        Exception: 评论适配器抛出的异常，由编排层统一降级。
    """
    params = intent_result.additional_params
    limit = _resolve_review_count(params)
    asins = _resolve_review_asins(params, intent_result, outputs)
    if not asins:
        return _build_review_unavailable_output(
            keyword=intent_result.keyword,
            marketplace=intent_result.marketplace,
            asins=[],
            limit=limit,
            source=DataSource.FALLBACK,
            confidence=Confidence.LOW,
            source_name=_REVIEW_NO_ASIN_SOURCE_NAME,
            fetched_at=datetime.now(UTC),
            message="未提供可分析的 ASIN，且缺少竞品结果，无法获取评论数据",
        )
    result = review_adapter.fetch_reviews(tuple(asins), intent_result.marketplace, limit)
    return _build_review_output(intent_result, limit, asins, result)


def _resolve_review_count(params: dict[str, Any]) -> int:
    """从附加参数读取最大评论数 max_reviews，未提供时使用默认 20；非法抛 DomainError。"""
    if "max_reviews" not in params:
        return DEFAULT_REVIEW_COUNT
    raw = params["max_reviews"]
    if isinstance(raw, bool):
        raise DomainError("参数 max_reviews 必须是正整数")
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise DomainError("参数 max_reviews 必须是正整数") from exc
    if isinstance(raw, float) and not raw.is_integer():
        raise DomainError("参数 max_reviews 必须是正整数")
    if str(raw).strip() != str(value) and not isinstance(raw, int):
        raise DomainError("参数 max_reviews 必须是正整数")
    if value <= 0:
        raise DomainError("参数 max_reviews 必须是正整数")
    return value


def _resolve_review_asins(
    params: dict[str, Any],
    intent_result: IntentResult,
    outputs: dict[PipelineStep, StepOutput] | None,
) -> list[str]:
    """解析评论分析目标 ASIN 列表：参数 > 竞品步骤输出 > 单工具关键词。"""
    if "asins" in params and params["asins"] is not None:
        from_params = _parse_asins_param(params["asins"])
        if from_params:
            return from_params
    if outputs:
        competitor = outputs.get(PipelineStep.COMPETITOR)
        if competitor is not None and competitor.status is StepStatus.COMPLETED:
            competitors = competitor.data.get("competitors") or []
            raw = [
                item.get("asin")
                for item in competitors
                if isinstance(item, dict) and isinstance(item.get("asin"), str)
            ]
            from_competitor = _dedupe_asins(raw)
            if from_competitor:
                return from_competitor
    keyword = " ".join((intent_result.keyword or "").split())
    return [keyword] if keyword else []


def _parse_asins_param(raw: Any) -> list[str]:
    """解析 asins 参数（逗号分隔字符串或字符串列表），去重并跳过空白。"""
    if isinstance(raw, str):
        candidates = raw.split(",")
    elif isinstance(raw, (list, tuple)):
        candidates = []
        for item in raw:
            if not isinstance(item, str):
                raise DomainError("参数 asins 必须是字符串或字符串列表")
            candidates.append(item)
    else:
        raise DomainError("参数 asins 必须是字符串或字符串列表")
    return _dedupe_asins(candidates)


def _dedupe_asins(candidates: Any) -> list[str]:
    """去除空白、大小写不敏感去重并保持首次出现顺序的 ASIN 列表。"""
    seen: set[str] = set()
    result: list[str] = []
    for raw in candidates:
        if not isinstance(raw, str):
            continue
        cleaned = raw.strip()
        if not cleaned:
            continue
        key = cleaned.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(cleaned)
    return result


def _empty_review_data(
    *,
    keyword: str,
    marketplace: Marketplace,
    asins: list[str],
    limit: int,
    source: DataSource,
    confidence: Confidence,
    source_name: str,
    fetched_at: datetime,
    available: bool,
    message: str,
) -> dict[str, Any]:
    """构造评论分析不可用/无数据时的空结构 data。"""
    return {
        "keyword": keyword,
        "marketplace": marketplace.value,
        "asins": list(asins),
        "limit": limit,
        "review_count": 0,
        "reviews": [],
        "avg_rating": None,
        "rating_distribution": {},
        "sentiment_scores": {},
        "top_praise_points": [],
        "top_pain_points": [],
        "improvement_suggestions": [],
        "source": source.value,
        "confidence": confidence.value,
        "source_name": source_name,
        "fetched_at": fetched_at.isoformat(),
        "available": available,
        "message": message,
    }


def _build_review_unavailable_output(
    *,
    keyword: str,
    marketplace: Marketplace,
    asins: list[str],
    limit: int,
    source: DataSource,
    confidence: Confidence,
    source_name: str,
    fetched_at: datetime,
    message: str,
) -> StepOutput:
    """构造评论分析空结构 + Low 置信度输出。"""
    data = _empty_review_data(
        keyword=keyword,
        marketplace=marketplace,
        asins=asins,
        limit=limit,
        source=source,
        confidence=confidence,
        source_name=source_name,
        fetched_at=fetched_at,
        available=False,
        message=message,
    )
    return StepOutput(
        step=PipelineStep.REVIEW,
        status=StepStatus.COMPLETED,
        source=source,
        confidence=confidence,
        message=message,
        data=data,
        llm_calls=0,
    )


def _review_item_dict(review: Any) -> dict[str, Any]:
    """把 ReviewItem 转为步骤 data 中的评论字典。"""
    return {
        "review_id": review.review_id,
        "asin": review.asin,
        "rating": review.rating,
        "title": review.title,
        "body": review.body,
        "reviewed_at": review.reviewed_at,
    }


def _build_review_output(
    intent_result: IntentResult,
    limit: int,
    asins: list[str],
    result: ReviewFetchResult,
) -> StepOutput:
    """根据评论抓取结果生成评级分布、情感分数、要点与改进建议。"""
    if not result.available or not result.reviews:
        reason = (result.message or "评论数据不可获取").strip()
        return _build_review_unavailable_output(
            keyword=intent_result.keyword,
            marketplace=intent_result.marketplace,
            asins=list(result.asins) if result.asins else asins,
            limit=result.limit if result.limit > 0 else limit,
            source=DataSource.FALLBACK,
            confidence=Confidence.LOW,
            source_name=result.source_name,
            fetched_at=result.fetched_at,
            message=reason,
        )

    reviews = list(result.reviews)
    total = Decimal(len(reviews))
    avg_rating = (Decimal(sum(review.rating for review in reviews)) / total).quantize(
        _TWO_PLACES, rounding=ROUND_HALF_UP
    )
    distribution = {str(star): 0 for star in range(1, 6)}
    for review in reviews:
        key = str(review.rating)
        if key in distribution:
            distribution[key] += 1

    sentiment_counts = {"positive": 0, "neutral": 0, "negative": 0}
    for review in reviews:
        label = classify_review_sentiment(f"{review.title} {review.body}")
        sentiment_counts[label] += 1
    sentiment_scores = {
        label: float(
            (Decimal(count) / total).quantize(_FOUR_PLACES, rounding=ROUND_HALF_UP)
        )
        for label, count in sentiment_counts.items()
    }

    praise_points = extract_praise_points(reviews, limit=_REVIEW_TOP_POINTS_LIMIT)
    pain_points = extract_pain_points(reviews, limit=_REVIEW_TOP_POINTS_LIMIT)
    suggestions = map_pain_points_to_suggestions(pain_points)

    message = (result.message or "").strip() or (
        f"仅基于 {result.source_name} 抓取并分析 {len(reviews)} 条评论"
    )
    data: dict[str, Any] = {
        "keyword": intent_result.keyword,
        "marketplace": intent_result.marketplace.value,
        "asins": list(result.asins) if result.asins else asins,
        "limit": result.limit if result.limit > 0 else limit,
        "review_count": len(reviews),
        "reviews": [_review_item_dict(review) for review in reviews],
        "avg_rating": float(avg_rating),
        "rating_distribution": distribution,
        "sentiment_scores": sentiment_scores,
        "top_praise_points": praise_points,
        "top_pain_points": pain_points,
        "improvement_suggestions": suggestions,
        "source": result.source.value,
        "confidence": result.confidence.value,
        "source_name": result.source_name,
        "fetched_at": result.fetched_at.isoformat(),
        "available": True,
        "message": message,
    }
    return StepOutput(
        step=PipelineStep.REVIEW,
        status=StepStatus.COMPLETED,
        source=result.source,
        confidence=result.confidence,
        message=message,
        data=data,
        llm_calls=0,
    )


_CATEGORY_ESTIMATE_NOTE = "BSR 基准线与类目规模为估计值"


def run_category_step(category_adapter: CategoryPort, intent_result: IntentResult) -> StepOutput:
    """执行类目穿透步骤（确定性）。

    未指定类目节点名称时向适配器传空名称，返回可获取的根类目树；指定名称时按
    节点匹配结果下钻到 depth 层。BSR 基准线与类目规模由适配器依据领域规则估算。

    Args:
        category_adapter: 类目数据源端口。
        intent_result: 意图识别结果，提供关键词、站点与 category_name/depth 参数。

    Returns:
        StepOutput，data 含 category_name、depth、node_count、category_tree、
        来源与置信度等；无可用类目数据时返回空树与 Low 置信度。

    Raises:
        DomainError: category_name 或 depth 参数非法。
        Exception: 类目适配器抛出的异常，由编排层统一降级。
    """
    params = intent_result.additional_params
    category_name = _resolve_category_name(params)
    depth = _resolve_category_depth(params)
    result = category_adapter.fetch_category_tree(
        category_name, intent_result.marketplace, depth
    )
    return _build_category_output(intent_result, category_name, depth, result)


def _resolve_category_name(params: dict[str, Any]) -> str:
    """读取并归一化类目节点名称；未提供或 None 视为空字符串。"""
    if "category_name" not in params:
        return ""
    raw = params["category_name"]
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise DomainError("参数 category_name 必须是字符串")
    return " ".join(raw.split())


def _resolve_category_depth(params: dict[str, Any]) -> int:
    """从附加参数读取下钻深度，未提供时默认 2；非法值抛 DomainError。"""
    if "depth" not in params:
        return DEFAULT_CATEGORY_DEPTH
    raw = params["depth"]
    message = f"参数 depth 必须是 1 到 {MAX_CATEGORY_DEPTH} 之间的整数"
    if isinstance(raw, bool):
        raise DomainError(message)
    if isinstance(raw, int):
        value = raw
    elif isinstance(raw, str):
        try:
            value = int(raw)
        except ValueError as exc:
            raise DomainError(message) from exc
        if str(raw).strip() != str(value):
            raise DomainError(message)
    else:
        raise DomainError(message)
    if value < 1 or value > MAX_CATEGORY_DEPTH:
        raise DomainError(message)
    return value


def _category_node_dict(node: CategoryNode) -> dict[str, Any]:
    """将类目节点递归序列化为可落库/展示的字典。"""
    return {
        "name": node.name,
        "node_id": node.node_id,
        "level": node.level,
        "bsr_benchmark": node.bsr_benchmark,
        "market_size_estimate": node.market_size_estimate,
        "children": [_category_node_dict(child) for child in node.children],
    }


def _count_category_nodes(nodes: tuple[CategoryNode, ...]) -> int:
    """统计类目树节点总数（含所有子节点）。"""
    return sum(1 + _count_category_nodes(node.children) for node in nodes)


def _build_category_output(
    intent_result: IntentResult,
    requested_name: str,
    requested_depth: int,
    result: CategoryTreeResult,
) -> StepOutput:
    """根据类目树结果输出嵌套结构；无数据时降级为空树 + Low。"""
    result_name = (result.category_name or "").strip()
    category_name = result_name or requested_name
    depth = result.depth if result.depth > 0 else requested_depth
    if not result.available or not result.tree:
        reason = (result.message or "").strip() or "类目数据不可获取"
        data: dict[str, Any] = {
            "keyword": intent_result.keyword,
            "marketplace": intent_result.marketplace.value,
            "category_name": category_name,
            "depth": depth,
            "node_count": 0,
            "category_tree": [],
            "source": DataSource.FALLBACK.value,
            "confidence": Confidence.LOW.value,
            "source_name": result.source_name,
            "fetched_at": result.fetched_at.isoformat(),
            "available": False,
            "message": reason,
        }
        return StepOutput(
            step=PipelineStep.CATEGORY,
            status=StepStatus.COMPLETED,
            source=DataSource.FALLBACK,
            confidence=Confidence.LOW,
            message=reason,
            data=data,
            llm_calls=0,
        )

    tree = [_category_node_dict(node) for node in result.tree]
    node_count = _count_category_nodes(result.tree)
    message = (result.message or "").strip() or (
        f"仅基于 {result.source_name} 返回类目树 {node_count} 个节点；"
        f"{_CATEGORY_ESTIMATE_NOTE}"
    )
    data = {
        "keyword": intent_result.keyword,
        "marketplace": intent_result.marketplace.value,
        "category_name": category_name,
        "depth": depth,
        "node_count": node_count,
        "category_tree": tree,
        "source": result.source.value,
        "confidence": result.confidence.value,
        "source_name": result.source_name,
        "fetched_at": result.fetched_at.isoformat(),
        "available": True,
        "message": message,
    }
    return StepOutput(
        step=PipelineStep.CATEGORY,
        status=StepStatus.COMPLETED,
        source=result.source,
        confidence=result.confidence,
        message=message,
        data=data,
        llm_calls=0,
    )


_SUPPLIER_PLATFORM_CURRENCIES: dict[SupplierPlatform, str] = {
    SupplierPlatform.ALIBABA_1688: "CNY",
    SupplierPlatform.ALIBABA: "USD",
}


def run_supplier_step(supplier_adapter: SupplierPort, intent_result: IntentResult) -> StepOutput:
    """执行供应商寻源步骤（确定性）。

    默认查询 1688，附加参数 platform 可切换为 Alibaba；按目标价格区间与可接受的
    最小起订量上限筛选，按价格升序输出并统计报价区间。无可用数据或筛选后无匹配
    时返回空结构 + fallback + Low 并说明原因。

    Args:
        supplier_adapter: 供应商数据源端口。
        intent_result: 意图识别结果，提供关键词、站点与供应商相关附加参数。

    Returns:
        StepOutput，data 含 product_name、platform、供应商列表、报价区间、来源等。

    Raises:
        DomainError: 产品名称为空或附加参数非法。
        Exception: 供应商适配器抛出的异常，由编排层统一降级。
    """
    product_name = " ".join((intent_result.keyword or "").split())
    if not product_name:
        raise DomainError("产品名称不能为空")
    params = intent_result.additional_params
    platform = _resolve_supplier_platform(params)
    min_price = _resolve_supplier_price(params, "min_price")
    max_price = _resolve_supplier_price(params, "max_price")
    if min_price is not None and max_price is not None and min_price > max_price:
        raise DomainError("参数 min_price 不能高于 max_price")
    min_order_quantity = _resolve_supplier_min_order(params)
    limit = _resolve_supplier_count(params)

    result = supplier_adapter.search_suppliers(
        product_name,
        platform,
        min_price,
        max_price,
        min_order_quantity,
        limit,
    )
    return _build_supplier_output(
        intent_result,
        product_name,
        min_price,
        max_price,
        min_order_quantity,
        limit,
        result,
    )


def _resolve_supplier_platform(params: dict[str, Any]) -> SupplierPlatform:
    """读取供应商平台参数，缺省或 None 时默认 1688；非法值抛 DomainError。"""
    if "platform" not in params or params["platform"] is None:
        return SupplierPlatform.ALIBABA_1688
    return normalize_supplier_platform(params["platform"])


def _resolve_supplier_price(params: dict[str, Any], key: str) -> Decimal | None:
    """读取可选的非负价格边界参数；缺省或 None 返回 None，非法值抛 DomainError。"""
    if key not in params or params[key] is None:
        return None
    value = _to_decimal(key, params[key])
    if value < 0:
        raise DomainError(f"参数 {key} 不能为负数")
    return value


def _parse_positive_int(key: str, raw: Any) -> int:
    """解析正整数参数（拒绝布尔、非整数浮点与非数字字符串）；非法抛 DomainError。"""
    message = f"参数 {key} 必须是正整数"
    if isinstance(raw, bool):
        raise DomainError(message)
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise DomainError(message) from exc
    if isinstance(raw, float) and not raw.is_integer():
        raise DomainError(message)
    if not isinstance(raw, int) and str(raw).strip() != str(value):
        raise DomainError(message)
    if value <= 0:
        raise DomainError(message)
    return value


def _resolve_supplier_min_order(params: dict[str, Any]) -> int | None:
    """读取可选的最小起订量上限参数；缺省或 None 返回 None，非法值抛 DomainError。"""
    if "min_order_quantity" not in params or params["min_order_quantity"] is None:
        return None
    return _parse_positive_int("min_order_quantity", params["min_order_quantity"])


def _resolve_supplier_count(params: dict[str, Any]) -> int:
    """读取供应商数量上限，缺省或 None 时使用默认 10；非法值抛 DomainError。"""
    if "supplier_count" not in params or params["supplier_count"] is None:
        return DEFAULT_SUPPLIER_COUNT
    return _parse_positive_int("supplier_count", params["supplier_count"])


def _supplier_currency(platform: SupplierPlatform) -> str:
    """根据供应商平台返回默认币种。"""
    return _SUPPLIER_PLATFORM_CURRENCIES.get(platform, "CNY")


def _with_supplier_lead_note(message: str) -> str:
    """确保供应商说明包含“搜索结果为线索”的提示且不重复追加。"""
    if SUPPLIER_LEAD_NOTE in message:
        return message
    return f"{message}；{SUPPLIER_LEAD_NOTE}"


def _supplier_item_dict(item: SupplierItem) -> dict[str, Any]:
    """将供应商条目序列化为可落库/展示的字典（金额转 float）。"""
    return {
        "name": item.name,
        "platform": item.platform.value,
        "price": float(item.price) if item.price is not None else None,
        "min_order_quantity": item.min_order_quantity,
        "shop_rating": item.shop_rating,
        "revenue": item.revenue,
        "contact": item.contact,
        "url": item.url,
        "currency": item.currency,
    }


def _build_supplier_output(
    intent_result: IntentResult,
    product_name: str,
    min_price: Decimal | None,
    max_price: Decimal | None,
    min_order_quantity: int | None,
    limit: int,
    result: SupplierSearchResult,
) -> StepOutput:
    """筛选并输出供应商列表与报价区间；无数据或筛选后为空时降级为 Low。"""
    platform = result.platform
    if not result.available or not result.suppliers:
        reason = (result.message or "").strip() or "供应商数据不可获取"
        return _supplier_fallback_output(
            intent_result,
            product_name,
            platform,
            min_price,
            max_price,
            min_order_quantity,
            limit,
            result,
            reason,
        )

    selected = select_suppliers(
        result.suppliers,
        min_price=min_price,
        max_price=max_price,
        min_order_quantity=min_order_quantity,
        limit=limit,
    )
    if not selected:
        reason = f"筛选后无匹配供应商（{result.source_name}）"
        return _supplier_fallback_output(
            intent_result,
            product_name,
            platform,
            min_price,
            max_price,
            min_order_quantity,
            limit,
            result,
            reason,
        )

    low, high = supplier_price_range(selected)
    currency = selected[0].currency or _supplier_currency(platform)
    base_message = (result.message or "").strip() or (
        f"仅基于 {result.source_name} 解析到 {len(selected)} 家供应商（按价格升序）"
    )
    message = _with_supplier_lead_note(base_message)
    data: dict[str, Any] = {
        "keyword": product_name,
        "marketplace": intent_result.marketplace.value,
        "product_name": product_name,
        "platform": platform.value,
        "min_price": float(min_price) if min_price is not None else None,
        "max_price": float(max_price) if max_price is not None else None,
        "min_order_quantity": min_order_quantity,
        "limit": limit,
        "supplier_count": len(selected),
        "suppliers": [_supplier_item_dict(item) for item in selected],
        "price_range": {
            "min": float(low) if low is not None else None,
            "max": float(high) if high is not None else None,
        },
        "currency": currency,
        "source": result.source.value,
        "confidence": result.confidence.value,
        "source_name": result.source_name,
        "fetched_at": result.fetched_at.isoformat(),
        "available": True,
        "message": message,
    }
    return StepOutput(
        step=PipelineStep.SUPPLIER,
        status=StepStatus.COMPLETED,
        source=result.source,
        confidence=result.confidence,
        message=message,
        data=data,
        llm_calls=0,
    )


def _supplier_fallback_output(
    intent_result: IntentResult,
    product_name: str,
    platform: SupplierPlatform,
    min_price: Decimal | None,
    max_price: Decimal | None,
    min_order_quantity: int | None,
    limit: int,
    result: SupplierSearchResult,
    reason: str,
) -> StepOutput:
    """构造供应商寻源的空结构降级输出（fallback + Low）。"""
    data: dict[str, Any] = {
        "keyword": product_name,
        "marketplace": intent_result.marketplace.value,
        "product_name": product_name,
        "platform": platform.value,
        "min_price": float(min_price) if min_price is not None else None,
        "max_price": float(max_price) if max_price is not None else None,
        "min_order_quantity": min_order_quantity,
        "limit": limit,
        "supplier_count": 0,
        "suppliers": [],
        "price_range": {"min": None, "max": None},
        "currency": _supplier_currency(platform),
        "source": DataSource.FALLBACK.value,
        "confidence": Confidence.LOW.value,
        "source_name": result.source_name,
        "fetched_at": result.fetched_at.isoformat(),
        "available": False,
        "message": reason,
    }
    return StepOutput(
        step=PipelineStep.SUPPLIER,
        status=StepStatus.COMPLETED,
        source=DataSource.FALLBACK,
        confidence=Confidence.LOW,
        message=reason,
        data=data,
        llm_calls=0,
    )


# 综合评分分档阈值（第 20 轮已确认口径）
_MARKET_DEMAND_TIERS: tuple[tuple[Decimal, Decimal], ...] = (
    (Decimal("500"), Decimal("90")),
    (Decimal("200"), Decimal("75")),
    (Decimal("50"), Decimal("60")),
)
_TREND_UP_SCORE = Decimal("85")
_TREND_UP_STRONG_SCORE = Decimal("95")
_TREND_UP_STRONG_GROWTH = Decimal("0.3")
_TREND_STABLE_SCORE = Decimal("60")
_TREND_DOWN_SCORE = Decimal("20")
_COMPETITION_LOW_CR3 = Decimal("0.4")
_COMPETITION_MID_CR3 = Decimal("0.6")
_COMPETITION_MIN_BRANDS = 5
_PROFIT_STRONG_MARGIN = Decimal("0.35")
_PROFIT_TARGET_MARGIN = Decimal("0.25")
_PROFIT_LOW_MARGIN = Decimal("0.15")


def run_score_step(
    outputs: dict[PipelineStep, StepOutput], intent_result: IntentResult
) -> StepOutput:
    """执行综合评分步骤（确定性，按已确认分档口径计算五维得分）。

    市场需求按样本平均评论数分档；趋势按方向与增长率分档；
    竞争按 CR3 品牌集中度分档；盈利按利润率分档；
    供应链按可用供应商数量分档（>=5→90、3-4→75、1-2→60），
    无数据或 0 家记 0 分并标记缺失维度。

    Args:
        outputs: 已完成步骤的输出快照，用于提取前置分析结论。
        intent_result: 意图识别结果。

    Returns:
        StepOutput，data 含 overall_score、score_breakdown、weights、grade、
        recommendation、advice、missing_dimensions。
    """
    market_data = _available_data(outputs, PipelineStep.MARKET_OVERVIEW)
    trend_data = _available_data(outputs, PipelineStep.TREND)
    competitor_data = _available_data(outputs, PipelineStep.COMPETITOR)
    profit_data = _available_profit_data(outputs)
    supply_data = _available_data(outputs, PipelineStep.SUPPLIER)

    missing: list[ScoreDimension] = []
    market_demand = _score_market_demand(market_data)
    if "review_stats" not in market_data or (
        market_data.get("review_stats") or {}
    ).get("average") is None:
        missing.append(ScoreDimension.MARKET_DEMAND)
    trend_score = _score_trend(trend_data)
    if not trend_data:
        missing.append(ScoreDimension.TREND)
    competition_concentration, competition_brand_count = _competition_inputs(
        market_data, competitor_data
    )
    competition = _score_competition_values(
        competition_concentration, competition_brand_count
    )
    if competition_concentration is None:
        missing.append(ScoreDimension.COMPETITION)
    profit = _score_profit(profit_data)
    if not profit_data:
        missing.append(ScoreDimension.PROFIT)
    # 供应链按可用供应商数量分档；无数据或 0 家记 0 分并标记缺失
    supply_count = _resolve_supply_count(supply_data)
    supply_chain = score_supply_chain(supply_count)
    if supply_count is None or supply_count <= 0:
        missing.append(ScoreDimension.SUPPLY_CHAIN)

    score_result = score_product(
        ScoreDimensions(
            market_demand=market_demand,
            trend=trend_score,
            competition=competition,
            profit=profit,
            supply_chain=supply_chain,
        )
    )
    has_any_data = bool(market_data or trend_data or profit_data or supply_data)
    source = DataSource.MIXED if has_any_data else DataSource.FALLBACK
    confidence = Confidence.LOW if missing else Confidence.HIGH
    message = (
        f"部分维度缺少数据：{', '.join(dim.value for dim in missing)}"
        if missing
        else ""
    )
    data: dict[str, Any] = {
        "keyword": intent_result.keyword,
        "marketplace": intent_result.marketplace.value,
        "overall_score": float(score_result.overall_score),
        "score_breakdown": {
            dimension.value: float(value)
            for dimension, value in score_result.breakdown.items()
        },
        "weights": {
            dimension.value: float(weight)
            for dimension, weight in score_result.weights.items()
        },
        "grade": score_result.grade.value,
        "recommendation": score_result.recommendation.value,
        "advice": score_result.advice,
        "missing_dimensions": [dim.value for dim in missing],
        "source": source.value,
        "available": has_any_data,
        "message": message,
    }
    return StepOutput(
        step=PipelineStep.SCORE,
        status=StepStatus.COMPLETED,
        source=source,
        confidence=confidence,
        message=message,
        data=data,
        llm_calls=0,
    )


def _available_data(
    outputs: dict[PipelineStep, StepOutput], step: PipelineStep
) -> dict[str, Any]:
    """取步骤输出中标记为可用的 data；步骤缺失、失败或不可用时返回空字典。"""
    output = outputs.get(step)
    if output is None or output.status is not StepStatus.COMPLETED:
        return {}
    if not output.data.get("available", False):
        return {}
    return output.data


def _available_profit_data(
    outputs: dict[PipelineStep, StepOutput],
) -> dict[str, Any]:
    """取利润步骤成功完成后的 data；失败或缺失时返回空字典。"""
    output = outputs.get(PipelineStep.PROFIT)
    if output is None or output.status is not StepStatus.COMPLETED:
        return {}
    if "profit_margin_rate" not in output.data:
        return {}
    return output.data


def _resolve_supply_count(supply_data: dict[str, Any]) -> int | None:
    """从供应商步骤 data 解析可用供应商数量；无数据返回 None。

    优先读取 supplier_count 整数；缺失时按 suppliers 列表长度回退。
    """
    if not supply_data:
        return None
    raw = supply_data.get("supplier_count")
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    suppliers = supply_data.get("suppliers")
    if isinstance(suppliers, list):
        return len(suppliers)
    return None


def _score_market_demand(market_data: dict[str, Any]) -> Decimal:
    """市场需求得分：按样本平均评论数分档。"""
    review_stats = market_data.get("review_stats") or {}
    average = review_stats.get("average")
    if average is None:
        return Decimal("0")
    value = Decimal(str(average))
    for threshold, score in _MARKET_DEMAND_TIERS:
        if value >= threshold:
            return score
    return Decimal("40") if value > 0 else Decimal("0")


def _score_trend(trend_data: dict[str, Any]) -> Decimal:
    """趋势得分：上升按增长率分档，稳定 60，下行 20，不可用 0。"""
    if not trend_data:
        return Decimal("0")
    direction = trend_data.get("direction")
    if direction == "up":
        growth = Decimal(str(trend_data.get("growth_rate") or 0))
        if growth >= _TREND_UP_STRONG_GROWTH:
            return _TREND_UP_STRONG_SCORE
        return _TREND_UP_SCORE
    if direction == "stable":
        return _TREND_STABLE_SCORE
    if direction == "down":
        return _TREND_DOWN_SCORE
    return Decimal("0")


def _competition_inputs(
    market_data: dict[str, Any], competitor_data: dict[str, Any]
) -> tuple[Any, int]:
    """取竞争评分的 CR3 与品牌数：优先市场概览，缺失时用竞品步骤的品牌样本兜底。"""
    concentration = market_data.get("brand_concentration")
    brand_count = int(market_data.get("brand_count") or 0)
    if concentration is not None:
        return concentration, brand_count
    fallback_concentration, fallback_count = _competitor_brand_stats(competitor_data)
    if fallback_concentration is not None:
        return fallback_concentration, fallback_count
    return None, 0


def _competitor_brand_stats(
    competitor_data: dict[str, Any],
) -> tuple[Any, int]:
    """从竞品步骤的品牌列表计算 CR3 与品牌数；无有效品牌返回 (None, 0)。"""
    competitors = competitor_data.get("competitors")
    if not isinstance(competitors, list):
        return None, 0
    counts: dict[str, int] = {}
    for item in competitors:
        if not isinstance(item, dict):
            continue
        brand = str(item.get("brand") or "").strip()
        if brand:
            counts[brand] = counts.get(brand, 0) + 1
    if not counts:
        return None, 0
    total = sum(counts.values())
    top3 = sum(count for _, count in sorted(counts.items(), key=lambda x: (-x[1], x[0]))[:3])
    concentration = (Decimal(top3) / Decimal(total)).quantize(
        _FOUR_PLACES, rounding=ROUND_HALF_UP
    )
    return float(concentration), len(counts)


def _score_competition_values(concentration: Any, brand_count: int) -> Decimal:
    """按 CR3 与品牌数分档计算竞争得分；缺失返回 0。"""
    if concentration is None:
        return Decimal("0")
    cr3 = Decimal(str(concentration))
    if cr3 < _COMPETITION_LOW_CR3 and brand_count >= _COMPETITION_MIN_BRANDS:
        return Decimal("85")
    if cr3 < _COMPETITION_MID_CR3:
        return Decimal("65")
    return Decimal("40")


def _score_competition(market_data: dict[str, Any]) -> Decimal:
    """竞争得分（仅市场概览口径），无数据 0。"""
    return _score_competition_values(
        market_data.get("brand_concentration"),
        int(market_data.get("brand_count") or 0),
    )


def _score_profit(profit_data: dict[str, Any]) -> Decimal:
    """盈利得分：按利润率分档，无数据 0。"""
    margin = profit_data.get("profit_margin_rate")
    if margin is None:
        return Decimal("0")
    value = Decimal(str(margin))
    if value >= _PROFIT_STRONG_MARGIN:
        return Decimal("95")
    if value >= _PROFIT_TARGET_MARGIN:
        return Decimal("80")
    if value >= _PROFIT_LOW_MARGIN:
        return Decimal("50")
    return Decimal("20")
