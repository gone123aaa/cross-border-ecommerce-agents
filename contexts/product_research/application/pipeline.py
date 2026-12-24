"""选品调研九步 Pipeline 编排。

按固定顺序执行九个步骤，维护 Pipeline 状态机与共享 LLM 调用预算；
单步失败时降级并继续，趋势下行、利润率不达标或 LLM 预算超限时提前终止。
"""

from __future__ import annotations

from decimal import Decimal

from contexts.product_research.application.dto import (
    PipelineResult,
    StepOutput,
)
from contexts.product_research.application.steps import (
    run_competitor_step,
    run_market_overview_step,
    run_profit_step,
    run_score_step,
    run_trend_step,
)
from contexts.product_research.domain.models import (
    DEFAULT_LLM_MAX_CALLS_PER_RUN,
    Confidence,
    DataSource,
    IntentResult,
    LLMBudgetExceededError,
    PipelineState,
    PipelineStep,
    RunStatus,
    StepStatus,
    StopReason,
    TrendDirection,
    TrendEvaluation,
)
from contexts.product_research.domain.ports import AmazonProductPort, TrendPort
from contexts.product_research.domain.rules import (
    complete_step,
    create_pipeline_state,
    fail_step,
    start_step,
    stop_pipeline,
    trend_stop_reason,
)

# P1 四步暂未接入真实数据源的统一说明
P1_PLACEHOLDER_MESSAGE = "暂未接入数据源"


class Pipeline:
    """选品调研九步 Pipeline。"""

    def __init__(
        self,
        amazon: AmazonProductPort,
        trend: TrendPort,
        *,
        max_llm_calls: int = DEFAULT_LLM_MAX_CALLS_PER_RUN,
    ) -> None:
        """初始化 Pipeline。

        Args:
            amazon: Amazon 数据源端口。
            trend: 趋势数据源端口。
            max_llm_calls: 单次运行 LLM 调用总预算，默认 12。
        """
        self._amazon = amazon
        self._trend = trend
        self._max_llm_calls = max_llm_calls

    def run(
        self, intent_result: IntentResult, *, initial_llm_calls: int = 0
    ) -> PipelineResult:
        """按固定九步顺序执行 Pipeline。

        Args:
            intent_result: 意图识别结果。
            initial_llm_calls: 进入 Pipeline 前已消耗的 LLM 调用次数（如意图识别），
                计入共享预算与结果统计。

        Returns:
            PipelineResult，包含状态机、各步骤输出快照与累计 LLM 调用次数。
        """
        state = create_pipeline_state()
        outputs: dict[PipelineStep, StepOutput] = {}
        used_calls = max(0, initial_llm_calls)

        while state.status is RunStatus.RUNNING:
            step = state.next_pending_step()
            if step is None:
                break
            start_step(state, step)
            try:
                output = self._execute_step(step, intent_result, outputs)
            except LLMBudgetExceededError as exc:
                message = f"LLM 调用预算已用尽：{exc}"
                outputs[step] = failed_step_output(step, message)
                fail_step(state, step, message)
                stop_pipeline_after_end(state, StopReason.LLM_BUDGET_EXCEEDED)
                break
            except Exception as exc:  # 单步失败降级，不中断后续步骤
                message = f"{step.value} 步骤执行失败：{exc}"
                outputs[step] = failed_step_output(step, message)
                fail_step(state, step, message)
                continue

            complete_step(
                state,
                step,
                source=output.source,
                confidence=output.confidence,
                message=output.message,
            )
            outputs[step] = output
            used_calls += output.llm_calls

            if used_calls > self._max_llm_calls:
                stop_pipeline_after_end(state, StopReason.LLM_BUDGET_EXCEEDED)
                break
            reason = self._stop_reason_for(step, output)
            if reason is not None:
                stop_pipeline_after_end(state, reason)
                break

        return PipelineResult(
            intent_result=intent_result,
            state=state,
            outputs=outputs,
            report="",
            llm_calls=used_calls,
        )

    def _execute_step(
        self,
        step: PipelineStep,
        intent_result: IntentResult,
        outputs: dict[PipelineStep, StepOutput],
    ) -> StepOutput:
        """分发并执行单个步骤（委托模块级 execute_step）。"""
        return execute_step(self._amazon, self._trend, step, intent_result, outputs)


    @staticmethod
    def _stop_reason_for(
        step: PipelineStep, output: StepOutput
    ) -> StopReason | None:
        """根据步骤输出判断提前终止原因。"""
        if step is PipelineStep.TREND:
            evaluation = TrendEvaluation(
                direction=TrendDirection(output.data.get("direction", "stable")),
                growth_rate=Decimal(str(output.data.get("growth_rate", 0))),
                confidence=output.confidence or Confidence.LOW,
                available=bool(output.data.get("available", False)),
            )
            return trend_stop_reason(evaluation)
        if step is PipelineStep.PROFIT and output.data.get("meets_target") is False:
            return StopReason.PROFIT_BELOW_TARGET
        return None


