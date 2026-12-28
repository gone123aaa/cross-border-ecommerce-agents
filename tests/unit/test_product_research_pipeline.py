"""选品调研九步 Pipeline 编排单元测试（离线）。"""

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

from contexts.product_research.application import pipeline as pipeline_module
from contexts.product_research.application.pipeline import Pipeline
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
    SupplierItem,
    SupplierPlatform,
    SupplierSearchResult,
    TrendPoint,
    TrendSeries,
)
from contexts.product_research.domain.rules import build_intent_result
from contexts.product_research.infrastructure.fake_data_adapters import (
    FakeAmazonProductAdapter,
    FakeCategoryAdapter,
    FakeKeywordAdapter,
    FakeReviewAdapter,
    FakeSupplierAdapter,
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


def _supplier_result(count: int = 5) -> SupplierSearchResult:
    return SupplierSearchResult(
        product_name="宠物饮水机",
        platform=SupplierPlatform.ALIBABA_1688,
        suppliers=tuple(
            SupplierItem(
                name=f"供应商{i}",
                platform=SupplierPlatform.ALIBABA_1688,
                price=Decimal(str(8 + i)),
                min_order_quantity=10 + i,
                shop_rating=4.5,
                currency="CNY",
            )
            for i in range(count)
        ),
        source=DataSource.LIVE,
        source_name="1688",
        fetched_at=NOW,
        confidence=Confidence.HIGH,
        available=True,
        message="",
    )


def _pipeline(
    *,
    amazon: FakeAmazonProductAdapter | None = None,
    trend: FakeTrendAdapter | None = None,
    category: FakeCategoryAdapter | None = None,
    review: FakeReviewAdapter | None = None,
    keyword: FakeKeywordAdapter | None = None,
    supplier: FakeSupplierAdapter | None = None,
    max_llm_calls: int = 12,
) -> tuple[Pipeline, FakeAmazonProductAdapter, FakeTrendAdapter]:
    amazon_adapter = amazon or FakeAmazonProductAdapter(
        search_result=_search_result(), detail=_detail()
    )
    trend_adapter = trend or FakeTrendAdapter(trend_series=_trend_series("up"))
    return (
        Pipeline(
            amazon_adapter,
            trend_adapter,
            category=category or FakeCategoryAdapter(),
            review=review or FakeReviewAdapter(),
            keyword=keyword or FakeKeywordAdapter(),
            supplier=supplier or FakeSupplierAdapter(),
            max_llm_calls=max_llm_calls,
        ),
        amazon_adapter,
        trend_adapter,
    )


def test_pipeline_runs_all_nine_steps_in_order_and_aggregates_score() -> None:
    """九步按固定顺序全部完成，聚合评分与 P1 兜底输出。"""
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

    # 类目/评论/供应商兜底：空结构 + fallback + Low + available=False
    for step in (
        PipelineStep.CATEGORY,
        PipelineStep.REVIEW,
        PipelineStep.SUPPLIER,
    ):
        output = result.outputs[step]
        assert output.status is StepStatus.COMPLETED
        assert output.source is DataSource.FALLBACK
        assert output.confidence is Confidence.LOW
        assert "兜底数据" in output.message
        assert output.data["available"] is False
        assert output.llm_calls == 0
    # 关键词步骤不可获取时用预设扩展词兜底：可用但标记 fallback
    keyword_output = result.outputs[PipelineStep.KEYWORD]
    assert keyword_output.status is StepStatus.COMPLETED
    assert keyword_output.source is DataSource.FALLBACK
    assert keyword_output.confidence is Confidence.LOW
    assert keyword_output.data["available"] is True
    assert keyword_output.data["keywords"] != []
    assert keyword_output.message.startswith(
        "搜索建议不可获取，已使用预设扩展词兜底（source=fallback）"
    )
    assert keyword_output.llm_calls == 0
    assert result.outputs[PipelineStep.CATEGORY].data["category_tree"] == []
    assert result.outputs[PipelineStep.REVIEW].data["asins"] == ["B001"]
    assert result.outputs[PipelineStep.REVIEW].data["reviews"] == []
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
    # 竞品步骤失败后评论 ASIN 回退为关键词
    assert result.outputs[PipelineStep.REVIEW].data["asins"] == ["宠物饮水机"]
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


def test_pipeline_scores_supply_chain_when_suppliers_available() -> None:
    """供应商可用（5 家）时供应链分档 90 分计入总分，缺失维度清空、置信度升高。"""
    supplier = FakeSupplierAdapter(search_result=_supplier_result(5))
    pipeline, _, _ = _pipeline(supplier=supplier)
    result = pipeline.run(_intent())

    assert result.state.status is RunStatus.COMPLETED
    supply = result.outputs[PipelineStep.SUPPLIER]
    assert supply.status is StepStatus.COMPLETED
    assert supply.data["available"] is True
    assert supply.data["supplier_count"] == 5

    score = result.outputs[PipelineStep.SCORE]
    # 70.25 + 90*0.10 = 79.25
    assert score.data["overall_score"] == 79.25
    assert score.data["score_breakdown"]["supply_chain"] == 90.0
    assert score.data["grade"] == "B"
    assert score.data["missing_dimensions"] == []
    assert score.confidence is Confidence.HIGH


def test_pipeline_degrades_supplier_adapter_error() -> None:
    """供应商适配器异常按单步失败降级，评分供应链维度记 0 并标记缺失。"""
    supplier = FakeSupplierAdapter(error=RuntimeError("供应商页超时"))
    pipeline, _, _ = _pipeline(supplier=supplier)
    result = pipeline.run(_intent())

    assert result.state.status is RunStatus.COMPLETED
    supply = result.outputs[PipelineStep.SUPPLIER]
    assert supply.status is StepStatus.FAILED
    assert "供应商页超时" in supply.message
    score = result.outputs[PipelineStep.SCORE]
    assert score.data["score_breakdown"]["supply_chain"] == 0.0
    assert "supply_chain" in score.data["missing_dimensions"]
    assert score.data["overall_score"] == 70.25


def test_pipeline_p1_steps_call_adapters_with_resolved_params() -> None:
    """P1 四步以解析后的参数调用各自适配器（类目空名、默认深度/数量/平台）。"""
    category = FakeCategoryAdapter()
    review = FakeReviewAdapter()
    keyword = FakeKeywordAdapter()
    supplier = FakeSupplierAdapter()
    pipeline, _, _ = _pipeline(
        category=category, review=review, keyword=keyword, supplier=supplier
    )
    pipeline.run(_intent())

    assert category.calls == [("", Marketplace.US, 2)]
    assert review.calls == [(("B001",), Marketplace.US, 20)]
    assert keyword.calls == [("宠物饮水机", Marketplace.US, 20)]
    assert supplier.calls == [
        ("宠物饮水机", SupplierPlatform.ALIBABA_1688, None, None, None, 10)
    ]


def test_pipeline_step_listener_emits_completed_and_skipped_steps_on_early_stop() -> None:
    """趋势下行终止时：已完成步骤输出 completed，剩余步骤输出 skipped（source=none）。"""
    events: list[tuple[PipelineStep, object]] = []
    pipeline, _, _ = _pipeline(
        trend=FakeTrendAdapter(trend_series=_trend_series("down"))
    )

    pipeline.run(_intent(), step_listener=lambda step, output: events.append((step, output)))

    assert [step for step, _ in events] == list(PIPELINE_ORDER)
    assert events[0][1].status is StepStatus.COMPLETED
    assert events[1][1].status is StepStatus.COMPLETED
    for _, output in events[2:]:
        assert output.status is StepStatus.SKIPPED
        assert output.source is DataSource.NONE
        assert output.data == {}
        assert output.llm_calls == 0


def test_pipeline_step_listener_emits_selected_skip_and_failed_output() -> None:
    """未选择维度跳过与步骤失败也回调 listener；输出与最终快照口径一致。"""
    selected_events: list[tuple[PipelineStep, object]] = []
    pipeline, _, _ = _pipeline(max_llm_calls=12)
    pipeline.run(
        _intent(),
        selected_steps=frozenset({PipelineStep.MARKET_OVERVIEW, PipelineStep.PROFIT}),
        step_listener=lambda step, output: selected_events.append((step, output)),
    )

    by_step = {step: output for step, output in selected_events}
    assert PipelineStep.TREND in by_step
    assert by_step[PipelineStep.TREND].status is StepStatus.SKIPPED
    assert "未选择该分析维度" in by_step[PipelineStep.TREND].message
    assert by_step[PipelineStep.MARKET_OVERVIEW].status is StepStatus.COMPLETED
    assert by_step[PipelineStep.PROFIT].status is StepStatus.COMPLETED
    assert len(selected_events) == len(PIPELINE_ORDER)

    failed_events: list[tuple[PipelineStep, object]] = []
    failing_pipeline, _, _ = _pipeline(
        amazon=FakeAmazonProductAdapter(search_error=RuntimeError("search down"))
    )
    failing_pipeline.run(
        _intent(), step_listener=lambda step, output: failed_events.append((step, output))
    )

    first_step, first_output = failed_events[0]
    assert first_step is PipelineStep.MARKET_OVERVIEW
    assert first_output.status is StepStatus.FAILED
    assert first_output.source is DataSource.FALLBACK
    assert "search down" in first_output.message
    assert first_output.data["available"] is False
