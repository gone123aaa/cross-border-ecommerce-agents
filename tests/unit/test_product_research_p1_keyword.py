"""选品调研关键词研究步骤单元测试（离线）。"""

import json
from datetime import UTC, datetime

import pytest

from contexts.product_research.application.steps import run_keyword_step
from contexts.product_research.domain.models import (
    Confidence,
    DataSource,
    DomainError,
    Intent,
    IntentResult,
    KeywordCompetition,
    KeywordSuggestionResult,
    Marketplace,
    StepStatus,
)
from contexts.product_research.infrastructure.fake_data_adapters import (
    FakeKeywordAdapter,
)

NOW = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)


def _intent(params: dict | None = None, keyword: str = "water fountain") -> IntentResult:
    """直接构造意图结果，避免 build_intent_result 对空白关键词回退掩盖校验场景。"""
    return IntentResult(
        query=f"{keyword} 关键词研究",
        intent=Intent.KEYWORD,
        keyword=keyword,
        marketplace=Marketplace.US,
        additional_params=params or {},
    )


def _suggestion_result(
    suggestions: tuple[str, ...],
    **overrides: object,
) -> KeywordSuggestionResult:
    base: dict[str, object] = {
        "seed_keyword": "water fountain",
        "marketplace": Marketplace.US,
        "limit": 20,
        "suggestions": suggestions,
        "source": DataSource.LIVE,
        "source_name": "Amazon 搜索建议（amazon.com）",
        "fetched_at": NOW,
        "confidence": Confidence.MEDIUM,
        "available": True,
        "message": "仅基于 Amazon 搜索建议",
    }
    base.update(overrides)
    return KeywordSuggestionResult(**base)  # type: ignore[arg-type]


def test_keyword_step_expands_dedupes_limits_and_groups_live_suggestions() -> None:
    """真实建议扩展：包含种子词、去重、截断、启发式分档并输出三组关键词。"""
    result = _suggestion_result(
        (
            "Pet Water Fountain",
            " pet water fountain ",
            "water fountain for cats",
            "quiet water fountain for large pets",
            "cheap water fountain",
        )
    )
    adapter = FakeKeywordAdapter(suggestion_result=result)

    output = run_keyword_step(adapter, _intent({"keyword_count": 4}))

    assert output.step.value == "keyword"
    assert output.status is StepStatus.COMPLETED
    assert output.source is DataSource.LIVE
    assert output.confidence is Confidence.MEDIUM
    assert output.llm_calls == 0
    data = output.data
    assert data["keyword"] == "water fountain"
    assert data["marketplace"] == "US"
    assert data["source"] == "live"
    assert data["source_name"] == "Amazon 搜索建议（amazon.com）"
    assert data["fetched_at"] == NOW.isoformat()
    assert data["available"] is True
    assert "启发式" in data["message"]

    keywords = data["keywords"]
    assert [item["keyword"] for item in keywords] == [
        "water fountain",
        "Pet Water Fountain",
        "water fountain for cats",
        "quiet water fountain for large pets",
    ]
    first = keywords[0]
    assert first["competition"] == KeywordCompetition.HIGH.value
    assert first["is_long_tail"] is False
    assert first["search_volume"] == 20000
    assert first["suggested_cpc"] == 1.2

    second = keywords[1]
    assert second["competition"] == KeywordCompetition.MEDIUM.value
    assert second["is_long_tail"] is True
    assert second["search_volume"] == 8000
    assert second["suggested_cpc"] == 0.85

    fourth = keywords[3]
    assert fourth["competition"] == KeywordCompetition.LOW.value
    assert fourth["is_long_tail"] is True
    assert fourth["search_volume"] == 3000
    assert fourth["suggested_cpc"] == 0.5

    assert data["core_keywords"] == ["water fountain"]
    assert data["long_tail_keywords"] == [
        "Pet Water Fountain",
        "water fountain for cats",
        "quiet water fountain for large pets",
    ]
    assert data["low_competition_keywords"] == ["quiet water fountain for large pets"]
    assert adapter.calls == [("water fountain", Marketplace.US, 20)]


def test_keyword_step_uses_preset_fallback_when_suggestions_unavailable() -> None:
    """建议不可获取时使用预设扩展词兜底，显式标记 fallback 与 Low。"""
    adapter = FakeKeywordAdapter(now=lambda: NOW)

    output = run_keyword_step(adapter, _intent({"keyword_count": 8}))

    assert output.status is StepStatus.COMPLETED
    assert output.source is DataSource.FALLBACK
    assert output.confidence is Confidence.LOW
    data = output.data
    assert data["source"] == "fallback"
    assert data["confidence"] == Confidence.LOW.value
    assert data["source_name"] == "预设扩展词（兜底）"
    assert data["available"] is True
    assert data["fetched_at"] == NOW.isoformat()
    assert "兜底" in data["message"] and "fallback" in data["message"]
    assert "fallback" in output.message

    keywords = data["keywords"]
    assert 1 < len(keywords) <= 8
    assert keywords[0]["keyword"] == "water fountain"
    assert data["core_keywords"] == ["water fountain"]
    assert data["long_tail_keywords"]
    assert data["low_competition_keywords"]
    assert all(item["keyword"].startswith("water fountain") for item in keywords)
    deduped = {item["keyword"].casefold() for item in keywords}
    assert len(deduped) == len(keywords)


def test_keyword_step_treats_empty_live_suggestions_as_fallback() -> None:
    """适配器声称可用但建议为空时仍走预设扩展词兜底。"""
    adapter = FakeKeywordAdapter(
        suggestion_result=_suggestion_result((), message="建议为空")
    )

    output = run_keyword_step(adapter, _intent())

    assert output.source is DataSource.FALLBACK
    assert output.confidence is Confidence.LOW
    assert output.data["source"] == "fallback"
    assert "建议为空" in output.data["message"]
    assert output.data["keywords"]


@pytest.mark.parametrize("raw", [0, -1, True, "abc", 1.5])
def test_keyword_step_rejects_invalid_keyword_count(raw: object) -> None:
    """keyword_count 非法时抛 DomainError 且不调用适配器。"""
    adapter = FakeKeywordAdapter()

    with pytest.raises(DomainError):
        run_keyword_step(adapter, _intent({"keyword_count": raw}))

    assert adapter.calls == []


def test_keyword_step_rejects_blank_keyword() -> None:
    """空白种子关键词无法研究，抛 DomainError 且不调用适配器。"""
    adapter = FakeKeywordAdapter()

    with pytest.raises(DomainError):
        run_keyword_step(adapter, _intent(keyword="   "))

    assert adapter.calls == []


def test_keyword_step_data_is_json_serializable() -> None:
    """关键词步骤 data 必须可 json.dumps 落库，金额字段不得残留 Decimal。"""
    output = run_keyword_step(
        FakeKeywordAdapter(
            suggestion_result=_suggestion_result(
                ("water fountain timer", "pet water fountain")
            )
        ),
        _intent(),
    )

    # 落库路径与 repositories._json_dumps 相同：ensure_ascii=False 的 json.dumps
    text = json.dumps(output.data, ensure_ascii=False)
    assert "suggested_cpc" in text
    assert all(
        isinstance(item["suggested_cpc"], float) for item in output.data["keywords"]
    )