def execute_step(
    amazon: AmazonProductPort,
    trend: TrendPort,
    step: PipelineStep,
    intent_result: IntentResult,
    outputs: dict[PipelineStep, StepOutput],
) -> StepOutput:
    """按步骤类型分发并执行单个分析步骤，供 Pipeline 与单工具编排复用。

    Args:
        amazon: Amazon 数据源端口。
        trend: 趋势数据源端口。
        step: 待执行步骤。
        intent_result: 意图识别结果。
        outputs: 已有步骤输出快照（综合评分步骤读取前置结果）。

    Returns:
        该步骤的 StepOutput。

    Raises:
        LLMBudgetExceededError: 步骤内 LLM 调用预算超限。
        Exception: 步骤执行或数据源调用异常，由调用方降级处理。
    """
    if step is PipelineStep.MARKET_OVERVIEW:
        return run_market_overview_step(amazon, intent_result)
    if step is PipelineStep.TREND:
        return run_trend_step(trend, intent_result)
    if step is PipelineStep.COMPETITOR:
        return run_competitor_step(amazon, intent_result)
    if step is PipelineStep.PROFIT:
        return run_profit_step(intent_result)
    if step is PipelineStep.SCORE:
        return run_score_step(outputs, intent_result)
    return _run_p1_placeholder(step, intent_result, outputs)


def stop_pipeline_after_end(state: PipelineState, reason: StopReason) -> None:
    """提前终止 Pipeline；若最后一步刚完成/失败已触发自动完成，则补记为 STOPPED。"""
    if state.status is RunStatus.RUNNING:
        stop_pipeline(state, reason)
    elif state.status is RunStatus.COMPLETED:
        state.status = RunStatus.STOPPED
        state.stop_reason = reason


def failed_step_output(step: PipelineStep, message: str) -> StepOutput:
    """构造步骤失败后的降级输出快照。"""
    return StepOutput(
        step=step,
        status=StepStatus.FAILED,
        source=DataSource.FALLBACK,
        confidence=Confidence.LOW,
        message=message,
        data={"available": False, "message": message},
        llm_calls=0,
    )


def _run_p1_placeholder(
    step: PipelineStep,
    intent_result: IntentResult,
    outputs: dict[PipelineStep, StepOutput],
) -> StepOutput:
    """P1 四个步骤（类目/评论/关键词/供应商）显式降级输出，阶段 5 替换为真实实现。"""
    base: dict[str, object] = {
        "keyword": intent_result.keyword,
        "marketplace": intent_result.marketplace.value,
        "available": False,
        "message": P1_PLACEHOLDER_MESSAGE,
    }
    if step is PipelineStep.CATEGORY:
        data: dict[str, object] = {**base, "category_tree": []}
    elif step is PipelineStep.REVIEW:
        # 竞品步骤产出的 ASIN 传给评论分析（阶段 5 接入评论数据源后使用）
        competitor = outputs.get(PipelineStep.COMPETITOR)
        asins: list[str] = []
        if competitor is not None and competitor.status is StepStatus.COMPLETED:
            asins = [
                str(item.get("asin", ""))
                for item in competitor.data.get("competitors", [])
                if item.get("asin")
            ]
        data = {
            **base,
            "asins": asins,
            "reviews": [],
            "avg_rating": None,
            "rating_distribution": {},
            "sentiment_scores": {},
            "top_praise_points": [],
            "top_pain_points": [],
            "improvement_suggestions": [],
        }
    elif step is PipelineStep.KEYWORD:
        data = {**base, "keywords": []}
    elif step is PipelineStep.SUPPLIER:
        data = {
            **base,
            "suppliers": [],
            "price_range": {"min": None, "max": None},
        }
    else:  # pragma: no cover - 仅 P1 四步进入本函数
        data = dict(base)
    return StepOutput(
        step=step,
        status=StepStatus.COMPLETED,
        source=DataSource.FALLBACK,
        confidence=Confidence.LOW,
        message=P1_PLACEHOLDER_MESSAGE,
        data=data,
        llm_calls=0,
    )

