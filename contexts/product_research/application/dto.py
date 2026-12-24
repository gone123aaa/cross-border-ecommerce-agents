"""选品调研应用层结果对象（DTO）。

定义步骤输出快照、Pipeline 结果、通用问答结果与统一路由结果，
供编排层返回、后续接口层序列化与持久化层保存 JSON 快照。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from contexts.product_research.domain.models import (
    Confidence,
    DataSource,
    ExecutionPath,
    IntentResult,
    PipelineState,
    PipelineStep,
    StepStatus,
)


@dataclass(frozen=True)
class StepOutput:
    """单个分析步骤的输出快照。

    Attributes:
        step: 步骤标识。
        status: 步骤状态。
        source: 数据来源（live/fallback 等）。
        confidence: 置信度；未评估时为 None。
        message: 说明（含降级原因）。
        data: 步骤结构化结果数据。
        llm_calls: 本步骤消耗的 LLM 调用次数。
    """

    step: PipelineStep
    status: StepStatus
    source: DataSource = DataSource.NONE
    confidence: Confidence | None = None
    message: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    llm_calls: int = 0


@dataclass(frozen=True)
class PipelineResult:
    """一次 Pipeline 执行结果。

    Attributes:
        intent_result: 意图识别结果。
        state: Pipeline 运行状态（含各步状态、终止原因）。
        outputs: 各步骤输出快照。
        report: Markdown 报告。
        llm_calls: 本次 Pipeline 消耗的 LLM 调用次数。
    """

    intent_result: IntentResult
    state: PipelineState
    outputs: dict[PipelineStep, StepOutput]
    report: str = ""
    llm_calls: int = 0


@dataclass(frozen=True)
class ReportResult:
    """一次报告生成的结果。

    Attributes:
        report: Markdown 报告文本（LLM 生成或降级汇总）。
        llm_calls: 本阶段消耗的 LLM 调用次数（调用失败也计入 1 次）。
        degraded: 是否因 LLM 失败/输出无法解析/预算不足而降级。
        message: 降级说明；正常时为空字符串。
    """

    report: str
    llm_calls: int = 0
    degraded: bool = False
    message: str = ""


@dataclass(frozen=True)
class QnaResult:
    """通用问答结果。

    Attributes:
        intent_result: 意图识别结果。
        answer: 回答文本。
        llm_calls: 消耗的 LLM 调用次数。
        degraded: 是否因 LLM 不可用/超限而降级为说明文本。
        message: 降级说明。
    """

    intent_result: IntentResult
    answer: str
    llm_calls: int = 0
    degraded: bool = False
    message: str = ""


@dataclass(frozen=True)
class IntentRecognition:
    """意图识别结果（含降级状态与 LLM 调用次数）。

    Attributes:
        intent_result: 归一化后的意图结果。
        llm_calls: 本次识别发起的 LLM 调用次数（失败也计入 1 次）。
        degraded: 是否因解析失败、站点不支持或 LLM 异常而降级。
        message: 降级说明；正常时为空字符串。
    """

    intent_result: IntentResult
    llm_calls: int = 0
    degraded: bool = False
    message: str = ""


@dataclass(frozen=True)
class ResearchResult:
    """意图路由后的统一结果。

    Attributes:
        intent_result: 意图识别结果。
        path: 实际执行路径。
        state: Pipeline 运行状态；纯问答路径为 None（单工具降级保留单步状态）。
        outputs: 步骤输出快照。
        report: Markdown 报告（Pipeline 路径）。
        answer: 回答文本（问答或单工具降级问答路径）。
        llm_calls: 本次请求消耗的 LLM 调用次数。
        message: 补充说明（如降级原因）。
    """

    intent_result: IntentResult
    path: ExecutionPath
    state: PipelineState | None = None
    outputs: dict[PipelineStep, StepOutput] = field(default_factory=dict)
    report: str = ""
    answer: str = ""
    llm_calls: int = 0
    message: str = ""
