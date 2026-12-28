"""选品调研九步 Pipeline 编排。

按固定顺序执行九个步骤，维护 Pipeline 状态机与共享 LLM 调用预算；
单步失败时降级并继续，趋势下行、利润率不达标或 LLM 预算超限时提前终止。
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal

from contexts.product_research.application.dto import (
    PipelineResult,
    StepOutput,
)
from contexts.product_research.application.steps import (
    run_category_step,
    run_competitor_step,
    run_keyword_step,
    run_market_overview_step,
    run_profit_step,
    run_review_step,
    run_score_step,
    run_supplier_step,
    run_trend_step,
)
from contexts.product_research.domain.models import (
    DEFAULT_LLM_MAX_CALLS_PER_RUN,
    SELECTABLE_PIPELINE_STEPS,
    Confidence,
    DataSource,
    DomainError,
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
from contexts.product_research.domain.ports import (
    AmazonProductPort,
    CategoryPort,
    KeywordPort,
    ReviewPort,
    SupplierPort,
    TrendPort,
)
from contexts.product_research.domain.rules import (
    complete_step,
    create_pipeline_state,
    fail_step,
    skip_step,
    start_step,
    stop_pipeline,
    trend_stop_reason,
)


class Pipeline:
    """选品调研九步 Pipeline。"""

    def __init__(
        self,
        amazon: AmazonProductPort,
        trend: TrendPort,
        *,
        category: CategoryPort,
        review: ReviewPort,
        keyword: KeywordPort,
        supplier: SupplierPort,
        overseas: object | None = None,
        max_llm_calls: int = DEFAULT_LLM_MAX_CALLS_PER_RUN,
    ) -> None:
        """初始化 Pipeline。

        Args:
            amazon: Amazon 数据源端口。
            trend: 趋势数据源端口。
            category: 类目穿透端口。
            review: 评论分析端口。
            keyword: 关键词研究端口。
            supplier: 供应商寻源端口。
            max_llm_calls: 单次运行 LLM 调用总预算，默认 12。
        """
        self._amazon = amazon
        self._trend = trend
        self._category = category
        self._review = review
        self._keyword = keyword
        self._supplier = supplier
        self._overseas = overseas
        self._max_llm_calls = max_llm_calls

    def run(
        self,
        intent_result: IntentResult,
        *,
        initial_llm_calls: int = 0,
        selected_steps: frozenset[PipelineStep] | None = None,
        overseas_sources: tuple[str, ...] = (),
        step_listener: Callable[[PipelineStep, StepOutput], None] | None = None,
    ) -> PipelineResult:
        """按固定九步顺序执行 Pipeline。

        Args:
            intent_result: 意图识别结果。
            initial_llm_calls: 进入 Pipeline 前已消耗的 LLM 调用次数（如意图识别），
                计入共享预算与结果统计。
            selected_steps: 可选步骤子集；未选中的可跳过步骤标记 skipped。
            overseas_sources: 海外补充数据源键列表。
            step_listener: 可选步骤回调（每步完成/失败/跳过/提前终止时调用），
                用于后台运行增量持久化步骤快照。

        Returns:
            PipelineResult，包含状态机、各步骤输出快照与累计 LLM 调用次数。
        """
        state = create_pipeline_state()
        outputs: dict[PipelineStep, StepOutput] = {}
        emitted: set[PipelineStep] = set()
        used_calls = max(0, initial_llm_calls)

        while state.status is RunStatus.RUNNING:
            step = state.next_pending_step()
            if step is None:
                break
            if (
                selected_steps is not None
                and step in SELECTABLE_PIPELINE_STEPS
                and step not in selected_steps
            ):
                skip_step(state, step, "未选择该分析维度")
                _notify_step(
                    step_listener,
                    step,
                    _skipped_step_output(step, "未选择该分析维度"),
                )
                emitted.add(step)
                continue
            start_step(state, step)
            try:
                output = self._execute_step(
                    step, intent_result, outputs, overseas_sources=overseas_sources
                )
            except LLMBudgetExceededError as exc:
                message = f"LLM 调用预算已用尽：{exc}"
                failed_output = failed_step_output(step, message)
                outputs[step] = failed_output
                fail_step(state, step, message)
                _notify_step(step_listener, step, failed_output)
                emitted.add(step)
                stop_pipeline_after_end(state, StopReason.LLM_BUDGET_EXCEEDED)
                _notify_skipped_after_stop(state, step_listener, emitted)
                break
            except Exception as exc:  # 单步失败降级，不中断后续步骤
                message = f"{step.value} 步骤执行失败：{exc}"
                failed_output = failed_step_output(step, message)
                outputs[step] = failed_output
                fail_step(state, step, message)
                _notify_step(step_listener, step, failed_output)
                emitted.add(step)
                continue

            complete_step(
                state,
                step,
                source=output.source,
                confidence=output.confidence,
                message=output.message,
            )
            outputs[step] = output
            _notify_step(step_listener, step, output)
            emitted.add(step)
            used_calls += output.llm_calls

            if used_calls > self._max_llm_calls:
                stop_pipeline_after_end(state, StopReason.LLM_BUDGET_EXCEEDED)
                _notify_skipped_after_stop(state, step_listener, emitted)
                break
            reason = self._stop_reason_for(step, output)
            if reason is not None:
                stop_pipeline_after_end(state, reason)
                _notify_skipped_after_stop(state, step_listener, emitted)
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
        *,
        overseas_sources: tuple[str, ...] = (),
    ) -> StepOutput:
        """分发并执行单个步骤（委托模块级 execute_step）。"""
        return execute_step(
            self._amazon,
            self._trend,
            self._category,
            self._review,
            self._keyword,
            self._supplier,
            step,
            intent_result,
            outputs,
            overseas=self._overseas,
            overseas_sources=overseas_sources,
        )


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
    category: CategoryPort,
    review: ReviewPort,
    keyword: KeywordPort,
    supplier: SupplierPort,
    step: PipelineStep,
    intent_result: IntentResult,
    outputs: dict[PipelineStep, StepOutput],
    *,
    overseas: object | None = None,
    overseas_sources: tuple[str, ...] = (),
) -> StepOutput:
    """按步骤类型分发并执行单个分析步骤，供 Pipeline 与单工具编排复用。

    Args:
        amazon: Amazon 数据源端口。
        trend: 趋势数据源端口。
        category: 类目穿透端口。
        review: 评论分析端口。
        keyword: 关键词研究端口。
        supplier: 供应商寻源端口。
        step: 待执行步骤。
        intent_result: 意图识别结果。
        outputs: 已有步骤输出快照（综合评分步骤读取前置结果）。

    Returns:
        该步骤的 StepOutput。

    Raises:
        DomainError: 步骤类型不在支持的九步范围内。
        LLMBudgetExceededError: 步骤内 LLM 调用预算超限。
        Exception: 步骤执行或数据源调用异常，由调用方降级处理。
    """
    if step is PipelineStep.MARKET_OVERVIEW:
        if overseas is not None and overseas_sources:
            return run_market_overview_step(
                amazon,
                intent_result,
                overseas=overseas,
                overseas_sources=overseas_sources,
            )
        return run_market_overview_step(amazon, intent_result)
    if step is PipelineStep.TREND:
        return run_trend_step(trend, intent_result)
    if step is PipelineStep.CATEGORY:
        return run_category_step(category, intent_result)
    if step is PipelineStep.COMPETITOR:
        return run_competitor_step(amazon, intent_result)
    if step is PipelineStep.REVIEW:
        return run_review_step(review, intent_result, outputs)
    if step is PipelineStep.KEYWORD:
        return run_keyword_step(keyword, intent_result)
    if step is PipelineStep.PROFIT:
        return run_profit_step(intent_result)
    if step is PipelineStep.SUPPLIER:
        return run_supplier_step(supplier, intent_result)
    if step is PipelineStep.SCORE:
        return run_score_step(outputs, intent_result)
    raise DomainError(f"不支持的步骤：{step.value}")


def stop_pipeline_after_end(state: PipelineState, reason: StopReason) -> None:
    """提前终止 Pipeline；若最后一步刚完成/失败已触发自动完成，则补记为 STOPPED。"""
    if state.status is RunStatus.RUNNING:
        stop_pipeline(state, reason)
    elif state.status is RunStatus.COMPLETED:
        state.status = RunStatus.STOPPED
        state.stop_reason = reason


def _notify_step(
    listener: Callable[[PipelineStep, StepOutput], None] | None,
    step: PipelineStep,
    output: StepOutput,
) -> None:
    """步骤回调存在时通知监听器（无监听器时不做任何事）。"""
    if listener is not None:
        listener(step, output)


def _skipped_step_output(step: PipelineStep, message: str) -> StepOutput:
    """构造跳过步骤的步骤快照输出（source=none、无置信度与数据）。"""
    return StepOutput(
        step=step,
        status=StepStatus.SKIPPED,
        source=DataSource.NONE,
        confidence=None,
        message=message,
        data={},
        llm_calls=0,
    )


def _notify_skipped_after_stop(
    state: PipelineState,
    listener: Callable[[PipelineStep, StepOutput], None] | None,
    emitted: set[PipelineStep],
) -> None:
    """提前终止后把刚被标记 skipped 且尚未回调的步骤通知监听器。"""
    if listener is None:
        return
    for item in state.steps:
        if item.status is StepStatus.SKIPPED and item.step not in emitted:
            _notify_step(listener, item.step, _skipped_step_output(item.step, item.message))
            emitted.add(item.step)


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

