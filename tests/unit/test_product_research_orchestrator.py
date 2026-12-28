"""选品调研统一编排（意图路由、Pipeline、单工具降级、通用问答）单元测试（离线）。"""

import json
from datetime import UTC, datetime
from decimal import Decimal

from contexts.product_research.application import orchestrator as orchestrator_module
from contexts.product_research.application.dto import ExecutionPath, StepOutput
from contexts.product_research.application.orchestrator import (
    ProductResearchOrchestrator,
)
from contexts.product_research.application.report import EVIDENCE_TABLE_HEADER
from contexts.product_research.domain.models import (
    AmazonProduct,
    AmazonProductDetail,
    AmazonSearchResult,
    Confidence,
    DataSource,
    DomainError,
    LLMBudgetExceededError,
    LLMError,
    Marketplace,
    PipelineStep,
    RunStatus,
    StepStatus,
    StopReason,
    TrendPoint,
    TrendSeries,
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


def _intent_json(
    intent: str,
    keyword: str = "宠物饮水机",
    params: dict | None = None,
) -> str:
    return json.dumps(
        {
            "intent": intent,
            "keyword": keyword,
            "marketplace": "US",
            "additional_params": params or {},
        },
        ensure_ascii=False,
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


def _trend_series() -> TrendSeries:
    months = [f"2025-{month:02d}-15" for month in range(1, 13)]
    values = ["10"] * 6 + ["40"] * 6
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


def _orchestrator(
    llm: FakeLLMAdapter,
    *,
    amazon: FakeAmazonProductAdapter | None = None,
    trend: FakeTrendAdapter | None = None,
    category: FakeCategoryAdapter | None = None,
    review: FakeReviewAdapter | None = None,
    keyword: FakeKeywordAdapter | None = None,
    supplier: FakeSupplierAdapter | None = None,
    max_llm_calls: int = 12,
) -> tuple[ProductResearchOrchestrator, FakeAmazonProductAdapter, FakeTrendAdapter]:
    amazon_adapter = amazon or FakeAmazonProductAdapter(
        search_result=_search_result(), detail=_detail()
    )
    trend_adapter = trend or FakeTrendAdapter(trend_series=_trend_series())
    return (
        ProductResearchOrchestrator(
            llm,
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


def test_full_pipeline_runs_pipeline_and_generates_report() -> None:
    """完整调研：意图识别 → 九步 Pipeline → 报告生成，共享预算统计调用次数。"""
    llm = FakeLLMAdapter([_intent_json("full_pipeline"), VALID_REPORT])
    orchestrator, _, _ = _orchestrator(llm)

    result = orchestrator.run("美国站宠物饮水机完整调研")

    assert result.path is ExecutionPath.PIPELINE
    assert result.state is not None
    assert result.state.status is RunStatus.COMPLETED
    assert len(result.outputs) == 9
    assert result.llm_calls == 2
    assert len(llm.calls) == 2
    assert result.answer == ""
    assert result.message == ""
    assert "补充供应链数据后复核" in result.report
    assert EVIDENCE_TABLE_HEADER in result.report
    assert "70.25" in result.report


def test_full_pipeline_report_llm_error_degrades_to_fallback_report() -> None:
    """报告生成 LLM 失败时降级为确定性汇总报告，保留 Pipeline 结果。"""
    llm = FakeLLMAdapter([_intent_json("full_pipeline"), LLMError("LLM 超时")])
    orchestrator, _, _ = _orchestrator(llm)

    result = orchestrator.run("美国站宠物饮水机完整调研")

    assert result.path is ExecutionPath.PIPELINE
    assert result.llm_calls == 2
    assert result.report
    assert "降级" in result.report
    assert "70.25" in result.report
    assert "下一步行动建议" in result.report
    assert "报告生成" in result.message
    assert "LLM 超时" in result.message


def test_intent_llm_error_degrades_to_qna() -> None:
    """意图识别 LLM 异常时降级为通用问答，仍调用 1 次 LLM 给回答。"""
    llm = FakeLLMAdapter([LLMError("LLM 不可用"), "通用回答内容"])
    orchestrator, amazon, trend = _orchestrator(llm)

    result = orchestrator.run("随便问个选品问题")

    assert result.path is ExecutionPath.QNA
    assert result.state is None
    assert result.outputs == {}
    assert result.answer == "通用回答内容"
    assert result.llm_calls == 2
    assert "意图识别" in result.message
    assert "LLM 不可用" in result.message
    assert amazon.search_calls == []
    assert trend.calls == []


def test_intent_invalid_json_degrades_to_qna() -> None:
    """意图识别输出不是合法 JSON 时降级为通用问答。"""
    llm = FakeLLMAdapter(["不是 JSON", "通用回答"])
    orchestrator, _, _ = _orchestrator(llm)

    result = orchestrator.run("这个产品值得做吗")

    assert result.path is ExecutionPath.QNA
    assert result.answer == "通用回答"
    assert result.llm_calls == 2
    assert "意图识别" in result.message


def test_qna_answers_directly_with_default_chinese_language() -> None:
    """qna 意图直接调用通用问答，未指定语言时默认中文。"""
    llm = FakeLLMAdapter([_intent_json("qna", "如何选品"), "  回答正文  "])
    orchestrator, _, _ = _orchestrator(llm)

    result = orchestrator.run("跨境电商选品一般看哪些指标")

    assert result.path is ExecutionPath.QNA
    assert result.state is None
    assert result.outputs == {}
    assert result.answer == "回答正文"
    assert result.report == ""
    assert result.llm_calls == 2
    assert result.message == ""
    assert "回复语言：中文" in llm.calls[1][1]


def test_single_trend_step_runs_only_trend_step() -> None:
    """单工具 trend 意图只执行趋势步骤，不调用 Amazon 端口。"""
    llm = FakeLLMAdapter([_intent_json("trend")])
    orchestrator, amazon, trend = _orchestrator(llm)

    result = orchestrator.run("宠物饮水机美国站趋势怎么样")

    assert result.path is ExecutionPath.SINGLE_STEP
    assert result.llm_calls == 1
    assert result.report == ""
    assert result.answer == ""
    assert result.message == ""
    assert result.state is not None
    assert result.state.status is RunStatus.COMPLETED
    assert [item.step for item in result.state.steps] == [PipelineStep.TREND]
    assert result.state.get_step(PipelineStep.TREND).status is StepStatus.COMPLETED
    assert list(result.outputs) == [PipelineStep.TREND]
    assert result.outputs[PipelineStep.TREND].data["direction"] == "up"
    assert amazon.search_calls == []
    assert len(trend.calls) == 1


def test_single_profit_step_uses_additional_params() -> None:
    """单工具 profit 意图透传附加参数执行确定性利润测算。"""
    llm = FakeLLMAdapter(
        [_intent_json("profit", params={"selling_price": "50", "cost_price": "10"})]
    )
    orchestrator, amazon, trend = _orchestrator(llm)

    result = orchestrator.run("卖 50 成本 10 利润多少")

    assert result.path is ExecutionPath.SINGLE_STEP
    assert result.llm_calls == 1
    assert list(result.outputs) == [PipelineStep.PROFIT]
    profit = result.outputs[PipelineStep.PROFIT].data
    assert profit["selling_price"] == 50.0
    assert profit["cost_price"] == 10.0
    assert amazon.search_calls == []
    assert trend.calls == []


def test_single_p1_tool_runs_step_without_qna_degrade() -> None:
    """P1 单工具关键词意图正常执行对应步骤，不再降级为通用问答。"""
    llm = FakeLLMAdapter([_intent_json("keyword")])
    orchestrator, amazon, trend = _orchestrator(llm)

    result = orchestrator.run("帮我分析关键词策略")

    assert result.path is ExecutionPath.SINGLE_STEP
    assert result.llm_calls == 1
    assert result.report == ""
    assert result.answer == ""
    assert list(result.outputs) == [PipelineStep.KEYWORD]
    output = result.outputs[PipelineStep.KEYWORD]
    assert output.status is StepStatus.COMPLETED
    assert output.data["keywords"] != []
    assert output.data["source"] == "fallback"
    assert output.data["confidence"] == "low"
    assert "预设扩展词兜底" in output.message
    assert result.state is not None
    assert result.state.get_step(PipelineStep.KEYWORD).status is StepStatus.COMPLETED
    assert amazon.search_calls == []
    assert trend.calls == []


def test_single_tool_failure_degrades_to_qna_and_keeps_failed_output() -> None:
    """单工具执行异常时记录失败输出并降级为通用问答。"""
    llm = FakeLLMAdapter([_intent_json("trend"), "通用回答"])
    trend = FakeTrendAdapter(error=RuntimeError("网络超时"))
    orchestrator, _, _ = _orchestrator(llm, trend=trend)

    result = orchestrator.run("宠物饮水机趋势怎么样")

    assert result.path is ExecutionPath.QNA
    assert result.answer == "通用回答"
    assert result.llm_calls == 2
    assert list(result.outputs) == [PipelineStep.TREND]
    failed = result.outputs[PipelineStep.TREND]
    assert failed.status is StepStatus.FAILED
    assert "网络超时" in failed.message
    assert result.state is not None
    assert result.state.get_step(PipelineStep.TREND).status is StepStatus.FAILED
    assert "单工具" in result.message
    assert "通用问答" in result.message
    assert "网络超时" in result.message


def test_full_pipeline_shared_budget_skips_report_llm_call() -> None:
    """共享预算只剩 0 次时报告生成不调用 LLM，直接降级汇总。"""
    llm = FakeLLMAdapter([_intent_json("full_pipeline")])
    orchestrator, _, _ = _orchestrator(llm, max_llm_calls=1)

    result = orchestrator.run("完整调研宠物饮水机")

    assert result.path is ExecutionPath.PIPELINE
    assert len(llm.calls) == 1
    assert result.llm_calls == 1
    assert "预算" in result.report
    assert "预算" in result.message


def test_qna_shared_budget_stops_second_llm_call() -> None:
    """共享预算只剩 0 次时通用问答不调用 LLM，降级为说明文本。"""
    llm = FakeLLMAdapter([_intent_json("qna")])
    orchestrator, _, _ = _orchestrator(llm, max_llm_calls=1)

    result = orchestrator.run("跨境电商怎么选品")

    assert result.path is ExecutionPath.QNA
    assert len(llm.calls) == 1
    assert result.llm_calls == 1
    assert result.answer
    assert "无法" in result.answer
    assert "预算" in result.message


def test_zero_budget_skips_all_llm_calls() -> None:
    """预算上限为 0 时不发起任何 LLM 调用，直接返回降级说明。"""
    llm = FakeLLMAdapter([])
    orchestrator, amazon, trend = _orchestrator(llm, max_llm_calls=0)

    result = orchestrator.run("完整调研宠物饮水机")

    assert result.path is ExecutionPath.QNA
    assert result.state is None
    assert result.outputs == {}
    assert llm.calls == []
    assert result.llm_calls == 0
    assert result.answer
    assert "预算" in result.message
    assert amazon.search_calls == []
    assert trend.calls == []


def test_invalid_input_raises_domain_error_without_llm_calls() -> None:
    """空输入或不支持的显式站点在调用 LLM 前抛 DomainError。"""
    llm = FakeLLMAdapter([])
    orchestrator, _, _ = _orchestrator(llm)

    for query, marketplace in (("   ", None), ("宠物饮水机", "XX")):
        try:
            orchestrator.run(query, marketplace=marketplace)
        except DomainError:
            pass
        else:  # pragma: no cover - 断言必须抛错
            raise AssertionError("应抛出 DomainError")
    assert llm.calls == []


def test_intent_budget_exceeded_error_degrades_to_qna_without_extra_call() -> None:
    """意图识别抛出预算超限异常时不继续调用 LLM，返回降级问答结果。"""
    llm = FakeLLMAdapter([LLMBudgetExceededError("LLM 调用预算已用尽")])
    orchestrator, _, _ = _orchestrator(llm)

    result = orchestrator.run("宠物饮水机值得做吗")

    assert result.path is ExecutionPath.QNA
    assert result.state is None
    assert len(llm.calls) == 1
    assert result.llm_calls == 1
    assert result.answer
    assert "预算" in result.message


def test_single_step_output_exceeding_budget_marks_stopped(monkeypatch) -> None:
    """单工具步骤返回的调用次数使累计超限时标记 STOPPED 与预算超限原因。"""
    llm = FakeLLMAdapter([_intent_json("trend")])
    orchestrator, _, _ = _orchestrator(llm, max_llm_calls=1)

    def execute_with_two_calls(
        amazon, trend, category, review, keyword, supplier, step, intent_result, outputs
    ):
        return StepOutput(
            step=step,
            status=StepStatus.COMPLETED,
            source=DataSource.LIVE,
            confidence=Confidence.HIGH,
            message="",
            data={"available": True},
            llm_calls=2,
        )

    monkeypatch.setattr(orchestrator_module, "execute_step", execute_with_two_calls)
    result = orchestrator.run("宠物饮水机趋势怎么样")

    assert result.path is ExecutionPath.SINGLE_STEP
    assert len(llm.calls) == 1
    assert result.llm_calls == 3
    assert result.state is not None
    assert result.state.status is RunStatus.STOPPED
    assert result.state.stop_reason is StopReason.LLM_BUDGET_EXCEEDED
    assert result.state.get_step(PipelineStep.TREND).status is StepStatus.COMPLETED
    assert list(result.outputs) == [PipelineStep.TREND]
    assert "预算" in result.message


def test_single_step_budget_exceeded_error_degrades_to_qna(monkeypatch) -> None:
    """单工具步骤抛出预算超限异常时降级问答且不额外调用 LLM。"""
    llm = FakeLLMAdapter([_intent_json("trend")])
    orchestrator, _, _ = _orchestrator(llm, max_llm_calls=1)

    def raise_budget(
        amazon, trend, category, review, keyword, supplier, step, intent_result, outputs
    ):
        raise LLMBudgetExceededError("预算已用尽")

    monkeypatch.setattr(orchestrator_module, "execute_step", raise_budget)
    result = orchestrator.run("宠物饮水机趋势怎么样")

    assert result.path is ExecutionPath.QNA
    assert len(llm.calls) == 1
    assert result.llm_calls == 1
    assert result.state is not None
    assert result.state.status is RunStatus.STOPPED
    assert result.state.stop_reason is StopReason.LLM_BUDGET_EXCEEDED
    assert result.outputs[PipelineStep.TREND].status is StepStatus.FAILED
    assert "预算" in result.message
    assert "通用问答" in result.message


def test_orchestrator_passes_step_listener_for_single_step_success() -> None:
    """单工具成功时通过 step_listener 回调完成的步骤输出。"""
    llm = FakeLLMAdapter([_intent_json("profit")])
    orchestrator, _, _ = _orchestrator(llm)
    events: list[tuple[PipelineStep, object]] = []

    orchestrator.run(
        "利润测算",
        step_listener=lambda step, output: events.append((step, output)),
    )

    assert [step for step, _ in events] == [PipelineStep.PROFIT]
    assert events[0][1].status is StepStatus.COMPLETED
    assert events[0][1].data["selling_price"] == 29.99


def test_orchestrator_passes_step_listener_for_single_step_failure() -> None:
    """单工具失败降级通用问答前，先通过 step_listener 回调失败步骤输出。"""
    llm = FakeLLMAdapter([_intent_json("trend"), "通用回答"])
    trend = FakeTrendAdapter(error=RuntimeError("网络超时"))
    orchestrator, _, _ = _orchestrator(llm, trend=trend)
    events: list[tuple[PipelineStep, object]] = []

    orchestrator.run(
        "趋势怎么样",
        step_listener=lambda step, output: events.append((step, output)),
    )

    assert [step for step, _ in events] == [PipelineStep.TREND]
    failed = events[0][1]
    assert failed.status is StepStatus.FAILED
    assert "网络超时" in failed.message
