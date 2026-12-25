"""选品调研领域层单元测试：意图/站点、9 步 Pipeline 状态机、趋势与利润规则、评分与 RBAC。"""

from decimal import Decimal

import pytest

from contexts.product_research.domain.models import (
    DEFAULT_COST_PRICE,
    DEFAULT_MARKETPLACE,
    DEFAULT_SELLING_PRICE,
    DEFAULT_TARGET_MARGIN,
    PIPELINE_ORDER,
    Confidence,
    DataSource,
    Grade,
    Intent,
    Marketplace,
    Permission,
    PipelineState,
    PipelineStep,
    ProfitInput,
    Recommendation,
    Role,
    RunStatus,
    ScoreDimension,
    ScoreDimensions,
    SizeTier,
    StepStatus,
    StopReason,
    TrendDirection,
)
from contexts.product_research.domain.rules import (
    build_intent_result,
    calculate_profit,
    check_permission,
    complete_step,
    create_pipeline_state,
    ensure_permission,
    evaluate_trend,
    fail_step,
    normalize_intent,
    plan_for_intent,
    profit_stop_reason,
    score_product,
    start_step,
    stop_pipeline,
    trend_stop_reason,
)


def test_pipeline_order_is_fixed_nine_steps() -> None:
    assert [step.value for step in PIPELINE_ORDER] == [
        "market_overview",
        "trend",
        "category",
        "competitor",
        "review",
        "keyword",
        "profit",
        "supplier",
        "score",
    ]


def test_all_eleven_intents_exist() -> None:
    assert {intent.value for intent in Intent} == {
        "full_pipeline",
        "market_overview",
        "trend",
        "category",
        "competitor",
        "review",
        "keyword",
        "profit",
        "supplier",
        "score",
        "qna",
    }


def test_default_business_values() -> None:
    assert DEFAULT_MARKETPLACE is Marketplace.US
    assert DEFAULT_SELLING_PRICE == Decimal("29.99")
    assert DEFAULT_COST_PRICE == Decimal("8.50")
    assert DEFAULT_TARGET_MARGIN == Decimal("0.25")


def test_plan_for_full_pipeline_returns_all_steps_in_order() -> None:
    assert plan_for_intent(Intent.FULL_PIPELINE) == list(PIPELINE_ORDER)


@pytest.mark.parametrize(
    ("intent", "expected"),
    [
        (Intent.MARKET_OVERVIEW, PipelineStep.MARKET_OVERVIEW),
        (Intent.TREND, PipelineStep.TREND),
        (Intent.CATEGORY, PipelineStep.CATEGORY),
        (Intent.COMPETITOR, PipelineStep.COMPETITOR),
        (Intent.REVIEW, PipelineStep.REVIEW),
        (Intent.KEYWORD, PipelineStep.KEYWORD),
        (Intent.PROFIT, PipelineStep.PROFIT),
        (Intent.SUPPLIER, PipelineStep.SUPPLIER),
        (Intent.SCORE, PipelineStep.SCORE),
    ],
)
def test_single_tool_intent_maps_to_one_step(intent: Intent, expected: PipelineStep) -> None:
    assert plan_for_intent(intent) == [expected]


def test_qna_intent_has_no_pipeline_steps() -> None:
    assert plan_for_intent(Intent.QNA) == []


def test_normalize_intent_falls_back_to_qna_on_unknown_or_blank() -> None:
    assert normalize_intent("trend") is Intent.TREND
    assert normalize_intent(Intent.PROFIT) is Intent.PROFIT
    assert normalize_intent("unknown_intent") is Intent.QNA
    assert normalize_intent("") is Intent.QNA
    assert normalize_intent(None) is Intent.QNA


def test_build_intent_result_fills_keyword_and_default_marketplace() -> None:
    result = build_intent_result("宠物饮水机美国站怎么样", intent="full_pipeline")

    assert result.intent is Intent.FULL_PIPELINE
    assert result.keyword == "宠物饮水机美国站怎么样"
    assert result.marketplace is Marketplace.US
    assert result.additional_params == {}


def test_build_intent_result_normalizes_marketplace_and_params() -> None:
    result = build_intent_result(
        "dog water fountain",
        intent="trend",
        keyword="  dog water fountain ",
        marketplace="uk",
        additional_params={"months": 12},
    )

    assert result.keyword == "dog water fountain"
    assert result.marketplace is Marketplace.UK
    assert result.additional_params == {"months": 12}


