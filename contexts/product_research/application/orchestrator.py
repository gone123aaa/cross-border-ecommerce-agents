"""选品调研统一编排。

根据意图决定执行路径：完整调研进入九步 Pipeline 并生成报告，单工具意图执行对应步骤，
通用问答直接回答；单工具执行失败或意图识别失败时降级为通用问答。
全程共享同一 LLM 调用预算，超限即停止调用并显式标注原因。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Any

from contexts.product_research.application.dto import (
    ExecutionPath,
    ResearchResult,
    StepOutput,
)
from contexts.product_research.application.intent import recognize_intent
from contexts.product_research.application.pipeline import (
    Pipeline,
    execute_step,
    failed_step_output,
    stop_pipeline_after_end,
)
from contexts.product_research.application.qna import answer_question
from contexts.product_research.application.report import generate_report
from contexts.product_research.domain.models import (
    DEFAULT_LLM_MAX_CALLS_PER_RUN,
    Intent,
    IntentResult,
    LLMBudgetExceededError,
    Marketplace,
    PipelineState,
    PipelineStep,
    StepState,
    StopReason,
)
from contexts.product_research.domain.ports import (
    AmazonProductPort,
    CategoryPort,
    KeywordPort,
    LLMPort,
    ReviewPort,
    SupplierPort,
    TrendPort,
)
from contexts.product_research.domain.rules import (
    build_intent_result,
    complete_step,
    execution_path_for,
    fail_step,
    plan_for_intent,
    start_step,
)


class ProductResearchOrchestrator:
    """选品调研统一编排器：意图识别 → 路由执行 → 结果汇总。"""

    def __init__(
        self,
        llm: LLMPort,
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
        """初始化编排器。

        Args:
            llm: LLM 端口实现。
            amazon: Amazon 数据源端口。
            trend: 趋势数据源端口。
            category: 类目穿透端口。
            review: 评论分析端口。
            keyword: 关键词研究端口。
            supplier: 供应商寻源端口。
            max_llm_calls: 单次请求 LLM 调用总预算，默认 12。
        """
        self._llm = llm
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
        query: str,
        *,
        marketplace: str | Marketplace | None = None,
        language: str | None = None,
        max_llm_calls: int | None = None,
        selected_steps: Sequence[PipelineStep] | None = None,
        overseas_sources: Sequence[str] = (),
        additional_params: Mapping[str, Any] | None = None,
        step_listener: Callable[[PipelineStep, StepOutput], None] | None = None,
        intent_listener: Callable[[IntentResult, ExecutionPath], None] | None = None,
    ) -> ResearchResult:
        """执行一次选品调研请求。

        Args:
            query: 用户原始输入，不能为空。
            marketplace: 调用方显式指定的站点；提供时优先于 LLM 识别结果。
            language: 报告/回答语言；未提供时默认中文。
            max_llm_calls: 本次请求的 LLM 调用上限；未提供时使用构造时的默认值。
            additional_params: 可选显式工具参数，覆盖 LLM 推断的同名参数。
            step_listener: 可选步骤回调（完成/失败/跳过/提前终止时触发）。
            intent_listener: 可选意图识别完成回调（识别后立即通知，供异步运行先落库意图）。

        Returns:
            ResearchResult，包含实际执行路径、状态、输出、报告或回答与说明。

        Raises:
            DomainError: 输入为空或显式站点不受支持（不调用 LLM）。
        """
        # 先校验输入与显式站点，避免无效请求消耗 LLM 调用
        explicit_params = dict(additional_params) if additional_params else {}
        validated = _merge_additional_params(
            build_intent_result(query, Intent.QNA, query, marketplace),
            explicit_params,
        )
        limit = self._max_llm_calls if max_llm_calls is None else max_llm_calls
        limit = max(0, int(limit))

        if limit <= 0:
            return self._budget_only_result(
                validated,
                llm_calls=0,
                language=language,
                message="LLM 调用预算已用尽，本次请求未发起 LLM 调用",
            )

        try:
            recognition = recognize_intent(self._llm, query, marketplace=marketplace)
        except LLMBudgetExceededError as exc:
            return self._budget_only_result(
                validated,
                llm_calls=1,
                language=language,
                message=f"意图识别时 LLM 调用预算已用尽：{exc}",
            )

        intent_result = _merge_additional_params(
            recognition.intent_result, explicit_params
        )
        used_calls = recognition.llm_calls
        messages = [recognition.message] if recognition.message else []
        path = execution_path_for(intent_result.intent)
        if intent_listener is not None:
            intent_listener(intent_result, path)

        if path is ExecutionPath.PIPELINE:
            return self._run_pipeline(
                intent_result,
                used_calls,
                limit,
                language,
                messages,
                selected_steps=selected_steps,
                overseas_sources=tuple(overseas_sources),
                step_listener=step_listener,
            )
        if path is ExecutionPath.SINGLE_STEP:
            return self._run_single_step(
                intent_result,
                used_calls,
                limit,
                language,
                messages,
                step_listener=step_listener,
            )
        return self._run_qna(intent_result, used_calls, limit, language, messages)

    def _budget_only_result(
        self,
        intent_result: IntentResult,
        *,
        llm_calls: int,
        language: str | None,
        message: str,
    ) -> ResearchResult:
        """预算不足时不再调用 LLM，返回降级问答说明。"""
        # remaining=0 保证 answer_question 不会发起 LLM 调用
        qna = answer_question(
            self._llm, intent_result, language=language, remaining_llm_calls=0
        )
        return ResearchResult(
            intent_result=intent_result,
            path=ExecutionPath.QNA,
            state=None,
            outputs={},
            answer=qna.answer,
            llm_calls=llm_calls,
            message=_join_messages([message, qna.message]),
        )

    def _run_pipeline(
        self,
        intent_result: IntentResult,
        used_calls: int,
        limit: int,
        language: str | None,
        messages: list[str],
        *,
        selected_steps: Sequence[PipelineStep] | None = None,
        overseas_sources: tuple[str, ...] = (),
        step_listener: Callable[[PipelineStep, StepOutput], None] | None = None,
    ) -> ResearchResult:
        """执行九步 Pipeline 并调用报告生成。"""
        pipeline_result = Pipeline(
            self._amazon,
            self._trend,
            category=self._category,
            review=self._review,
            keyword=self._keyword,
            supplier=self._supplier,
            overseas=self._overseas,
            max_llm_calls=limit,
        ).run(
            intent_result,
            initial_llm_calls=used_calls,
            selected_steps=(
                frozenset(selected_steps) if selected_steps is not None else None
            ),
            overseas_sources=overseas_sources,
            step_listener=step_listener,
        )
        report_result = generate_report(
            self._llm,
            intent_result,
            pipeline_result.state,
            pipeline_result.outputs,
            language=language,
            remaining_llm_calls=limit - pipeline_result.llm_calls,
        )
        notes = list(messages)
        if report_result.message:
            notes.append(report_result.message)
        return ResearchResult(
            intent_result=intent_result,
            path=ExecutionPath.PIPELINE,
            state=pipeline_result.state,
            outputs=pipeline_result.outputs,
            report=report_result.report,
            llm_calls=pipeline_result.llm_calls + report_result.llm_calls,
            message=_join_messages(notes),
        )

    def _run_qna(
        self,
        intent_result: IntentResult,
        used_calls: int,
        limit: int,
        language: str | None,
        messages: list[str],
    ) -> ResearchResult:
        """调用通用问答并汇总结果。"""
        qna = answer_question(
            self._llm,
            intent_result,
            language=language,
            remaining_llm_calls=limit - used_calls,
        )
        notes = list(messages)
        if qna.message:
            notes.append(qna.message)
        return ResearchResult(
            intent_result=intent_result,
            path=ExecutionPath.QNA,
            state=None,
            outputs={},
            answer=qna.answer,
            llm_calls=used_calls + qna.llm_calls,
            message=_join_messages(notes),
        )

    def _run_single_step(
        self,
        intent_result: IntentResult,
        used_calls: int,
        limit: int,
        language: str | None,
        messages: list[str],
        *,
        step_listener: Callable[[PipelineStep, StepOutput], None] | None = None,
    ) -> ResearchResult:
        """执行单工具步骤；执行失败时降级为通用问答。"""
        step = plan_for_intent(intent_result.intent)[0]
        state = PipelineState(steps=[StepState(step=step)])
        start_step(state, step)
        try:
            output = execute_step(
                self._amazon,
                self._trend,
                self._category,
                self._review,
                self._keyword,
                self._supplier,
                step,
                intent_result,
                {},
            )
        except LLMBudgetExceededError as exc:
            fail_message = f"{step.value} 单工具执行失败：LLM 调用预算已用尽：{exc}"
            failed_output = failed_step_output(step, fail_message)
            fail_step(state, step, fail_message)
            _notify_step(step_listener, step, failed_output)
            stop_pipeline_after_end(state, StopReason.LLM_BUDGET_EXCEEDED)
            return self._degrade_single_step_to_qna(
                intent_result,
                step,
                outputs={step: failed_output},
                state=state,
                reason=f"单工具 {step.value} 执行失败，已降级为通用问答：{exc}",
                used_calls=used_calls,
                limit=limit,
                language=language,
                messages=messages,
                allow_llm_call=False,
            )
        except Exception as exc:  # 单工具失败降级为通用问答，不向上抛出
            fail_message = f"{step.value} 单工具执行失败：{exc}"
            failed_output = failed_step_output(step, fail_message)
            fail_step(state, step, fail_message)
            _notify_step(step_listener, step, failed_output)
            return self._degrade_single_step_to_qna(
                intent_result,
                step,
                outputs={step: failed_output},
                state=state,
                reason=f"单工具 {step.value} 执行失败，已降级为通用问答：{exc}",
                used_calls=used_calls,
                limit=limit,
                language=language,
                messages=messages,
                allow_llm_call=True,
            )

        complete_step(
            state,
            step,
            source=output.source,
            confidence=output.confidence,
            message=output.message,
        )
        _notify_step(step_listener, step, output)
        total_calls = used_calls + output.llm_calls
        notes = list(messages)
        if total_calls > limit:
            stop_pipeline_after_end(state, StopReason.LLM_BUDGET_EXCEEDED)
            notes.append("LLM 调用预算已用尽：单工具执行后累计调用超过上限")
        return ResearchResult(
            intent_result=intent_result,
            path=ExecutionPath.SINGLE_STEP,
            state=state,
            outputs={step: output},
            llm_calls=total_calls,
            message=_join_messages(notes),
        )

    def _degrade_single_step_to_qna(
        self,
        intent_result: IntentResult,
        step: PipelineStep,
        *,
        outputs: dict[PipelineStep, StepOutput],
        state: PipelineState | None,
        reason: str,
        used_calls: int,
        limit: int,
        language: str | None,
        messages: list[str],
        allow_llm_call: bool,
    ) -> ResearchResult:
        """单工具执行失败时降级为通用问答。"""
        remaining = max(0, limit - used_calls) if allow_llm_call else 0
        qna = answer_question(
            self._llm,
            intent_result,
            language=language,
            remaining_llm_calls=remaining,
        )
        notes = [*messages, reason]
        if qna.message:
            notes.append(qna.message)
        return ResearchResult(
            intent_result=intent_result,
            path=ExecutionPath.QNA,
            state=state,
            outputs=outputs,
            answer=qna.answer,
            llm_calls=used_calls + qna.llm_calls,
            message=_join_messages(notes),
        )


def _notify_step(
    listener: Callable[[PipelineStep, StepOutput], None] | None,
    step: PipelineStep,
    output: StepOutput,
) -> None:
    """步骤回调存在时通知监听器。"""
    if listener is not None:
        listener(step, output)


def _merge_additional_params(
    intent_result: IntentResult,
    explicit_params: Mapping[str, Any],
) -> IntentResult:
    """合并显式工具参数（覆盖 LLM 推断的同名参数）；显式为空时原样返回。

    Args:
        intent_result: 意图识别结果。
        explicit_params: 调用方显式传入的附加参数。

    Returns:
        合并后的意图结果。
    """
    if not explicit_params:
        return intent_result
    merged = {**intent_result.additional_params, **explicit_params}
    return replace(intent_result, additional_params=merged)


def _join_messages(messages: list[str]) -> str:
    """用中文分号拼接非空说明，保持空列表返回空字符串。"""
    return "；".join(item for item in messages if item)
