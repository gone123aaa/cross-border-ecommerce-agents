"""选品调研九步 Pipeline 编排单元测试（离线）。"""

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

from contexts.product_research.application import pipeline as pipeline_module
from contexts.product_research.application.pipeline import (
    P1_PLACEHOLDER_MESSAGE,
    Pipeline,
)
from contexts.product_research.application.steps import (
    run_market_overview_step,
)
from contexts.product_research.domain.models import (
    PIPELINE_ORDER,
    AmazonProduct,
    AmazonProductDetail,
    AmazonSearchResult,
    Confidence,
    DataSource,
    Intent,
    IntentResult,
    LLMBudgetExceededError,
    Marketplace,
    PipelineStep,
    RunStatus,
    StepStatus,
    StopReason,
    TrendPoint,
    TrendSeries,
)
from contexts.product_research.domain.rules import build_intent_result
from contexts.product_research.infrastructure.fake_data_adapters import (
    FakeAmazonProductAdapter,
    FakeTrendAdapter,
)

NOW = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)


def _intent(params: dict | None = None) -> IntentResult:
    return build_intent_result(
        "宠物饮水机完整调研",
        Intent.FULL_PIPELINE,
        "宠物饮水机",
        Marketplace.US,
        params or {},
    )


def _product() -> AmazonProduct:
    return AmazonProduct(
        asin="B001",
        title="Pet Water Fountain",
        price=Decimal("29.99"),
        currency="USD",
        rating=4.6,
        review_count=600,
        brand="BrandA",
        url="https://www.amazon.com/dp/B001",
        image_url="https://example.com/b001.jpg",
        source=DataSource.LIVE,
        fetched_at=NOW,
    )


def _search_result() -> AmazonSearchResult:
    return AmazonSearchResult(
        keyword="宠物饮水机",
        marketplace=Marketplace.US,
        products=(_product(),),
        source=DataSource.LIVE,
        source_name="Amazon",
        fetched_at=NOW,
        confidence=Confidence.HIGH,
        available=True,
        message="",
    )


def _detail() -> AmazonProductDetail:
    return AmazonProductDetail(
        asin="B001",
        marketplace=Marketplace.US,
        title="x" * 120,
        brand="BrandA",
        price=Decimal("29.99"),
        currency="USD",
        rating=4.6,
        review_count=600,
        bullet_count=5,
        image_count=8,
        has_video=True,
        has_a_plus=True,
        bsr=1200,
        source=DataSource.LIVE,
        source_name="Amazon",
        fetched_at=NOW,
        confidence=Confidence.HIGH,
        available=True,
        message="",
    )


def _trend_series(direction: str = "up") -> TrendSeries:
    months = [f"2025-{month:02d}-15" for month in range(1, 13)]
    values = ["10"] * 6 + ["40"] * 6 if direction == "up" else ["40"] * 6 + ["10"] * 6
    return TrendSeries(
        keyword="宠物饮水机",
        marketplace=Marketplace.US,
        timeframe="12m",
        points=tuple(
            TrendPoint(date=date, value=Decimal(value))
            for date, value in zip(months, values, strict=True)
        ),
        source=DataSource.LIVE,
        source_name="Google Trends",
        fetched_at=NOW,
        confidence=Confidence.HIGH,
        available=True,
        message="",
    )


def _pipeline(
    *,
    amazon: FakeAmazonProductAdapter | None = None,
    trend: FakeTrendAdapter | None = None,
    max_llm_calls: int = 12,
) -> tuple[Pipeline, FakeAmazonProductAdapter, FakeTrendAdapter]:
    amazon_adapter = amazon or FakeAmazonProductAdapter(
        search_result=_search_result(), detail=_detail()
    )
    trend_adapter = trend or FakeTrendAdapter(trend_series=_trend_series("up"))
    return (
        Pipeline(amazon_adapter, trend_adapter, max_llm_calls=max_llm_calls),
        amazon_adapter,
        trend_adapter,
    )


