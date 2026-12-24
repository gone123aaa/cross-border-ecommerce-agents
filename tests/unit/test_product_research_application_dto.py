"""选品调研应用层 DTO 与 LLM 异常对齐单元测试。"""

from dataclasses import FrozenInstanceError
from decimal import Decimal

import pytest

from contexts.product_research.application.dto import (
    ExecutionPath,
    PipelineResult,
    QnaResult,
    ResearchResult,
    StepOutput,
)
from contexts.product_research.domain.models import (
    Confidence,
    DataSource,
    Intent,
    LLMBudgetExceededError,
    LLMError,
    Marketplace,
    PipelineState,
    PipelineStep,
    StepStatus,
)
from contexts.product_research.domain.rules import build_intent_result, create_pipeline_state
from contexts.product_research.infrastructure.llm_adapter import (
    LLMBudgetExceededError as InfraBudgetError,
)
from contexts.product_research.infrastructure.llm_adapter import LLMError as InfraLLMError


def test_domain_llm_errors_are_aligned_with_infrastructure() -> None:
    """基础设施层 LLM 异常应与领域层异常为同一类型，应用层只依赖领域层即可捕获。"""
    assert InfraLLMError is LLMError
    assert InfraBudgetError is LLMBudgetExceededError
    assert issubclass(InfraBudgetError, LLMError)
    assert issubclass(LLMError, RuntimeError)


def test_step_output_holds_snapshot_fields() -> None:
    """步骤输出快照包含状态、来源、置信度、说明、数据与调用次数。"""
    output = StepOutput(
        step=PipelineStep.PROFIT,
        status=StepStatus.COMPLETED,
        source=DataSource.LIVE,
        confidence=Confidence.HIGH,
        message="利润测算完成",
        data={"net_profit": Decimal("5.00")},
        llm_calls=0,
    )
    assert output.step is PipelineStep.PROFIT
    assert output.data["net_profit"] == Decimal("5.00")
    assert output.llm_calls == 0
    with pytest.raises(FrozenInstanceError):
        output.message = "changed"  # type: ignore[misc]


def test_step_output_defaults_for_degraded_step() -> None:
    """降级步骤默认 data 为空字典、调用次数为 0。"""
    output = StepOutput(
        step=PipelineStep.REVIEW,
        status=StepStatus.FAILED,
        source=DataSource.FALLBACK,
        confidence=Confidence.LOW,
        message="暂未接入数据源",
    )
    assert output.data == {}
    assert output.llm_calls == 0


def test_pipeline_result_aggregates_state_outputs_report_and_calls() -> None:
    """Pipeline 结果聚合意图、运行状态、步骤输出、报告与 LLM 调用次数。"""
    intent = build_intent_result("美国站宠物饮水机完整调研", Intent.FULL_PIPELINE, "宠物饮水机")
    state = create_pipeline_state()
    output = StepOutput(
        step=PipelineStep.MARKET_OVERVIEW,
        status=StepStatus.COMPLETED,
        source=DataSource.LIVE,
        confidence=Confidence.HIGH,
    )
    result = PipelineResult(
        intent_result=intent,
        state=state,
        outputs={PipelineStep.MARKET_OVERVIEW: output},
        report="# 报告",
        llm_calls=2,
    )
    assert result.intent_result.keyword == "宠物饮水机"
    assert result.outputs[PipelineStep.MARKET_OVERVIEW] is output
    assert result.report == "# 报告"
    assert result.llm_calls == 2
    assert isinstance(result.state, PipelineState)


def test_qna_result_carries_answer_and_degradation_flag() -> None:
    """问答结果包含回答文本、调用次数与是否降级说明。"""
    intent = build_intent_result("ASIN 和 SKU 有什么区别", Intent.QNA)
    result = QnaResult(intent_result=intent, answer="区别如下", llm_calls=1, degraded=False)
    assert result.answer == "区别如下"
    assert result.degraded is False
    assert result.message == ""


def test_execution_path_and_research_result_for_qna() -> None:
    """统一结果用 ExecutionPath 区分路由，并默认使用问答路径字段。"""
    intent = build_intent_result("ASIN 和 SKU 有什么区别", Intent.QNA)
    result = ResearchResult(
        intent_result=intent,
        path=ExecutionPath.QNA,
        answer="区别如下",
        llm_calls=1,
    )
    assert result.path is ExecutionPath.QNA
    assert result.state is None
    assert result.outputs == {}
    assert result.report == ""
    assert result.answer == "区别如下"
    assert result.message == ""


def test_research_result_marketplace_default_us() -> None:
    """意图结果默认站点 US，统一结果可直接读取。"""
    intent = build_intent_result("宠物饮水机", Intent.TREND)
    result = ResearchResult(
        intent_result=intent,
        path=ExecutionPath.SINGLE_STEP,
        state=create_pipeline_state(),
        outputs={},
    )
    assert intent.marketplace is Marketplace.US
    assert result.llm_calls == 0