def test_build_intent_result_rejects_blank_query_and_unsupported_marketplace() -> None:
    with pytest.raises(ValueError):
        build_intent_result("   ")
    with pytest.raises(ValueError):
        build_intent_result("dog fountain", marketplace="FR")


def test_supported_marketplaces() -> None:
    assert {m.value for m in Marketplace} == {"US", "UK", "DE", "JP", "CA"}


def test_evaluate_trend_up_when_second_half_mean_exceeds_1_1() -> None:
    result = evaluate_trend([10, 10, 15, 15])

    assert result.direction is TrendDirection.UP
    assert result.available is True
    assert result.growth_rate == Decimal("0.5")
    assert result.confidence is Confidence.MEDIUM


def test_evaluate_trend_down_when_second_half_mean_below_0_9() -> None:
    result = evaluate_trend([10, 10, 5, 5])

    assert result.direction is TrendDirection.DOWN
    assert result.growth_rate == Decimal("-0.5")
    assert trend_stop_reason(result) is StopReason.TREND_DOWN


def test_evaluate_trend_stable_between_thresholds_and_boundaries() -> None:
    # 1.1 与 0.9 边界不属于上行/下行（严格大于/小于才触发）。
    assert evaluate_trend([10, 10, 11, 11]).direction is TrendDirection.STABLE
    assert evaluate_trend([10, 10, 9, 9]).direction is TrendDirection.STABLE
    assert trend_stop_reason(evaluate_trend([10, 10, 11, 11])) is None


def test_evaluate_trend_unavailable_returns_stable_low_and_no_stop() -> None:
    for points in (None, [], [10]):
        result = evaluate_trend(points, available=False)
        assert result.direction is TrendDirection.STABLE
        assert result.confidence is Confidence.LOW
        assert result.available is False
        assert result.growth_rate == Decimal("0")
        assert trend_stop_reason(result) is None


def test_evaluate_trend_zero_baseline_returns_stable_low() -> None:
    result = evaluate_trend([0, 0, 5, 5])

    assert result.direction is TrendDirection.STABLE
    assert result.confidence is Confidence.LOW
    assert result.available is False


def test_evaluate_trend_confidence_by_sample_size() -> None:
    long_series = [Decimal("10")] * 4 + [Decimal("12")] * 4
    short_series = [Decimal("10"), Decimal("12")]

    assert evaluate_trend(long_series).confidence is Confidence.HIGH
    assert evaluate_trend(short_series).confidence is Confidence.LOW


def test_calculate_profit_returns_breakdown_for_default_inputs() -> None:
    breakdown = calculate_profit(ProfitInput())

    # 佣金 29.99 * 15% = 4.4985；FBA 小号标准 1 lb = 3.06 + 0.16 * 1 = 3.22；
    # 关税 8.50 * 5% = 0.425；总费用 = 4.4985 + 3.22 + 0.50 + 2.00 + 0.425 = 10.6435。
    assert breakdown.referral_fee == Decimal("4.4985")
    assert breakdown.fba_fulfillment == Decimal("3.22")
    assert breakdown.import_duty == Decimal("0.425")
    assert breakdown.total_fees == Decimal("10.6435")
    # 净利润 = 29.99 - 8.50 - 10.6435 = 10.8465；利润率 = 10.8465 / 29.99 ≈ 36.17%。
    assert breakdown.net_profit == Decimal("10.8465")
    assert breakdown.profit_margin_rate == Decimal("0.3617")
    assert breakdown.profit_margin_percent == Decimal("36.17")
    assert breakdown.meets_target is True
    assert profit_stop_reason(breakdown) is None


def test_calculate_profit_minimum_referral_fee() -> None:
    breakdown = calculate_profit(
        ProfitInput(
            selling_price=Decimal("1.00"),
            cost_price=Decimal("0.20"),
            storage_fee=Decimal("0"),
            shipping_cost=Decimal("0"),
            duty_rate=Decimal("0"),
        )
    )

    # 15% 为 0.15，低于最低佣金 0.30。
    assert breakdown.referral_fee == Decimal("0.30")


def test_calculate_profit_uses_fba_tier_fee() -> None:
    small = calculate_profit(ProfitInput(size_tier=SizeTier.SMALL_STANDARD, weight_lb=Decimal("1")))
    large = calculate_profit(ProfitInput(size_tier=SizeTier.LARGE_STANDARD, weight_lb=Decimal("1")))
    oversize = calculate_profit(ProfitInput(size_tier=SizeTier.OVERSIZE, weight_lb=Decimal("1")))

    assert small.fba_fulfillment < large.fba_fulfillment < oversize.fba_fulfillment


