"""选品调研内存缓存适配器单元测试：TTL、命中统计、覆盖、删除与清理。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from contexts.product_research.domain.models import (
    ExecutionPath,
    Intent,
    IntentResult,
    Marketplace,
    ResearchRunRecord,
    RunStatus,
)
from contexts.product_research.domain.ports import ResearchCachePort
from contexts.product_research.infrastructure.memory_cache import MemoryResearchCache

BASE_TIME = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)


def _record(run_id: str = "run-001", report: str = "# 报告") -> ResearchRunRecord:
    return ResearchRunRecord(
        run_id=run_id,
        intent_result=IntentResult(
            query="宠物饮水机",
            intent=Intent.FULL_PIPELINE,
            keyword="宠物饮水机",
            marketplace=Marketplace.US,
            additional_params={},
        ),
        path=ExecutionPath.PIPELINE,
        status=RunStatus.COMPLETED,
        stop_reason=None,
        steps=(),
        report=report,
        answer="",
        llm_calls=1,
        message="",
        language="zh",
        created_by="planner",
    )


class _Clock:
    def __init__(self, current: datetime) -> None:
        self.current = current

    def __call__(self) -> datetime:
        return self.current

    def advance(self, **kwargs: float) -> None:
        self.current += timedelta(**kwargs)


def test_memory_cache_implements_cache_port_and_default_ttl_is_six_hours() -> None:
    """内存缓存结构上满足缓存端口，默认 TTL 为 6 小时。"""
    clock = _Clock(BASE_TIME)
    cache = MemoryResearchCache(now=clock)
    assert isinstance(cache, ResearchCachePort)
    stats = cache.stats()
    assert stats.entries == 0
    assert stats.hits == 0
    assert stats.misses == 0
    assert stats.ttl_hours == 6


def test_memory_cache_rejects_non_positive_ttl() -> None:
    """TTL 必须大于 0。"""
    with pytest.raises(ValueError):
        MemoryResearchCache(ttl_hours=0)
    with pytest.raises(ValueError):
        MemoryResearchCache(ttl_hours=-1)


def test_set_get_hit_increments_hit_count_and_hits() -> None:
    """写入后可读取；命中返回条目并累计 hit_count 与 hits。"""
    clock = _Clock(BASE_TIME)
    cache = MemoryResearchCache(now=clock)
    stored = cache.set("key-1", _record())
    assert stored.key == "key-1"
    assert stored.created_at == BASE_TIME
    assert stored.hit_count == 0
    assert stored.record.report == "# 报告"

    first = cache.get("key-1")
    assert first is not None
    assert first.hit_count == 1
    assert first.record.run_id == "run-001"
    second = cache.get("key-1")
    assert second is not None
    assert second.hit_count == 2

    stats = cache.stats()
    assert stats.entries == 1
    assert stats.hits == 2
    assert stats.misses == 0


def test_get_missing_key_returns_none_and_counts_miss() -> None:
    """未命中返回 None 并累计 misses。"""
    cache = MemoryResearchCache(now=_Clock(BASE_TIME))
    assert cache.get("missing") is None
    assert cache.get("missing") is None
    stats = cache.stats()
    assert stats.entries == 0
    assert stats.hits == 0
    assert stats.misses == 2


def test_entry_expires_at_ttl_boundary_and_is_removed() -> None:
    """到达 TTL 边界后条目失效、从缓存移除并记录未命中。"""
    clock = _Clock(BASE_TIME)
    cache = MemoryResearchCache(ttl_hours=6, now=clock)
    cache.set("key-1", _record())

    clock.advance(hours=5, minutes=59)
    assert cache.get("key-1") is not None
    clock.advance(minutes=1)
    assert cache.get("key-1") is None
    assert cache.stats().entries == 0
    assert cache.stats().hits == 1
    assert cache.stats().misses == 1


def test_stats_prunes_expired_entries_without_counting_misses() -> None:
    """统计仅计入有效条目，过期条目被清理但不额外累计 misses。"""
    clock = _Clock(BASE_TIME)
    cache = MemoryResearchCache(ttl_hours=1, now=clock)
    cache.set("key-1", _record("run-001"))
    clock.advance(hours=1)
    stats = cache.stats()
    assert stats.entries == 0
    assert stats.misses == 0


def test_set_overwrites_existing_entry_and_resets_created_at_and_hits() -> None:
    """同一键再次写入覆盖旧条目，命中次数归零并按新时间计时。"""
    clock = _Clock(BASE_TIME)
    cache = MemoryResearchCache(ttl_hours=6, now=clock)
    cache.set("key-1", _record("run-001", "# 旧报告"))
    cache.get("key-1")

    clock.advance(hours=5)
    replaced = cache.set("key-1", _record("run-002", "# 新报告"))
    assert replaced.created_at == clock.current
    assert replaced.hit_count == 0

    clock.advance(hours=5)
    entry = cache.get("key-1")
    assert entry is not None
    assert entry.record.report == "# 新报告"
    assert entry.record.run_id == "run-002"
    assert entry.hit_count == 1
    assert cache.stats().entries == 1


def test_delete_and_clear() -> None:
    """删除单个键返回布尔值；清空返回清除条数，不影响累计命中统计。"""
    cache = MemoryResearchCache(now=_Clock(BASE_TIME))
    cache.set("key-1", _record("run-001"))
    cache.set("key-2", _record("run-002"))
    cache.get("key-1")

    assert cache.delete("key-1") is True
    assert cache.delete("key-1") is False
    assert cache.stats().entries == 1
    assert cache.clear() == 1
    assert cache.stats().entries == 0
    assert cache.stats().hits == 1


def test_set_rejects_blank_key() -> None:
    """空白缓存键拒绝写入。"""
    cache = MemoryResearchCache(now=_Clock(BASE_TIME))
    with pytest.raises(ValueError):
        cache.set("   ", _record())
