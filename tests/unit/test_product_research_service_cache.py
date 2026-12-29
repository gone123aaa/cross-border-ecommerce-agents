"""选品调研应用服务缓存单元测试：命中新建历史、参数隔离、过期、强制刷新与清理。"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy.exc import IntegrityError, OperationalError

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
from contexts.product_research.domain.rules import build_research_cache_key
from contexts.product_research.infrastructure.memory_cache import MemoryResearchCache
from contexts.product_research.infrastructure.repositories import _commit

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

    def update_run(self, record: ResearchRunRecord) -> ResearchRunRecord:
        for index, existing in enumerate(self.records):
            if existing.run_id == record.run_id:
                updated = replace(
                    record,
                    created_at=existing.created_at,
                    updated_at=self._clock(),
                )
                self.records[index] = updated
                return updated
        saved = replace(record, updated_at=self._clock())
        self.records.append(saved)
        return saved

    def append_step(self, run_id: str, step: object) -> None:
        for index, existing in enumerate(self.records):
            if existing.run_id != run_id:
                continue
            steps = list(existing.steps)
            replaced = False
            for position, current in enumerate(steps):
                if current.step == step.step:
                    steps[position] = step
                    replaced = True
                    break
            if not replaced:
                steps.append(step)
            self.records[index] = replace(existing, steps=tuple(steps))
            return

    def mark_running_runs_failed(self, message: str) -> int:
        count = 0
        for index, existing in enumerate(self.records):
            if existing.status is RunStatus.RUNNING:
                self.records[index] = replace(
                    existing, status=RunStatus.FAILED, message=message
                )
                count += 1
        return count


class _Orchestrator:
    """编排器替身：每次调用生成序号不同的报告，记录调用参数。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, Any, Any]] = []
        self.additional_calls: list[Any] = []
        self.counter = 0
        self.raise_error: Exception | None = None

    def run(
        self,
        query: str,
        *,
        marketplace: Any = None,
        language: Any = None,
        additional_params: Any = None,
        step_listener: Any = None,
        intent_listener: Any = None,
    ) -> ResearchResult:
        self.calls.append((query, marketplace, language))
        self.additional_calls.append(additional_params)
        if self.raise_error is not None:
            raise self.raise_error
        self.counter += 1
        resolved = Marketplace(marketplace or "US")
        intent_result = IntentResult(
            query=query,
            intent=Intent.FULL_PIPELINE,
            keyword=query,
            marketplace=resolved,
            additional_params=dict(additional_params or {}),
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
        if step_listener is not None:
            step_listener(PipelineStep.MARKET_OVERVIEW, output)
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
        additional_params: Any = None,
        step_listener: Any = None,
        intent_listener: Any = None,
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


class _RecordingCache(MemoryResearchCache):
    """记录 get/set 缓存键的缓存替身（用于核对缓存键口径）。"""

    def __init__(self) -> None:
        super().__init__(ttl_hours=6)
        self.recorded: list[tuple[str, str]] = []

    def get(self, key: str):  # type: ignore[override]
        self.recorded.append(("get", key))
        return super().get(key)

    def set(self, key: str, record: ResearchRunRecord):  # type: ignore[override]
        self.recorded.append(("set", key))
        return super().set(key, record)


def test_without_additional_params_cache_key_matches_legacy_options() -> None:
    """不传显式参数时缓存键与旧 options 口径完全一致（向后兼容）。"""
    clock = _Clock()
    repo = _Repo(clock)
    orch = _Orchestrator()
    cache = _RecordingCache()
    service = ProductResearchService(
        orchestrator=orch,  # type: ignore[arg-type]
        repository=repo,  # type: ignore[arg-type]
        cache=cache,
    )

    service.create_run("宠物饮水机", created_by="planner")

    legacy_options = json.dumps(
        {"dataSource": "scraper", "steps": None, "overseasSources": []},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    expected_key = build_research_cache_key(
        "宠物饮水机", None, None, options=legacy_options
    )
    assert cache.recorded == [("get", expected_key), ("set", expected_key)]


def test_additional_params_cache_isolation_and_pass_through() -> None:
    """使用显式参数时按参数隔离缓存，并将非空参数透传给编排器。"""
    service, orch, _, _, _ = _make_service()

    first = service.create_run("宠物饮水机", created_by="planner")
    second = service.create_run(
        "宠物饮水机", created_by="planner", additional_params={"selling_price": 29.99}
    )
    third = service.create_run(
        "宠物饮水机", created_by="planner", additional_params={"selling_price": 29.99}
    )

    assert len(orch.calls) == 2
    assert first.cached is False
    assert second.cached is False
    assert third.cached is True
    assert orch.additional_calls == [None, {"selling_price": 29.99}]
    assert second.intent_result.additional_params == {"selling_price": 29.99}


def test_empty_additional_params_equivalent_to_not_passing() -> None:
    """空字典/空值参数不纳入缓存键、不向编排器透传，与不传行为一致。"""
    service, orch, _, _, _ = _make_service()

    first = service.create_run(
        "宠物饮水机",
        created_by="planner",
        additional_params={"selling_price": None, "timeframe": "   "},
    )
    second = service.create_run("宠物饮水机", created_by="planner", additional_params={})

    assert len(orch.calls) == 1
    assert first.cached is False
    assert second.cached is True
    assert orch.additional_calls == [None]


def test_start_run_returns_running_record_and_execute_finishes_it() -> None:
    """缓存未命中时 start_run 先返回 running 记录，execute_run 完成后更新终态并写缓存。"""
    service, orch, repo, _, cache = _make_service()

    running, plan = service.start_run("宠物饮水机", created_by="planner")
    assert running.status is RunStatus.RUNNING
    assert running.steps == ()
    assert running.report == ""
    assert plan is not None
    assert plan.cache_key is not None

    final = service.execute_run(running.run_id, plan)
    assert final.status is RunStatus.COMPLETED
    assert final.report == "# 报告 1"
    assert final.llm_calls == 3
    assert len(final.steps) == 1
    assert len(orch.calls) == 1
    assert len(repo.records) == 1
    assert cache is not None
    assert cache.stats().entries == 1

    hit, no_plan = service.start_run("宠物饮水机", created_by="buyer")
    assert hit.status is RunStatus.COMPLETED
    assert hit.cached is True
    assert no_plan is None


def test_execute_run_marks_failed_when_orchestrator_build_raises() -> None:
    """编排器工厂构建异常时执行仍落 failed 并写入原因，不留下 running 记录。"""
    clock = _Clock()
    repo = _Repo(clock)
    cache = MemoryResearchCache(ttl_hours=6, now=clock)

    def _broken_factory(source: str):
        raise RuntimeError(f"adapter build failed: {source}")

    service = ProductResearchService(
        orchestrator=_Orchestrator(),  # type: ignore[arg-type]
        repository=repo,  # type: ignore[arg-type]
        cache=cache,
        orchestrator_factory=_broken_factory,
    )

    running, plan = service.start_run("宠物饮水机", created_by="planner")
    assert running.status is RunStatus.RUNNING
    assert plan is not None

    final = service.execute_run(running.run_id, plan)

    assert final.status is RunStatus.FAILED
    assert "adapter build failed" in final.message
    assert final.steps == ()
    assert repo.records[-1].status is RunStatus.FAILED
    assert cache.stats().entries == 0


class _AppendStepFailingRepo(_Repo):
    """append_step 提交时抛非 IntegrityError DB 异常的仓储替身。"""

    def append_step(self, run_id: str, step: object) -> None:
        raise OperationalError(
            "database is locked", {}, Exception("database is locked")
        )


def test_execute_run_marks_failed_when_append_step_raises_db_error() -> None:
    """append_step 遇非 IntegrityError DB 异常时 execute_run 仍把运行标 failed。"""
    clock = _Clock()
    repo = _AppendStepFailingRepo(clock)
    service = ProductResearchService(
        orchestrator=_Orchestrator(),  # type: ignore[arg-type]
        repository=repo,  # type: ignore[arg-type]
    )

    running, plan = service.start_run("宠物饮水机", created_by="planner")
    assert plan is not None
    final = service.execute_run(running.run_id, plan)

    assert final.status is RunStatus.FAILED
    assert "database is locked" in final.message
    assert repo.records[-1].status is RunStatus.FAILED


def test_commit_rolls_back_and_reraises_non_integrity_db_error() -> None:
    """_commit 对任何 DB 异常统一 rollback 后重抛；IntegrityError 仍转 ValueError。"""

    class _FailingSession:
        def __init__(self, error: Exception) -> None:
            self.error = error
            self.rolled_back = False

        def commit(self) -> None:
            raise self.error

        def rollback(self) -> None:
            self.rolled_back = True

    locked = OperationalError("database is locked", {}, Exception("locked"))
    session = _FailingSession(locked)
    with pytest.raises(OperationalError) as exc_info:
        _commit(session)  # type: ignore[arg-type]
    assert exc_info.value is locked
    assert session.rolled_back is True

    duplicate = _FailingSession(IntegrityError("stmt", {}, Exception("unique")))
    with pytest.raises(ValueError, match="integrity constraint violated"):
        _commit(duplicate)  # type: ignore[arg-type]
    assert duplicate.rolled_back is True
