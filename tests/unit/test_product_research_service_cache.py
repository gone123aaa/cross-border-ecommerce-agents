"""选品调研应用服务缓存单元测试：命中新建历史、参数隔离、过期、强制刷新与清理。"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from contexts.product_research.application.dto import (
    ExecutionPath,
    ResearchResult,
    StepOutput,
)
from contexts.product_research.application.service import ProductResearchService
from contexts.product_research.domain.models import (
    Confidence,
    DataSource,
    Intent,
    IntentResult,
    Marketplace,
    PipelineState,
    PipelineStep,
    ResearchRunRecord,
    ResearchRunSummaryRecord,
    RunStatus,
    StepState,
    StepStatus,
)
from contexts.product_research.infrastructure.memory_cache import MemoryResearchCache

BASE_TIME = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)


class _Clock:
    def __init__(self, current: datetime = BASE_TIME) -> None:
        self.current = current

    def __call__(self) -> datetime:
        return self.current

    def advance(self, **kwargs: float) -> None:
        self.current += timedelta(**kwargs)


class _Repo:
    """内存仓储替身：模拟保存后回填时间戳并保留历史记录。"""

    def __init__(self, clock: _Clock) -> None:
        self._clock = clock
        self.records: list[ResearchRunRecord] = []

    def save(self, record: ResearchRunRecord) -> ResearchRunRecord:
        now = self._clock()
        saved = replace(record, created_at=now, updated_at=now)
        self.records.append(saved)
        return saved

    def get(self, run_id: str) -> ResearchRunRecord | None:
        for record in self.records:
            if record.run_id == run_id:
                return record
        return None

    def list_page(
        self, *, page: int, page_size: int
    ) -> tuple[list[ResearchRunSummaryRecord], int]:
        return [], len(self.records)


class _Orchestrator:
    """编排器替身：每次调用生成序号不同的报告，记录调用参数。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, Any, Any]] = []
        self.counter = 0
        self.raise_error: Exception | None = None

    def run(
        self,
        query: str,
        *,
        marketplace: Any = None,
        language: Any = None,
    ) -> ResearchResult:
        self.calls.append((query, marketplace, language))
        if self.raise_error is not None:
            raise self.raise_error
        self.counter += 1
        resolved = Marketplace(marketplace or "US")
        intent_result = IntentResult(
            query=query,
            intent=Intent.FULL_PIPELINE,
            keyword=query,
            marketplace=resolved,
            additional_params={},
        )
        output = StepOutput(
            step=PipelineStep.MARKET_OVERVIEW,
            status=StepStatus.COMPLETED,
            source=DataSource.LIVE,
            confidence=Confidence.HIGH,
            message="",
            data={"available": True, "seq": self.counter},
            llm_calls=0,
        )
        state = PipelineState(
            steps=[
                StepState(
                    step=PipelineStep.MARKET_OVERVIEW,
                    status=StepStatus.COMPLETED,
                    source=DataSource.LIVE,
                    confidence=Confidence.HIGH,
                    message="",
                )
            ],
            status=RunStatus.COMPLETED,
        )
        return ResearchResult(
            intent_result=intent_result,
            path=ExecutionPath.PIPELINE,
            state=state,
            outputs={PipelineStep.MARKET_OVERVIEW: output},
            report=f"# 报告 {self.counter}",
            llm_calls=3,
            message="",
        )


class _QnaOrchestrator(_Orchestrator):
    """问答路径编排器替身。"""

    def run(
        self,
        query: str,
        *,
        marketplace: Any = None,
        language: Any = None,
    ) -> ResearchResult:
        self.calls.append((query, marketplace, language))
        if self.raise_error is not None:
            raise self.raise_error
        self.counter += 1
        return ResearchResult(
            intent_result=IntentResult(
                query=query,
                intent=Intent.QNA,
                keyword=query,
                marketplace=Marketplace(marketplace or "US"),
                additional_params={},
            ),
            path=ExecutionPath.QNA,
            state=None,
            outputs={},
            report="",
            answer=f"回答 {self.counter}",
            llm_calls=2,
            message="",
        )


def _make_service(
    *,
    orchestrator: _Orchestrator | None = None,
    with_cache: bool = True,
) -> tuple[ProductResearchService, _Orchestrator, _Repo, _Clock, MemoryResearchCache | None]:
    clock = _Clock()
    repo = _Repo(clock)
    orch = orchestrator or _Orchestrator()
    cache = MemoryResearchCache(ttl_hours=6, now=clock) if with_cache else None
    service = ProductResearchService(
        orchestrator=orch,  # type: ignore[arg-type]
        repository=repo,  # type: ignore[arg-type]
        cache=cache,
    )
    return service, orch, repo, clock, cache


