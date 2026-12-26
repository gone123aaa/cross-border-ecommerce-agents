"""选品调研报告生成单元测试（离线，使用假 LLM 与假数据源）。"""

from datetime import UTC, datetime
from decimal import Decimal

from contexts.product_research.application.dto import PipelineResult
from contexts.product_research.application.pipeline import Pipeline
from contexts.product_research.application.prompts import REPORT_SYSTEM_PROMPT
from contexts.product_research.application.report import (
    detect_language,
    generate_report,
)
from contexts.product_research.domain.models import (
    AmazonProduct,
    AmazonProductDetail,
    AmazonSearchResult,
    Confidence,
    DataSource,
    Intent,
    IntentResult,
    LLMBudgetExceededError,
    LLMError,
    Marketplace,
    PipelineStep,
    RunStatus,
    StopReason,
    TrendPoint,
    TrendSeries,
)
from contexts.product_research.domain.rules import (
    build_intent_result,
    create_pipeline_state,
)
from contexts.product_research.infrastructure.fake_data_adapters import (
    FakeAmazonProductAdapter,
    FakeCategoryAdapter,
    FakeKeywordAdapter,
    FakeReviewAdapter,
    FakeSupplierAdapter,
    FakeTrendAdapter,
)
from contexts.product_research.infrastructure.fake_llm_adapter import FakeLLMAdapter

NOW = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)

VALID_REPORT = (
    "# 宠物饮水机选品调研报告（US）\n\n"
    "## 执行摘要\n\n综合评分 70.25，等级 B。\n\n"
    "## 下一步行动建议\n\n补充供应链数据后复核。\n"
)

SECTION_TITLES = (
    "执行摘要",
    "市场概览",
    "趋势分析",
    "类目穿透",
    "竞品分析",
    "利润测算",
    "关键词策略",
    "评论洞察",
    "供应商信息",
    "综合评分与建议",
    "下一步行动建议",
)


def _intent(params: dict | None = None) -> IntentResult:
    return build_intent_result(
        "美国站宠物饮水机完整调研",
        Intent.FULL_PIPELINE,
        "宠物饮水机",
        Marketplace.US,
        params or {},
    )