def test_pipeline_runs_all_nine_steps_in_order_and_aggregates_score() -> None:
    """九步按固定顺序全部完成，聚合评分与 P1 降级占位输出。"""
    pipeline, amazon, trend = _pipeline()
    result = pipeline.run(_intent())

    assert result.state.status is RunStatus.COMPLETED
    assert result.state.stop_reason is None
    assert [step.step for step in result.state.steps] == list(PIPELINE_ORDER)
    assert all(step.status is StepStatus.COMPLETED for step in result.state.steps)
    assert list(result.outputs) == list(PIPELINE_ORDER)
    assert result.llm_calls == 0
    assert trend.calls == [("宠物饮水机", Marketplace.US, "12m")]
    assert len(amazon.search_calls) == 2
    assert amazon.detail_calls == [("B001", Marketplace.US)]

    # P1 四步显式降级：空结构 + Low + 暂未接入数据源
    for step in (
        PipelineStep.CATEGORY,
        PipelineStep.REVIEW,
        PipelineStep.KEYWORD,
        PipelineStep.SUPPLIER,
    ):
        output = result.outputs[step]
        assert output.status is StepStatus.COMPLETED
        assert output.source is DataSource.FALLBACK
        assert output.confidence is Confidence.LOW
        assert output.message == P1_PLACEHOLDER_MESSAGE == "暂未接入数据源"
        assert output.data["available"] is False
        assert output.llm_calls == 0
    assert result.outputs[PipelineStep.CATEGORY].data["category_tree"] == []
    assert result.outputs[PipelineStep.REVIEW].data["asins"] == ["B001"]
    assert result.outputs[PipelineStep.REVIEW].data["reviews"] == []
    assert result.outputs[PipelineStep.KEYWORD].data["keywords"] == []
    assert result.outputs[PipelineStep.SUPPLIER].data["suppliers"] == []
    assert result.outputs[PipelineStep.SUPPLIER].data["price_range"] == {
        "min": None,
        "max": None,
    }

    score = result.outputs[PipelineStep.SCORE]
    # 90*0.30 + 95*0.15 + 40*0.25 + 95*0.20 + 0*0.10 = 70.25
    assert score.data["overall_score"] == 70.25
    assert score.data["score_breakdown"] == {
        "market_demand": 90.0,
        "trend": 95.0,
        "competition": 40.0,
        "profit": 95.0,
        "supply_chain": 0.0,
    }
    assert score.data["grade"] == "B"
    assert score.data["recommendation"] == "go"
    assert score.data["missing_dimensions"] == ["supply_chain"]
    assert score.source is DataSource.MIXED
    assert score.confidence is Confidence.LOW


def test_pipeline_stops_after_trend_when_trend_is_down() -> None:
    """趋势下行在趋势步骤完成后终止，后续步骤标记 skipped 且不调用后续端口。"""
    pipeline, amazon, _ = _pipeline(
        trend=FakeTrendAdapter(trend_series=_trend_series("down"))
    )
    result = pipeline.run(_intent())

    assert result.state.status is RunStatus.STOPPED
    assert result.state.stop_reason is StopReason.TREND_DOWN
    assert list(result.outputs) == [PipelineStep.MARKET_OVERVIEW, PipelineStep.TREND]
    assert result.state.get_step(PipelineStep.TREND).status is StepStatus.COMPLETED
    for step in PIPELINE_ORDER[2:]:
        assert result.state.get_step(step).status is StepStatus.SKIPPED
    assert amazon.detail_calls == []
    assert len(amazon.search_calls) == 1


def test_pipeline_stops_after_profit_when_margin_below_target() -> None:
    """利润率低于目标时在利润步骤后终止，供应商与评分步骤跳过。"""
    pipeline, amazon, _ = _pipeline()
    result = pipeline.run(
        _intent({"selling_price": "20", "cost_price": "15"})
    )

    assert result.state.status is RunStatus.STOPPED
    assert result.state.stop_reason is StopReason.PROFIT_BELOW_TARGET
    assert result.outputs[PipelineStep.PROFIT].data["meets_target"] is False
    assert result.state.get_step(PipelineStep.PROFIT).status is StepStatus.COMPLETED
    assert list(result.outputs) == list(PIPELINE_ORDER[:7])
    assert result.state.get_step(PipelineStep.SUPPLIER).status is StepStatus.SKIPPED
    assert result.state.get_step(PipelineStep.SCORE).status is StepStatus.SKIPPED
    assert len(amazon.detail_calls) == 1


def test_pipeline_degrades_failed_step_and_continues() -> None:
    """单步异常记失败并降级输出，不中断后续步骤，Pipeline 最终完成。"""
    amazon = FakeAmazonProductAdapter(
        search_result=_search_result(),
        detail=_detail(),
        search_error=RuntimeError("网络超时"),
    )
    pipeline, _, _ = _pipeline(amazon=amazon)
    result = pipeline.run(_intent())

    assert result.state.status is RunStatus.COMPLETED
    assert result.state.stop_reason is None
    assert list(result.outputs) == list(PIPELINE_ORDER)
    for step in (PipelineStep.MARKET_OVERVIEW, PipelineStep.COMPETITOR):
        state = result.state.get_step(step)
        assert state.status is StepStatus.FAILED
        assert "网络超时" in state.message
        output = result.outputs[step]
        assert output.status is StepStatus.FAILED
        assert output.source is DataSource.FALLBACK
        assert output.confidence is Confidence.LOW
        assert "网络超时" in output.message
        assert output.data["available"] is False
    assert result.outputs[PipelineStep.REVIEW].data["asins"] == []
    score = result.outputs[PipelineStep.SCORE]
    # 趋势 95*0.15 + 盈利 95*0.20 = 33.25，其余维度缺失记 0
    assert score.data["overall_score"] == 33.25
    assert score.data["grade"] == "D"
    assert score.data["recommendation"] == "abandon"
    assert len(amazon.search_calls) == 2