def test_second_identical_request_hits_cache_and_creates_new_history_record() -> None:
    """相同参数第二次调用命中缓存：不调编排器，但新建历史记录并标记 cached。"""
    service, orch, repo, _, cache = _make_service()

    first = service.create_run("宠物饮水机", marketplace="US", language="zh", created_by="planner")
    second = service.create_run(
        "  宠物饮水机  ", marketplace="US", language="zh", created_by="buyer"
    )

    assert len(orch.calls) == 1
    assert first.cached is False
    assert first.llm_calls == 3
    assert second.cached is True
    assert second.run_id != first.run_id
    assert second.created_by == "buyer"
    assert second.llm_calls == 0
    assert second.report == first.report
    assert second.steps == first.steps
    assert second.intent_result == first.intent_result
    assert len(repo.records) == 2
    assert cache is not None
    stats = cache.stats()
    assert stats.entries == 1
    assert stats.hits == 1


def test_default_marketplace_us_and_blank_language_share_cache_entry() -> None:
    """未传站点与显式 US、空语言等价，共享同一缓存条目。"""
    service, orch, _, _, _ = _make_service()

    first = service.create_run("宠物饮水机", created_by="planner")
    second = service.create_run("宠物饮水机", marketplace="us", language="  ", created_by="buyer")

    assert len(orch.calls) == 1
    assert first.cached is False
    assert second.cached is True


def test_different_params_miss_cache() -> None:
    """查询、站点或语言任一不同均未命中缓存。"""
    service, orch, _, _, _ = _make_service()

    service.create_run("宠物饮水机", marketplace="US", language="zh", created_by="planner")
    service.create_run("宠物饮水机 2", marketplace="US", language="zh", created_by="planner")
    service.create_run("宠物饮水机", marketplace="UK", language="zh", created_by="planner")
    service.create_run("宠物饮水机", marketplace="US", language="en", created_by="planner")

    assert len(orch.calls) == 4


def test_force_refresh_bypasses_cache_and_overwrites_entry() -> None:
    """force_refresh 跳过缓存重新执行并覆盖缓存，后续普通请求命中新结果。"""
    service, orch, repo, _, cache = _make_service()

    first = service.create_run("宠物饮水机", created_by="planner")
    refreshed = service.create_run("宠物饮水机", created_by="planner", force_refresh=True)
    third = service.create_run("宠物饮水机", created_by="buyer")

    assert len(orch.calls) == 2
    assert first.cached is False
    assert refreshed.cached is False
    assert refreshed.run_id != first.run_id
    assert refreshed.report == "# 报告 2"
    assert refreshed.llm_calls == 3
    assert third.cached is True
    assert third.report == "# 报告 2"
    assert third.run_id not in {first.run_id, refreshed.run_id}
    assert len(repo.records) == 3
    assert cache is not None
    assert cache.stats().hits == 1
    assert cache.stats().entries == 1


def test_expired_cache_recomputes_after_six_hours() -> None:
    """到达 6 小时 TTL 后缓存失效，再次调用重新执行编排。"""
    service, orch, repo, clock, _ = _make_service()

    first = service.create_run("宠物饮水机", created_by="planner")
    clock.advance(hours=6)
    second = service.create_run("宠物饮水机", created_by="planner")

    assert len(orch.calls) == 2
    assert first.cached is False
    assert second.cached is False
    assert second.report == "# 报告 2"
    assert second.llm_calls == 3
    assert len(repo.records) == 2


def test_qna_result_is_cached_and_marked_cached() -> None:
    """问答路径同样走运行级缓存，命中时保留回答且本次 LLM 调用为 0。"""
    service, orch, _, _, _ = _make_service(orchestrator=_QnaOrchestrator())

    first = service.create_run("怎么选品", created_by="planner")
    second = service.create_run("怎么选品", created_by="buyer")

    assert len(orch.calls) == 1
    assert first.answer == "回答 1"
    assert first.cached is False
    assert second.cached is True
    assert second.answer == "回答 1"
    assert second.llm_calls == 0


def test_clear_cache_and_stats_with_and_without_cache() -> None:
    """清理缓存返回清除条数并重置条目统计；未注入缓存时缓存操作安全返回空结果。"""
    service, _, _, _, cache = _make_service()
    service.create_run("宠物饮水机", created_by="planner")
    service.create_run("宠物饮水机", created_by="planner")

    assert cache is not None
    assert service.cache_stats().entries == 1
    assert service.cache_stats().hits == 1
    assert service.clear_cache() == 1
    assert service.cache_stats().entries == 0

    no_cache_service, orch, _, _, _ = _make_service(with_cache=False)
    no_cache_service.create_run("宠物饮水机", created_by="planner")
    no_cache_service.create_run("宠物饮水机", created_by="planner")
    assert len(orch.calls) == 2
    assert no_cache_service.cache_stats().entries == 0
    assert no_cache_service.cache_stats().ttl_hours == 0
    assert no_cache_service.clear_cache() == 0


def test_cache_hit_does_not_call_orchestrator_even_if_it_would_fail() -> None:
    """命中缓存时不触碰编排器，避免重复外部/LLM 调用与潜在异常。"""
    service, orch, _, _, _ = _make_service()
    first = service.create_run("宠物饮水机", created_by="planner")
    orch.raise_error = RuntimeError("should not be called")

    second = service.create_run("宠物饮水机", created_by="planner")
    assert second.cached is True
    assert second.report == first.report
