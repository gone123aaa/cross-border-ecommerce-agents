"""选品调研应用服务：编排一次调研运行并保存/查询运行记录与步骤快照。

本模块只依赖应用层编排器与仓储端口，不导入基础设施实现；
步骤状态、来源与置信度优先取自步骤输出快照，缺失时回退到 Pipeline 状态。
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from uuid import uuid4

from contexts.product_research.application.dto import (
    ResearchResult,
    StepOutput,
)
from contexts.product_research.application.orchestrator import (
    ProductResearchOrchestrator,
)
from contexts.product_research.domain.models import (
    OVERSEAS_SOURCE_KEYS,
    PIPELINE_ORDER,
    SELECTABLE_PIPELINE_STEPS,
    DomainError,
    Marketplace,
    PipelineStep,
    ResearchCacheStats,
    ResearchRunRecord,
    ResearchRunSummaryRecord,
    ResearchStepRecord,
    RunStatus,
)
from contexts.product_research.domain.ports import (
    ResearchCachePort,
    ResearchRunRepository,
)
from contexts.product_research.domain.rules import build_research_cache_key


class ProductResearchService:
    """选品调研应用服务：执行编排并落库，提供列表与详情查询与运行级缓存。"""

    def __init__(
        self,
        orchestrator: ProductResearchOrchestrator,
        repository: ResearchRunRepository,
        *,
        cache: ResearchCachePort | None = None,
        orchestrator_factory: Callable[[str], ProductResearchOrchestrator] | None = None,
        default_data_source: str = "scraper",
    ) -> None:
        """初始化应用服务。

        Args:
            orchestrator: 选品调研统一编排器。
            repository: 运行记录仓储端口实现。
            cache: 可选运行级结果缓存端口；未注入时不启用缓存。
        """
        self._orchestrator = orchestrator
        self._repository = repository
        self._cache = cache
        self._orchestrator_factory = orchestrator_factory
        self._default_data_source = default_data_source

    def create_run(
        self,
        query: str,
        *,
        marketplace: str | Marketplace | None = None,
        language: str | None = None,
        created_by: str,
        force_refresh: bool = False,
        data_source: str | None = None,
        steps: Sequence[str] | None = None,
        overseas_sources: Sequence[str] | None = None,
    ) -> ResearchRunRecord:
        """同步执行一次调研运行并保存结果（命中缓存时新建历史记录并标记 cached）。

        Args:
            query: 用户输入，空内容或非法站点由编排器抛出 DomainError。
            marketplace: 可选显式站点。
            language: 可选输出语言；未提供时默认中文。
            created_by: 发起用户名。
            force_refresh: 是否强制跳过缓存读取并覆盖写入（仅 planner 由接口层校验）。

        Returns:
            保存后的完整运行记录。

        Raises:
            DomainError: 输入为空或站点不受支持。
            ValueError: 持久化违反完整性约束。
        """
        source = (data_source or self._default_data_source or "scraper").strip()
        if source not in ("auto", "okdata", "scraper"):
            raise DomainError(f"不支持的数据源：{source}")
        selected_steps = self._normalize_steps(steps)
        selected_overseas = self._normalize_overseas(overseas_sources)
        if selected_overseas and selected_steps is not None:
            if PipelineStep.MARKET_OVERVIEW not in selected_steps:
                raise DomainError("选择海外补充数据时需要同时选择市场概览")
        options = json.dumps(
            {
                "dataSource": source,
                "steps": (
                    [step.value for step in selected_steps]
                    if selected_steps is not None
                    else None
                ),
                "overseasSources": list(selected_overseas),
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        cache_key = (
            build_research_cache_key(query, marketplace, language, options=options)
            if self._cache is not None
            else None
        )
        if self._cache is not None and cache_key is not None and not force_refresh:
            entry = self._cache.get(cache_key)
            if entry is not None:
                cached_record = _record_from_cache(entry.record, created_by=created_by)
                return self._repository.save(cached_record)

        orchestrator = (
            self._orchestrator_factory(source)
            if self._orchestrator_factory is not None
            else self._orchestrator
        )
        run_kwargs: dict[str, object] = {
            "marketplace": marketplace,
            "language": language,
        }
        if selected_steps is not None:
            run_kwargs["selected_steps"] = selected_steps
        if selected_overseas:
            run_kwargs["overseas_sources"] = selected_overseas
        result = orchestrator.run(query, **run_kwargs)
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
        saved = self._repository.save(record)
        if self._cache is not None and cache_key is not None:
            self._cache.set(cache_key, saved)
        return saved

    @staticmethod
    def _normalize_steps(steps: Sequence[str] | None) -> tuple[PipelineStep, ...] | None:
        """校验用户选择的步骤；None 表示全部核心步骤。"""
        if steps is None:
            return None
        allowed = {step.value: step for step in SELECTABLE_PIPELINE_STEPS}
        selected: list[PipelineStep] = []
        for raw in steps:
            key = str(raw).strip()
            if key not in allowed:
                raise DomainError(f"不支持的分析维度：{key}")
            if allowed[key] not in selected:
                selected.append(allowed[key])
        return tuple(selected)

    @staticmethod
    def _normalize_overseas(sources: Sequence[str] | None) -> tuple[str, ...]:
        """校验海外补充数据源列表。"""
        if not sources:
            return ()
        selected: list[str] = []
        for raw in sources:
            key = str(raw).strip()
            if key not in OVERSEAS_SOURCE_KEYS:
                raise DomainError(f"不支持的海外数据源：{key}")
            if key not in selected:
                selected.append(key)
        return tuple(selected)

    def clear_cache(self) -> int:
        """清空运行级结果缓存并返回清除条数；未启用缓存时返回 0。"""
        if self._cache is None:
            return 0
        return self._cache.clear()

    def cache_stats(self) -> ResearchCacheStats:
        """返回缓存统计；未启用缓存时返回全 0 统计。"""
        if self._cache is None:
            return ResearchCacheStats(entries=0, hits=0, misses=0, ttl_hours=0)
        return self._cache.stats()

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


def _record_from_cache(
    cached: ResearchRunRecord,
    *,
    created_by: str,
) -> ResearchRunRecord:
    """把缓存快照复制为一条新的运行记录（新 runId、当前发起人、cached=True、本次 LLM 调用 0）。"""
    return ResearchRunRecord(
        run_id=str(uuid4()),
        intent_result=cached.intent_result,
        path=cached.path,
        status=cached.status,
        stop_reason=cached.stop_reason,
        steps=cached.steps,
        report=cached.report,
        answer=cached.answer,
        llm_calls=0,
        message=cached.message,
        language=cached.language,
        created_by=created_by,
        cached=True,
    )