def test_calculate_profit_below_target_triggers_stop_and_equal_does_not() -> None:
    target = Decimal("0.25")
    below = calculate_profit(
        ProfitInput(selling_price=Decimal("20"), cost_price=Decimal("15")), target
    )
    assert below.profit_margin_rate < target
    assert below.meets_target is False
    assert profit_stop_reason(below) is StopReason.PROFIT_BELOW_TARGET

    # 构造利润率恰好等于目标的输入：售价 100，成本 56.78，佣金 15，FBA 3.22，其他 0
    # => 净利润 25.00，利润率 0.25。
    exact = calculate_profit(
        ProfitInput(
            selling_price=Decimal("100"),
            cost_price=Decimal("56.78"),
            weight_lb=Decimal("1"),
            size_tier=SizeTier.SMALL_STANDARD,
            storage_fee=Decimal("0"),
            shipping_cost=Decimal("0"),
            duty_rate=Decimal("0"),
        ),
        target,
    )
    assert exact.profit_margin_rate == target
    assert exact.meets_target is True
    assert profit_stop_reason(exact) is None


def test_calculate_profit_rejects_invalid_values() -> None:
    with pytest.raises(ValueError):
        calculate_profit(ProfitInput(selling_price=Decimal("0")))
    with pytest.raises(ValueError):
        calculate_profit(ProfitInput(cost_price=Decimal("-1")))
    with pytest.raises(ValueError):
        calculate_profit(ProfitInput(storage_fee=Decimal("-0.1")))
    with pytest.raises(ValueError):
        calculate_profit(ProfitInput(weight_lb=Decimal("-1")))
    with pytest.raises(ValueError):
        calculate_profit(ProfitInput(), target_margin=Decimal("1.5"))


def test_score_product_uses_fixed_weights_and_thresholds() -> None:
    result = score_product(
        ScoreDimensions(
            market_demand=Decimal("80"),
            trend=Decimal("80"),
            competition=Decimal("80"),
            profit=Decimal("80"),
            supply_chain=Decimal("80"),
        )
    )

    assert result.overall_score == Decimal("80.00")
    assert result.grade is Grade.A
    assert result.recommendation is Recommendation.GO
    assert result.weights == {
        ScoreDimension.MARKET_DEMAND: Decimal("0.30"),
        ScoreDimension.TREND: Decimal("0.15"),
        ScoreDimension.COMPETITION: Decimal("0.25"),
        ScoreDimension.PROFIT: Decimal("0.20"),
        ScoreDimension.SUPPLY_CHAIN: Decimal("0.10"),
    }
    assert sum(result.weights.values()) == Decimal("1.00")
    assert result.breakdown[ScoreDimension.MARKET_DEMAND] == Decimal("80")


@pytest.mark.parametrize(
    ("scores", "expected_score", "expected_grade", "expected_recommendation"),
    [
        ((100, 100, 100, 100, 100), Decimal("100.00"), Grade.A, Recommendation.GO),
        ((80, 80, 80, 80, 80), Decimal("80.00"), Grade.A, Recommendation.GO),
        ((79, 79, 79, 79, 79), Decimal("79.00"), Grade.B, Recommendation.GO),
        ((65, 65, 65, 65, 65), Decimal("65.00"), Grade.B, Recommendation.GO),
        ((64, 64, 64, 64, 64), Decimal("64.00"), Grade.C, Recommendation.CAUTION),
        ((50, 50, 50, 50, 50), Decimal("50.00"), Grade.C, Recommendation.CAUTION),
        ((49, 49, 49, 49, 49), Decimal("49.00"), Grade.D, Recommendation.ABANDON),
        ((0, 0, 0, 0, 0), Decimal("0.00"), Grade.D, Recommendation.ABANDON),
    ],
)
def test_score_grade_and_recommendation_thresholds(
    scores: tuple[int, int, int, int, int],
    expected_score: Decimal,
    expected_grade: Grade,
    expected_recommendation: Recommendation,
) -> None:
    result = score_product(ScoreDimensions(*[Decimal(value) for value in scores]))

    assert result.overall_score == expected_score
    assert result.grade is expected_grade
    assert result.recommendation is expected_recommendation
    assert result.advice


