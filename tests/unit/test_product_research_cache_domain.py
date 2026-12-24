"""选品调研缓存领域层单元测试：缓存键、TTL 过期规则、缓存模型、端口与 cached 字段。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from contexts.product_research.domain.models import (
    Confidence,
    DataSource,
    ExecutionPath,
    Intent,
    IntentResult,
    Marketplace,
    PipelineStep,
    ResearchCacheEntry,
    ResearchCacheStats,
    ResearchRunRecord,
    ResearchRunSummaryRecord,
    ResearchStepRecord,
    RunStatus,
    StepStatus,
)
from contexts.product_research.domain.ports import ResearchCachePort
from contexts.product_research.domain.rules import (
    build_research_cache_key,
    is_cache_expired,
)

NOW = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)


def _record(*, cached: bool = False) -> ResearchRunRecord:
    return ResearchRunRecord(
        run_id="run-001",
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
        steps=(
            ResearchStepRecord(
                step=PipelineStep.MARKET_OVERVIEW,
                status=StepStatus.COMPLETED,
                source=DataSource.LIVE,
                confidence=Confidence.HIGH,
                message="",
                data={"available": True},
                llm_calls=0,
            ),
        ),
        report="# 报告",
        answer="",
        llm_calls=2,
        message="",
        language="zh",
        created_by="planner",
        cached=cached,
    )


def test_cache_key_is_stable_and_normalizes_query_whitespace_and_case() -> None:
    """同一参数生成相同缓存键；查询文本空白与大小写差异归一化。"""
    key = build_research_cache_key("  Pet   Water Fountain ", Marketplace.US, " zh ")
    same = build_research_cache_key("pet water fountain", "us", "zh")
    assert key == same
    assert key.startswith("product_research:run:")


def test_cache_key_defaults_marketplace_to_us_and_blank_language_to_empty() -> None:
    """未指定站点按默认 US 归一；语言空白与 None 等价。"""
    assert build_research_cache_key("宠物饮水机") == build_research_cache_key(
        "宠物饮水机", Marketplace.US, None
    )
    assert build_research_cache_key("宠物饮水机", None, "   ") == build_research_cache_key(
        "宠物饮水机", "US", ""
    )


def test_cache_key_differs_by_query_marketplace_and_language() -> None:
    """查询、站点或语言任一不同则缓存键不同。"""
    base = build_research_cache_key("宠物饮水机", "US", "zh")
    variants = {
        build_research_cache_key("宠物饮水机 2", "US", "zh"),
        build_research_cache_key("宠物饮水机", "UK", "zh"),
        build_research_cache_key("宠物饮水机", "US", "en"),
    }
    assert base not in variants
    assert len(variants) == 3


def test_cache_key_requires_non_empty_query() -> None:
    """空查询无法构造缓存键，抛 DomainError。"""
    with pytest.raises(ValueError):
        build_research_cache_key("   ", "US", "zh")


def test_is_cache_expired_uses_ttl_boundary() -> None:
    """到达 TTL 边界即视为过期；TTL 非正数视为过期。"""
    assert is_cache_expired(NOW, 6, NOW + timedelta(hours=5, minutes=59)) is False
    assert is_cache_expired(NOW, 6, NOW + timedelta(hours=6)) is True
    assert is_cache_expired(NOW, 6, NOW + timedelta(hours=7)) is True
    assert is_cache_expired(NOW, 6, NOW - timedelta(seconds=1)) is False
    assert is_cache_expired(NOW, 0, NOW) is True
    assert is_cache_expired(NOW, -1, NOW) is True


def test_is_cache_expired_treats_naive_datetime_as_utc() -> None:
    """naive 时间按 UTC 解释，避免时区缺失导致误判。"""
    naive_now = datetime(2026, 12, 24, 14, 0)
    assert is_cache_expired(NOW, 6, naive_now) is True
    assert is_cache_expired(NOW, 6, datetime(2026, 12, 24, 13, 59)) is False


def test_research_cache_entry_and_stats_shapes() -> None:
    """缓存条目与统计模型保存约定字段，命中次数默认 0。"""
    entry = ResearchCacheEntry(
        key="product_research:run:abc",
        record=_record(),
        created_at=NOW,
        ttl_hours=6,
    )
    assert entry.key == "product_research:run:abc"
    assert entry.record.report == "# 报告"
    assert entry.created_at == NOW
    assert entry.ttl_hours == 6
    assert entry.hit_count == 0

    stats = ResearchCacheStats(entries=2, hits=5, misses=3, ttl_hours=6)
    assert stats.entries == 2
    assert stats.hits == 5
    assert stats.misses == 3
    assert stats.ttl_hours == 6


def test_cache_port_is_protocol_with_expected_methods() -> None:
    """缓存端口以 Protocol 暴露约定方法。"""
    assert getattr(ResearchCachePort, "_is_protocol", False)
    for method in ("get", "set", "delete", "clear", "stats"):
        assert callable(getattr(ResearchCachePort, method)), method


def test_run_records_default_cached_to_false() -> None:
    """运行记录与摘要默认 cached=False，并支持显式标记缓存命中。"""
    assert _record().cached is False
    assert _record(cached=True).cached is True

    summary = ResearchRunSummaryRecord(
        run_id="run-001",
        query="宠物饮水机",
        keyword="宠物饮水机",
        intent=Intent.FULL_PIPELINE,
        marketplace=Marketplace.US,
        status=RunStatus.COMPLETED,
        stop_reason=None,
        path=ExecutionPath.PIPELINE,
        created_by="planner",
        created_at=NOW,
        updated_at=NOW,
    )
    assert summary.cached is False
    cached_summary = ResearchRunSummaryRecord(
        run_id="run-002",
        query="宠物饮水机",
        keyword="宠物饮水机",
        intent=Intent.FULL_PIPELINE,
        marketplace=Marketplace.US,
        status=RunStatus.COMPLETED,
        stop_reason=None,
        path=ExecutionPath.PIPELINE,
        created_by="planner",
        created_at=NOW,
        updated_at=NOW,
        cached=True,
    )
    assert cached_summary.cached is True
