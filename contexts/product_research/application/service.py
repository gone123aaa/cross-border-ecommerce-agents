"""选品调研应用服务：编排一次调研运行并保存/查询运行记录与步骤快照。

本模块只依赖应用层编排器与仓储端口，不导入基础设施实现；
步骤状态、来源与置信度优先取自步骤输出快照，缺失时回退到 Pipeline 状态。
"""

from __future__ import annotations

from uuid import uuid4

from contexts.product_research.application.dto import (
    ResearchResult,
    StepOutput,
)
from contexts.product_research.application.orchestrator import (
    ProductResearchOrchestrator,
)
from contexts.product_research.domain.models import (
    PIPELINE_ORDER,
    Marketplace,
    ResearchRunRecord,
    ResearchRunSummaryRecord,
    ResearchStepRecord,
    RunStatus,
)
from contexts.product_research.domain.ports import ResearchRunRepository


class ProductResearchService:
    """选品调研应用服务：执行编排并落库，提供列表与详情查询。"""

    def __init__(
        self,
        orchestrator: ProductResearchOrchestrator,
        repository: ResearchRunRepository,
    ) -> None:
        """初始化应用服务。

        Args:
            orchestrator: 选品调研统一编排器。
            repository: 运行记录仓储端口实现。
        """
        self._orchestrator = orchestrator
        self._repository = repository

    def create_run(
        self,
        query: str,
        *,
        marketplace: str | Marketplace | None = None,
        language: str | None = None,
        created_by: str,
    ) -> ResearchRunRecord:
        """同步执行一次调研运行并保存结果。

        Args:
            query: 用户输入，空内容或非法站点由编排器抛出 DomainError。
            marketplace: 可选显式站点。
            language: 可选输出语言。
            created_by: 发起用户名。

        Returns:
            保存后的完整运行记录。

        Raises:
            DomainError: 输入为空或站点不受支持。
            ValueError: 持久化违反完整性约束。
        """
        result = self._orchestrator.run(
            query, marketplace=marketplace, language=language
        )
        state = result.state
        record = ResearchRunRecord(
            run_id=str(uuid4()),
            intent_result=result.intent_result,
            path=result.path,
            status=state.status if state is not None else RunStatus.COMPLETED,
            stop_reason=state.stop_reason if state is not None else None,
            steps=_collect_steps(result),
            report=result.report,
            answer=result.answer,
            llm_calls=result.llm_calls,
            message=result.message,
            language=language,
            created_by=created_by,
        )
        return self._repository.save(record)

    def list_runs(
        self, *, page: int, page_size: int
    ) -> tuple[list[ResearchRunSummaryRecord], int]:
        """分页查询运行摘要列表。

        Args:
            page: 页码，从 1 开始。
            page_size: 每页数量。

        Returns:
            摘要列表与总条数。
        """
        return self._repository.list_page(page=page, page_size=page_size)

    def get_run(self, run_id: str) -> ResearchRunRecord | None:
        """按运行 ID 查询完整运行记录。

        Args:
            run_id: 运行 ID。

        Returns:
            完整记录；不存在返回 None。
        """
        return self._repository.get(run_id)


def _collect_steps(result: ResearchResult) -> tuple[ResearchStepRecord, ...]:
    """把编排结果转换为有序步骤快照元组。"""
    if result.state is not None:
        records: list[ResearchStepRecord] = []
        for step_state in result.state.steps:
            output = result.outputs.get(step_state.step)
            if output is not None:
                records.append(_record_from_output(output))
            else:
                records.append(
                    ResearchStepRecord(
                        step=step_state.step,
                        status=step_state.status,
                        source=step_state.source,
                        confidence=step_state.confidence,
                        message=step_state.message,
                        data={},
                        llm_calls=0,
                    )
                )
        return tuple(records)
    if not result.outputs:
        return ()
    # 防御性兜底：状态缺失但存在步骤输出时，按固定 Pipeline 顺序整理
    ordered = [step for step in PIPELINE_ORDER if step in result.outputs]
    ordered.extend(step for step in result.outputs if step not in ordered)
    return tuple(_record_from_output(result.outputs[step]) for step in ordered)


def _record_from_output(output: StepOutput) -> ResearchStepRecord:
    """从步骤输出构造步骤快照，保留完整 data 以便 API 递归转 camelCase。"""
    return ResearchStepRecord(
        step=output.step,
        status=output.status,
        source=output.source,
        confidence=output.confidence,
        message=output.message,
        data=dict(output.data),
        llm_calls=output.llm_calls,
    )
