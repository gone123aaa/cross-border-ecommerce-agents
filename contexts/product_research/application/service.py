"""选品调研应用服务：编排一次调研运行并保存/查询运行记录与步骤快照。

本模块只依赖应用层编排器与仓储端口，不导入基础设施实现；
步骤状态、来源与置信度优先取自步骤输出快照，缺失时回退到 Pipeline 状态。
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any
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
    Intent,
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
from contexts.product_research.domain.rules import (
    build_intent_result,
    build_research_cache_key,
    execution_path_for,
)


@dataclass(frozen=True)
class ResearchRunPlan:
    """后台异步执行选品调研运行所需的不可变执行计划。"""

    query: str
    marketplace: str | Marketplace | None
    language: str | None
    source: str
    selected_steps: tuple[PipelineStep, ...] | None
    selected_overseas: tuple[str, ...]
    additional_params: dict[str, Any] | None
    cache_key: str | None
    created_by: str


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
        additional_params: Mapping[str, Any] | None = None,
    ) -> ResearchRunRecord:
        """同步执行一次调研运行并保存结果（缓存命中直接返回缓存副本，等价 start_run+execute_run）。

        Args:
            query: 用户输入，空内容或非法站点由校验抛出 DomainError。
            marketplace: 可选显式站点。
            language: 可选输出语言；未提供时默认中文。
            created_by: 发起用户名。
            force_refresh: 是否强制跳过缓存读取并覆盖写入（仅 planner 由接口层校验）。
            additional_params: 可选显式工具参数（已由接口层校验），仅非空时参与缓存键。

        Returns:
            保存后的完整运行记录。

        Raises:
            DomainError: 输入为空或站点不受支持。
            ValueError: 持久化违反完整性约束。
        """
        record, plan = self.start_run(
            query,
            marketplace=marketplace,
            language=language,
            created_by=created_by,
            force_refresh=force_refresh,
            data_source=data_source,
            steps=steps,
            overseas_sources=overseas_sources,
            additional_params=additional_params,
        )
        if plan is None:
            return record
        return self.execute_run(record.run_id, plan)

    def start_run(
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
        additional_params: Mapping[str, Any] | None = None,
    ) -> tuple[ResearchRunRecord, ResearchRunPlan | None]:
        """创建运行：缓存命中时同步返回 completed 记录；未命中时保存 running 记录并返回执行计划。

        Args:
            query: 用户输入，空内容或站点不受支持时抛 DomainError。
            marketplace: 可选显式站点。
            language: 可选输出语言。
            created_by: 发起用户名。
            force_refresh: 是否跳过缓存读取（仍会在完成后写入缓存）。
            data_source: 数据源选项 auto/okdata/scraper。
            steps: 可选分析维度子集。
            overseas_sources: 可选海外补充数据源。
            additional_params: 可选显式工具参数。

        Returns:
            (运行记录, 执行计划)；缓存命中时执行计划为 None，记录状态为 completed 且 cached=True。

        Raises:
            DomainError: 输入为空、站点不支持或选项非法。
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
        normalized_additional = _normalize_additional_params(additional_params)
        options_payload: dict[str, Any] = {
            "dataSource": source,
            "steps": (
                [step.value for step in selected_steps]
                if selected_steps is not None
                else None
            ),
            "overseasSources": list(selected_overseas),
        }
        # 仅非空显式参数才加入 options，保证不传时缓存键与既有行为完全一致
        if normalized_additional is not None:
            options_payload["additionalParams"] = _cache_safe_params(
                normalized_additional
            )
        options = json.dumps(
            options_payload,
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
                return self._repository.save(cached_record), None
        # 同步校验 query 与站点，避免非法请求创建 running 记录
        placeholder = build_intent_result(query, Intent.QNA, query, marketplace)
        running = ResearchRunRecord(
            run_id=str(uuid4()),
            intent_result=placeholder,
            path=execution_path_for(placeholder.intent),
            status=RunStatus.RUNNING,
            stop_reason=None,
            steps=(),
            report="",
            answer="",
            llm_calls=0,
            message="",
            language=language,
            created_by=created_by,
        )
        saved = self._repository.save(running)
        plan = ResearchRunPlan(
            query=query,
            marketplace=marketplace,
            language=language,
            source=source,
            selected_steps=selected_steps,
            selected_overseas=selected_overseas,
            additional_params=normalized_additional,
            cache_key=cache_key,
            created_by=created_by,
        )
        return saved, plan

    def execute_run(self, run_id: str, plan: ResearchRunPlan) -> ResearchRunRecord:
        """执行已创建的 running 运行：逐步回调写库，完成后更新终态并写入缓存。

        Args:
            run_id: 已保存的 running 运行 ID。
            plan: start_run 返回的执行计划。

        Returns:
            更新终态后的运行记录。
        """
        def _on_step(step: PipelineStep, output: StepOutput) -> None:
            """步骤完成后立即增量写库，供 GET 详情实时读取。"""
            self._repository.append_step(run_id, _record_from_output(output))

        def _on_intent(intent_result: Any, path: Any) -> None:
            """意图识别完成后立即写回运行记录，避免运行中展示占位意图。"""
            current = self._repository.get(run_id)
            if current is None:
                return
            self._repository.update_run(
                replace(current, intent_result=intent_result, path=path)
            )

        run_kwargs: dict[str, object] = {
            "marketplace": plan.marketplace,
            "language": plan.language,
            "step_listener": _on_step,
            "intent_listener": _on_intent,
        }
        if plan.selected_steps is not None:
            run_kwargs["selected_steps"] = plan.selected_steps
        if plan.selected_overseas:
            run_kwargs["overseas_sources"] = plan.selected_overseas
        if plan.additional_params is not None:
            run_kwargs["additional_params"] = plan.additional_params
        try:
            orchestrator = (
                self._orchestrator_factory(plan.source)
                if self._orchestrator_factory is not None
                else self._orchestrator
            )
            result = orchestrator.run(plan.query, **run_kwargs)
        except Exception as exc:
            failed = mark_run_failed(self._repository, run_id, exc)
            if failed is None:
                raise
            return failed
        state = result.state
        record = ResearchRunRecord(
            run_id=run_id,
            intent_result=result.intent_result,
            path=result.path,
            status=state.status if state is not None else RunStatus.COMPLETED,
            stop_reason=state.stop_reason if state is not None else None,
            steps=_collect_steps(result),
            report=result.report,
            answer=result.answer,
            llm_calls=result.llm_calls,
            message=result.message,
            language=plan.language,
            created_by=plan.created_by,
        )
        saved = self._repository.update_run(record)
        if self._cache is not None and plan.cache_key is not None:
            self._cache.set(plan.cache_key, saved)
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

    def delete_run(self, run_id: str) -> bool:
        """删除指定运行记录及其步骤快照；不存在返回 False，运行中拒绝删除。

        Args:
            run_id: 运行 ID。

        Returns:
            删除成功返回 True；记录不存在返回 False。

        Raises:
            DomainError: 运行仍在执行中。
        """
        record = self._repository.get(run_id)
        if record is None:
            return False
        if record.status is RunStatus.RUNNING:
            raise DomainError("运行中的调研记录不可删除，请等待完成")
        return self._repository.delete(run_id)


def mark_run_failed(
    repository: ResearchRunRepository,
    run_id: str,
    error: Exception | str,
) -> ResearchRunRecord | None:
    """把运行标记为 failed 并写入失败原因；记录不存在时返回 None。

    Args:
        repository: 运行记录仓储。
        run_id: 运行 ID。
        error: 异常对象或错误说明文本。

    Returns:
        更新后的失败记录；运行不存在时返回 None。
    """
    current = repository.get(run_id)
    if current is None:
        return None
    reason = error if isinstance(error, str) else f"调研执行失败：{error}"
    return repository.update_run(
        replace(current, status=RunStatus.FAILED, message=reason)
    )


def _normalize_additional_params(
    params: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    """去除空值并返回新的附加参数字典；全部为空时返回 None。

    Args:
        params: 显式工具参数映射。

    Returns:
        规范化后的非空字典或 None。
    """
    if not params:
        return None
    cleaned: dict[str, Any] = {}
    for key, value in params.items():
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        if isinstance(value, (list, tuple)) and not value:
            continue
        cleaned[key] = value
    return cleaned or None


def _cache_safe_params(params: Mapping[str, Any]) -> dict[str, Any]:
    """把附加参数转为缓存键稳定可比较的 JSON 值（数值统一为规范字符串）。"""
    return {key: _cache_safe_value(value) for key, value in params.items()}


def _cache_safe_value(value: Any) -> Any:
    """递归规范化缓存键值：数值转十进制规范字符串，列表递归处理。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return format(Decimal(str(value)).normalize(), "f")
    if isinstance(value, (list, tuple)):
        return [_cache_safe_value(item) for item in value]
    return value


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