def _search_result() -> AmazonSearchResult:
    product = AmazonProduct(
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
    return AmazonSearchResult(
        keyword="宠物饮水机",
        marketplace=Marketplace.US,
        products=(product,),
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


def _run_pipeline(
    *,
    intent_result: IntentResult | None = None,
    amazon: FakeAmazonProductAdapter | None = None,
    trend: FakeTrendAdapter | None = None,
    category: FakeCategoryAdapter | None = None,
    review: FakeReviewAdapter | None = None,
    keyword: FakeKeywordAdapter | None = None,
    supplier: FakeSupplierAdapter | None = None,
) -> PipelineResult:
    amazon_adapter = amazon or FakeAmazonProductAdapter(
        search_result=_search_result(), detail=_detail()
    )
    trend_adapter = trend or FakeTrendAdapter(trend_series=_trend_series("up"))
    pipeline = Pipeline(
        amazon_adapter,
        trend_adapter,
        category=category or FakeCategoryAdapter(),
        review=review or FakeReviewAdapter(),
        keyword=keyword or FakeKeywordAdapter(),
        supplier=supplier or FakeSupplierAdapter(),
    )
    return pipeline.run(intent_result or _intent())


def test_generate_report_calls_llm_once_with_context_and_appends_evidence_table() -> None:
    """报告生成调用 1 次 LLM，提示词包含章节/四字段/语言要求与调研数据，结果附证据表。"""
    pipeline_result = _run_pipeline()
    llm = FakeLLMAdapter([VALID_REPORT])

    result = generate_report(
        llm,
        pipeline_result.intent_result,
        pipeline_result.state,
        pipeline_result.outputs,
    )

    assert result.llm_calls == 1
    assert result.degraded is False
    assert result.message == ""
    assert result.report.startswith("# 宠物饮水机选品调研报告（US）")
    assert len(llm.calls) == 1

    system_prompt, user_prompt = llm.calls[0]
    assert system_prompt == REPORT_SYSTEM_PROMPT
    for title in SECTION_TITLES:
        assert title in system_prompt
    for field in ("来源", "证据", "置信度", "数据更新时间"):
        assert field in system_prompt
    assert "禁止编造" in system_prompt

    assert "报告语言：中文" in user_prompt
    assert "宠物饮水机" in user_prompt
    assert "US" in user_prompt
    assert "70.25" in user_prompt
    assert "兜底数据" in user_prompt
    assert "2026-12-24T08:00:00+00:00" in user_prompt

    # 追加的确定性证据表保证每个模块结论都有四字段与更新时间
    assert "## 数据来源与置信度汇总" in result.report
    assert "| 模块 | 结论 | 来源 | 证据 | 置信度 | 数据更新时间 |" in result.report
    assert "Google Trends（live）" in result.report
    assert "Amazon（live）" in result.report
    assert "fallback" in result.report
    assert "2026-12-24T08:00:00+00:00" in result.report
    assert "70.25" in result.report
    assert "未记录" in result.report


def test_generate_report_llm_error_falls_back_to_structured_summary() -> None:
    """LLM 调用失败时降级为各模块结构化 Markdown 汇总，保留关键数值与来源。"""
    pipeline_result = _run_pipeline()
    llm = FakeLLMAdapter([LLMError("LLM 服务不可用")])

    result = generate_report(
        llm,
        pipeline_result.intent_result,
        pipeline_result.state,
        pipeline_result.outputs,
    )

    assert result.degraded is True
    assert result.llm_calls == 1
    assert "报告生成失败" in result.message
    assert "LLM 服务不可用" in result.message
    report = result.report
    assert "# 宠物饮水机选品调研报告（US）" in report
    assert "降级" in report
    for title in SECTION_TITLES:
        assert f"## {title}" in report
    assert "| 模块 | 结论 | 来源 | 证据 | 置信度 | 数据更新时间 |" in report
    assert "29.99" in report
    assert "70.25" in report
    assert "等级 B" in report or "等级：B" in report
    assert "兜底数据" in report
    assert "Google Trends（live）" in report
    assert "2026-12-24T08:00:00+00:00" in report
    assert "下一步行动建议" in report


def test_generate_report_invalid_llm_output_falls_back() -> None:
    """LLM 返回非 Markdown/空文本时视为解析失败并降级。"""
    pipeline_result = _run_pipeline()
    for invalid in ("这不是 Markdown 报告", "   "):
        llm = FakeLLMAdapter([invalid])
        result = generate_report(
            llm,
            pipeline_result.intent_result,
            pipeline_result.state,
            pipeline_result.outputs,
        )
        assert result.degraded is True
        assert result.llm_calls == 1
        assert "无法解析" in result.message
        assert "## 市场概览" in result.report
        assert "70.25" in result.report


def test_generate_report_budget_exceeded_degrades_without_raising() -> None:
    """报告阶段 LLM 预算异常不向上抛出，降级为结构化汇总并标注原因。"""
    pipeline_result = _run_pipeline()
    llm = FakeLLMAdapter([LLMBudgetExceededError("LLM 调用预算已用尽")])

    result = generate_report(
        llm,
        pipeline_result.intent_result,
        pipeline_result.state,
        pipeline_result.outputs,
    )

    assert result.degraded is True
    assert result.llm_calls == 1
    assert "预算" in result.message
    assert "## 综合评分与建议" in result.report
    assert "70.25" in result.report


def test_generate_report_skips_llm_when_remaining_budget_zero() -> None:
    """剩余 LLM 预算为 0 时不调用 LLM，直接降级为确定性汇总。"""
    pipeline_result = _run_pipeline()
    llm = FakeLLMAdapter([VALID_REPORT])

    result = generate_report(
        llm,
        pipeline_result.intent_result,
        pipeline_result.state,
        pipeline_result.outputs,
        remaining_llm_calls=0,
    )

    assert llm.calls == []
    assert result.llm_calls == 0
    assert result.degraded is True
    assert "预算" in result.message
    assert "## 执行摘要" in result.report
    assert "70.25" in result.report


def test_generate_report_language_explicit_and_default() -> None:
    """报告语言可由调用方显式指定，未指定时默认中文（不随输入语言切换）。"""
    assert detect_language("宠物饮水机趋势如何") == "中文"
    assert detect_language("pet water fountain trend") == "英文"
    assert detect_language("ペット用給水器のトレンド") == "日本語"
    assert detect_language("반려동물 급수기 트렌드") == "한국어"

    pipeline_result = _run_pipeline()
    llm = FakeLLMAdapter([VALID_REPORT])
    generate_report(
        llm,
        pipeline_result.intent_result,
        pipeline_result.state,
        pipeline_result.outputs,
        language="English",
    )
    assert "报告语言：English" in llm.calls[0][1]

    english_intent = build_intent_result(
        "pet water fountain market research",
        Intent.FULL_PIPELINE,
        "pet water fountain",
    )
    llm_en = FakeLLMAdapter([VALID_REPORT])
    generate_report(llm_en, english_intent, pipeline_result.state, pipeline_result.outputs)
    assert "报告语言：中文" in llm_en.calls[0][1]


def test_fallback_report_marks_stopped_pipeline_and_skipped_steps() -> None:
    """趋势下行提前终止时，降级报告标注终止原因、已跳过步骤及后续建议。"""
    pipeline_result = _run_pipeline(
        trend=FakeTrendAdapter(trend_series=_trend_series("down"))
    )
    assert pipeline_result.state.status is RunStatus.STOPPED
    assert pipeline_result.state.stop_reason is StopReason.TREND_DOWN
    llm = FakeLLMAdapter([LLMError("LLM 服务不可用")])

    result = generate_report(
        llm,
        pipeline_result.intent_result,
        pipeline_result.state,
        pipeline_result.outputs,
    )

    report = result.report
    assert "趋势下行" in report
    assert "已跳过" in report
    assert "流程提前终止" in report
    assert "更换品类" in report
    for title in ("类目穿透", "竞品分析", "利润测算", "综合评分与建议"):
        assert f"## {title}" in report
    # 被跳过的步骤未执行，证据表如实标注
    assert "| 综合评分与建议 | 未执行" in report or "未执行" in report


def test_fallback_report_marks_failed_steps_and_missing_dimensions() -> None:
    """步骤失败与缺失维度在降级报告中明确标注，不伪装为正常数据。"""
    failed_amazon = FakeAmazonProductAdapter(
        search_error=RuntimeError("网络超时"), detail=_detail()
    )
    pipeline_result = _run_pipeline(amazon=failed_amazon)
    assert pipeline_result.outputs[PipelineStep.MARKET_OVERVIEW].status.value == "failed"
    score = pipeline_result.outputs[PipelineStep.SCORE].data
    llm = FakeLLMAdapter([LLMError("LLM 服务不可用")])

    result = generate_report(
        llm,
        pipeline_result.intent_result,
        pipeline_result.state,
        pipeline_result.outputs,
    )

    report = result.report
    assert "步骤执行失败" in report
    assert "网络超时" in report
    assert "缺失维度" in report
    assert "market_demand" in report
    assert "competition" in report
    assert f"{score['overall_score']}" in report
    assert "Low" in report or "low" in report


def test_fallback_report_includes_profit_details_and_stop_reason() -> None:
    """利润率不达标终止时，报告保留利润明细、是否达标与终止建议。"""
    pipeline_result = _run_pipeline(
        intent_result=_intent({"selling_price": "20", "cost_price": "15"})
    )
    assert pipeline_result.state.stop_reason is StopReason.PROFIT_BELOW_TARGET
    llm = FakeLLMAdapter([LLMError("LLM 服务不可用")])

    result = generate_report(
        llm,
        pipeline_result.intent_result,
        pipeline_result.state,
        pipeline_result.outputs,
    )

    report = result.report
    profit = pipeline_result.outputs[PipelineStep.PROFIT].data
    assert "利润率低于目标" in report
    assert "是否达标：否" in report
    assert f"{profit['profit_margin_percent']:.2f}%" in report
    assert "供应商寻源" in report
    assert "综合评分与建议" in report


def test_generate_report_handles_empty_outputs_state() -> None:
    """无步骤输出时生成最小报告而不抛异常（防御性边界）。"""
    llm = FakeLLMAdapter([LLMError("LLM 服务不可用")])
    result = generate_report(llm, _intent(), create_pipeline_state(), {})

    assert result.degraded is True
    assert "## 执行摘要" in result.report
    assert "## 下一步行动建议" in result.report