def test_score_product_weighted_calculation_and_validation() -> None:
    result = score_product(
        ScoreDimensions(
            market_demand=Decimal("60"),
            trend=Decimal("70"),
            competition=Decimal("80"),
            profit=Decimal("90"),
            supply_chain=Decimal("100"),
        )
    )
    # 60*0.3 + 70*0.15 + 80*0.25 + 90*0.2 + 100*0.1 = 18 + 10.5 + 20 + 18 + 10 = 76.50
    assert result.overall_score == Decimal("76.50")
    assert result.grade is Grade.B

    with pytest.raises(ValueError):
        score_product(
            ScoreDimensions(
                market_demand=Decimal("101"),
                trend=Decimal("50"),
                competition=Decimal("50"),
                profit=Decimal("50"),
                supply_chain=Decimal("50"),
            )
        )
    with pytest.raises(ValueError):
        score_product(
            ScoreDimensions(
                market_demand=Decimal("-1"),
                trend=Decimal("50"),
                competition=Decimal("50"),
                profit=Decimal("50"),
                supply_chain=Decimal("50"),
            )
        )


def test_pipeline_state_machine_runs_steps_in_order() -> None:
    state = create_pipeline_state()
    assert [item.step for item in state.steps] == list(PIPELINE_ORDER)
    assert all(item.status is StepStatus.PENDING for item in state.steps)
    assert state.status is RunStatus.RUNNING

    first = start_step(state, PipelineStep.MARKET_OVERVIEW)
    assert first.status is StepStatus.RUNNING
    complete_step(
        state,
        PipelineStep.MARKET_OVERVIEW,
        source=DataSource.LIVE,
        confidence=Confidence.HIGH,
    )
    assert state.steps[0].status is StepStatus.COMPLETED
    assert state.steps[0].source is DataSource.LIVE

    with pytest.raises(ValueError):
        start_step(state, PipelineStep.CATEGORY)  # 不能跳步


def test_pipeline_failure_marks_step_failed_and_continues() -> None:
    state = create_pipeline_state()
    start_step(state, PipelineStep.MARKET_OVERVIEW)
    fail_step(state, PipelineStep.MARKET_OVERVIEW, "search returned 503")

    assert state.steps[0].status is StepStatus.FAILED
    assert state.steps[0].message == "search returned 503"
    assert state.status is RunStatus.RUNNING
    next_step = start_step(state, PipelineStep.TREND)
    assert next_step.status is StepStatus.RUNNING


def test_pipeline_stop_marks_pending_steps_skipped() -> None:
    state = create_pipeline_state()
    start_step(state, PipelineStep.MARKET_OVERVIEW)
    complete_step(state, PipelineStep.MARKET_OVERVIEW)
    start_step(state, PipelineStep.TREND)
    complete_step(state, PipelineStep.TREND)
    stop_pipeline(state, StopReason.TREND_DOWN)

    assert state.status is RunStatus.STOPPED
    assert state.stop_reason is StopReason.TREND_DOWN
    assert state.steps[1].status is StepStatus.COMPLETED
    assert all(item.status is StepStatus.SKIPPED for item in state.steps[2:])
    with pytest.raises(ValueError):
        start_step(state, PipelineStep.CATEGORY)


def test_pipeline_completes_when_last_step_finished() -> None:
    state = create_pipeline_state()
    for step in PIPELINE_ORDER[:-1]:
        start_step(state, step)
        complete_step(state, step)
    assert state.status is RunStatus.RUNNING
    start_step(state, PIPELINE_ORDER[-1])
    complete_step(state, PIPELINE_ORDER[-1])

    assert state.status is RunStatus.COMPLETED
    assert state.stop_reason is None


def test_pipeline_state_is_exported() -> None:
    state: PipelineState = create_pipeline_state()
    assert len(state.steps) == 9


def test_rbac_mapping_for_product_research() -> None:
    for role in (Role.PLANNER, Role.BUYER, Role.VIEWER):
        assert check_permission(role, Permission.READ) is True
        ensure_permission(role, Permission.READ)
    for role in (Role.PLANNER, Role.BUYER):
        assert check_permission(role, Permission.RUN) is True
        ensure_permission(role, Permission.RUN)
    assert check_permission(Role.VIEWER, Permission.RUN) is False
    with pytest.raises(PermissionError):
        ensure_permission(Role.VIEWER, Permission.RUN)
    assert check_permission(Role.PLANNER, Permission.MANAGE_CACHE) is True
    assert check_permission(Role.BUYER, Permission.MANAGE_CACHE) is False
    with pytest.raises(PermissionError):
        ensure_permission(Role.BUYER, Permission.MANAGE_CACHE)
    # finance：利润与对账专属角色，选品调研模块无任何权限
    for permission in Permission:
        assert check_permission(Role.FINANCE, permission) is False
        with pytest.raises(PermissionError):
            ensure_permission(Role.FINANCE, permission)