def test_pipeline_degrades_invalid_profit_params_and_continues() -> None:
    """步骤参数校验失败（DomainError）按单步失败降级，不提前终止。"""
    pipeline, _, _ = _pipeline()
    result = pipeline.run(_intent({"selling_price": "abc"}))

    assert result.state.status is RunStatus.COMPLETED
    assert result.state.stop_reason is None
    assert result.state.get_step(PipelineStep.PROFIT).status is StepStatus.FAILED
    assert result.outputs[PipelineStep.PROFIT].status is StepStatus.FAILED
    assert result.state.get_step(PipelineStep.SUPPLIER).status is StepStatus.COMPLETED
    assert result.state.get_step(PipelineStep.SCORE).status is StepStatus.COMPLETED
    assert "profit" in result.outputs[PipelineStep.SCORE].data[
        "missing_dimensions"
    ]


def test_pipeline_stops_with_budget_reason_when_llm_budget_exceeded_error_raised(
    monkeypatch,
) -> None:
    """步骤内抛出 LLMBudgetExceededError 时该步失败并终止，标注预算超限。"""
    pipeline, _, _ = _pipeline()

    def raise_budget(_trend, _intent):
        raise LLMBudgetExceededError("单次运行 LLM 调用超过上限")

    monkeypatch.setattr(pipeline_module, "run_trend_step", raise_budget)
    result = pipeline.run(_intent())

    assert result.state.status is RunStatus.STOPPED
    assert result.state.stop_reason is StopReason.LLM_BUDGET_EXCEEDED
    assert result.state.get_step(PipelineStep.MARKET_OVERVIEW).status is (
        StepStatus.COMPLETED
    )
    assert result.state.get_step(PipelineStep.TREND).status is StepStatus.FAILED
    assert result.outputs[PipelineStep.TREND].status is StepStatus.FAILED
    assert "预算" in result.outputs[PipelineStep.TREND].message
    for step in PIPELINE_ORDER[2:]:
        assert result.state.get_step(step).status is StepStatus.SKIPPED
    assert result.llm_calls == 0
    assert list(result.outputs) == [PipelineStep.MARKET_OVERVIEW, PipelineStep.TREND]


def test_pipeline_counts_initial_calls_and_stops_when_total_exceeds_budget(
    monkeypatch,
) -> None:
    """共享预算计入进入 Pipeline 前的 LLM 调用次数，累计超限即终止。"""
    real_market = run_market_overview_step

    def market_with_twelve_calls(amazon, intent):
        return replace(real_market(amazon, intent), llm_calls=12)

    monkeypatch.setattr(
        pipeline_module, "run_market_overview_step", market_with_twelve_calls
    )
    pipeline, _, _ = _pipeline(max_llm_calls=12)
    result = pipeline.run(_intent(), initial_llm_calls=1)

    assert result.state.status is RunStatus.STOPPED
    assert result.state.stop_reason is StopReason.LLM_BUDGET_EXCEEDED
    assert result.state.get_step(PipelineStep.MARKET_OVERVIEW).status is (
        StepStatus.COMPLETED
    )
    assert result.state.get_step(PipelineStep.TREND).status is StepStatus.SKIPPED
    assert result.llm_calls == 13
    assert list(result.outputs) == [PipelineStep.MARKET_OVERVIEW]


def test_pipeline_continues_when_total_calls_reach_but_do_not_exceed_budget(
    monkeypatch,
) -> None:
    """累计调用次数等于预算上限时不算超限，Pipeline 正常完成。"""
    real_market = run_market_overview_step

    def market_with_eleven_calls(amazon, intent):
        return replace(real_market(amazon, intent), llm_calls=11)

    monkeypatch.setattr(
        pipeline_module, "run_market_overview_step", market_with_eleven_calls
    )
    pipeline, _, _ = _pipeline(max_llm_calls=12)
    result = pipeline.run(_intent(), initial_llm_calls=1)

    assert result.state.status is RunStatus.COMPLETED
    assert result.state.stop_reason is None
    assert result.llm_calls == 12


def test_pipeline_budget_exceeded_on_final_step_marks_stopped(monkeypatch) -> None:
    """最后一步触发预算超限时仍标记 STOPPED 与预算超限原因。"""
    pipeline, _, _ = _pipeline()

    def raise_budget(_outputs, _intent):
        raise LLMBudgetExceededError("预算已用尽")

    monkeypatch.setattr(pipeline_module, "run_score_step", raise_budget)
    result = pipeline.run(_intent())

    assert result.state.status is RunStatus.STOPPED
    assert result.state.stop_reason is StopReason.LLM_BUDGET_EXCEEDED
    assert result.state.get_step(PipelineStep.SCORE).status is StepStatus.FAILED
    assert result.outputs[PipelineStep.SCORE].status is StepStatus.FAILED
    assert result.llm_calls == 0
