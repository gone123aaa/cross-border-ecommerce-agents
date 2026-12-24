"""选品调研评论分析步骤单元测试（离线）。"""

from datetime import UTC, datetime

import pytest

from contexts.product_research.application.dto import StepOutput
from contexts.product_research.application.steps import run_review_step
from contexts.product_research.domain.models import (
    Confidence,
    DataSource,
    DomainError,
    Intent,
    IntentResult,
    Marketplace,
    PipelineStep,
    ReviewFetchResult,
    ReviewItem,
    StepStatus,
)
from contexts.product_research.infrastructure.fake_data_adapters import (
    FakeReviewAdapter,
)

NOW = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)

REVIEWS = (
    ReviewItem(
        review_id="R1",
        asin="B001",
        rating=5,
        title="Quiet and easy to clean",
        body="Love this fountain, very quiet and easy to clean at night.",
        reviewed_at="2026-01-02",
    ),
    ReviewItem(
        review_id="R2",
        asin="B001",
        rating=4,
        title="Durable fountain",
        body="Works great and durable, quiet operation.",
        reviewed_at="2026-01-05",
    ),
    ReviewItem(
        review_id="R3",
        asin="B002",
        rating=2,
        title="Leaks a lot",
        body="It leaks water and is very noisy.",
        reviewed_at="2026-01-08",
    ),
    ReviewItem(
        review_id="R4",
        asin="B002",
        rating=1,
        title="Broke quickly",
        body="Stopped working after a week, poor quality.",
        reviewed_at="2026-01-09",
    ),
)


def _intent(
    params: dict | None = None, keyword: str = "water fountain"
) -> IntentResult:
    """直接构造意图结果，便于测试空白关键词与参数校验。"""
    return IntentResult(
        query=f"{keyword} 评论分析",
        intent=Intent.REVIEW,
        keyword=keyword,
        marketplace=Marketplace.US,
        additional_params=params or {},
    )


def _result(reviews: tuple[ReviewItem, ...] = REVIEWS, **overrides: object) -> ReviewFetchResult:
    """构造预置评论抓取结果。"""
    base: dict[str, object] = {
        "asins": ("B001", "B002"),
        "marketplace": Marketplace.US,
        "limit": 20,
        "reviews": reviews,
        "source": DataSource.LIVE,
        "source_name": "Amazon 商品评论页（amazon.com）",
        "fetched_at": NOW,
        "confidence": Confidence.MEDIUM,
        "available": True,
        "message": "仅基于 Amazon 商品评论页抓取结果",
    }
    base.update(overrides)
    return ReviewFetchResult(**base)  # type: ignore[arg-type]


def _competitor_output(asins: list[str]) -> StepOutput:
    """构造已完成竞品步骤输出，用于测试 ASIN 复用。"""
    return StepOutput(
        step=PipelineStep.COMPETITOR,
        status=StepStatus.COMPLETED,
        source=DataSource.LIVE,
        confidence=Confidence.HIGH,
        data={"competitors": [{"asin": asin} for asin in asins]},
        llm_calls=0,
    )


def test_review_step_analyzes_reviews_and_outputs_insights() -> None:
    """实时评论：统计评分分布、词典情感、称赞/抱怨点与改进建议。"""
    adapter = FakeReviewAdapter(review_result=_result())

    output = run_review_step(adapter, _intent({"asins": "B001, B002"}))

    assert output.step is PipelineStep.REVIEW
    assert output.status is StepStatus.COMPLETED
    assert output.source is DataSource.LIVE
    assert output.confidence is Confidence.MEDIUM
    assert output.llm_calls == 0
    assert adapter.calls == [(("B001", "B002"), Marketplace.US, 20)]

    data = output.data
    assert data["asins"] == ["B001", "B002"]
    assert data["review_count"] == 4
    assert len(data["reviews"]) == 4
    assert data["reviews"][0] == {
        "review_id": "R1",
        "asin": "B001",
        "rating": 5,
        "title": "Quiet and easy to clean",
        "body": "Love this fountain, very quiet and easy to clean at night.",
        "reviewed_at": "2026-01-02",
    }
    assert data["avg_rating"] == 3.0
    assert data["rating_distribution"] == {"1": 1, "2": 1, "3": 0, "4": 1, "5": 1}
    assert data["sentiment_scores"] == {
        "positive": 0.5,
        "neutral": 0.0,
        "negative": 0.5,
    }

    praise_counts = {item["keyword"]: item["count"] for item in data["top_praise_points"]}
    assert praise_counts["quiet"] == 3
    assert praise_counts["durable"] == 2
    assert praise_counts["easy to clean"] == 2
    assert [item["keyword"] for item in data["top_praise_points"]][0] == "quiet"

    pain_counts = {item["keyword"]: item["count"] for item in data["top_pain_points"]}
    assert pain_counts["leaks"] == 2
    assert pain_counts["noisy"] == 1
    assert pain_counts["broke"] == 1
    assert pain_counts["poor quality"] == 1
    assert pain_counts["stopped working"] == 1
    assert data["improvement_suggestions"] == [
        "改进密封与水箱结构，解决漏水问题",
        "加强耐用性与品控，减少故障率",
        "优化降噪结构，降低运行噪音",
        "提升用料与做工质量",
    ]

    assert data["source"] == "live"
    assert data["confidence"] == "medium"
    assert data["source_name"] == "Amazon 商品评论页（amazon.com）"
    assert data["fetched_at"] == NOW.isoformat()
    assert data["available"] is True
    assert "评论" in data["message"]


def test_review_step_reuses_competitor_asins_when_not_specified() -> None:
    """未指定 asins 时复用已完成的竞品步骤 ASIN，并大小写不敏感去重。"""
    adapter = FakeReviewAdapter(review_result=_result())
    outputs = {
        PipelineStep.COMPETITOR: _competitor_output(["B001", "", "B002", "b001"])
    }

    run_review_step(adapter, _intent(), outputs)

    assert adapter.calls == [(("B001", "B002"), Marketplace.US, 20)]


def test_review_step_prefers_explicit_asins_over_competitor_outputs() -> None:
    """参数 asins 优先于竞品步骤产出的 ASIN。"""
    adapter = FakeReviewAdapter(review_result=_result())
    outputs = {PipelineStep.COMPETITOR: _competitor_output(["B001"])}

    run_review_step(adapter, _intent({"asins": ["B003", "B003"]}), outputs)

    assert adapter.calls == [(("B003",), Marketplace.US, 20)]


def test_review_step_uses_keyword_as_single_asin_for_single_step() -> None:
    """单工具意图未提供 asins/竞品结果时，把关键词当作单个 ASIN 处理。"""
    adapter = FakeReviewAdapter(review_result=_result(asins=("B0TEST123",)))

    output = run_review_step(adapter, _intent(keyword="B0TEST123"))

    assert adapter.calls == [(("B0TEST123",), Marketplace.US, 20)]
    assert output.data["asins"] == ["B0TEST123"]


def test_review_step_passes_max_reviews_limit() -> None:
    """max_reviews 参数限制评论抓取数量并传给适配器。"""
    adapter = FakeReviewAdapter(review_result=_result(reviews=REVIEWS[:2], limit=2))

    output = run_review_step(adapter, _intent({"asins": ["B001"], "max_reviews": 2}))

    assert adapter.calls == [(("B001",), Marketplace.US, 2)]
    assert output.data["review_count"] == 2
    assert output.data["avg_rating"] == 4.5


def test_review_step_neutral_only_reviews() -> None:
    """全部为中性评论时情感全部落在中性，称赞/抱怨点为「空」。"""
    neutral = (
        ReviewItem(
            review_id="R9",
            asin="B001",
            rating=3,
            title="Okay",
            body="It works fine.",
            reviewed_at="",
        ),
    )
    adapter = FakeReviewAdapter(review_result=_result(reviews=neutral, confidence=Confidence.LOW))

    output = run_review_step(adapter, _intent({"asins": ["B001"]}))

    data = output.data
    assert data["sentiment_scores"] == {
        "positive": 0.0,
        "neutral": 1.0,
        "negative": 0.0,
    }
    assert data["rating_distribution"] == {"1": 0, "2": 0, "3": 1, "4": 0, "5": 0}
    assert data["top_praise_points"] == []
    assert data["top_pain_points"] == []
    assert data["improvement_suggestions"] == []
    assert data["available"] is True


def test_review_step_unavailable_adapter_returns_empty_structure() -> None:
    """评论数据不可获取时返回空结构与 Low 置信度，并保留原因说明。"""
    adapter = FakeReviewAdapter(now=lambda: NOW)

    output = run_review_step(adapter, _intent({"asins": ["B001"]}))

    assert output.status is StepStatus.COMPLETED
    assert output.source is DataSource.FALLBACK
    assert output.confidence is Confidence.LOW
    assert "兜底" in output.message
    data = output.data
    assert data["asins"] == ["B001"]
    assert data["review_count"] == 0
    assert data["reviews"] == []
    assert data["avg_rating"] is None
    assert data["rating_distribution"] == {}
    assert data["sentiment_scores"] == {}
    assert data["top_praise_points"] == []
    assert data["top_pain_points"] == []
    assert data["improvement_suggestions"] == []
    assert data["source"] == "fallback"
    assert data["confidence"] == "low"
    assert data["fetched_at"] == NOW.isoformat()
    assert data["available"] is False


def test_review_step_empty_reviews_from_available_source_is_low() -> None:
    """数据源可用但无评论时同样返回空结构与 Low，说明包含原因。"""
    adapter = FakeReviewAdapter(
        review_result=_result(reviews=(), available=True, message="评论页暂无评论")
    )

    output = run_review_step(adapter, _intent({"asins": ["B001"]}))

    assert output.source is DataSource.FALLBACK
    assert output.confidence is Confidence.LOW
    assert output.data["available"] is False
    assert "评论页暂无评论" in output.message


def test_review_step_without_any_asin_returns_empty_without_calling_adapter() -> None:
    """没有任何可用 ASIN 时直接返回空结构与 Low，不调用适配器。"""
    adapter = FakeReviewAdapter(review_result=_result())

    output = run_review_step(adapter, _intent(keyword="   "))

    assert adapter.calls == []
    assert output.source is DataSource.FALLBACK
    assert output.confidence is Confidence.LOW
    assert output.data["available"] is False
    assert output.data["asins"] == []
    assert output.data["reviews"] == []
    assert "ASIN" in output.message


@pytest.mark.parametrize("raw", [0, -1, True, "abc", 1.5])
def test_review_step_rejects_invalid_max_reviews(raw: object) -> None:
    """max_reviews 非法时抛 DomainError 且不调用适配器。"""
    adapter = FakeReviewAdapter(review_result=_result())

    with pytest.raises(DomainError):
        run_review_step(adapter, _intent({"asins": ["B001"], "max_reviews": raw}))

    assert adapter.calls == []


@pytest.mark.parametrize("raw", [123, {"a": 1}, ["B001", 2], True])
def test_review_step_rejects_invalid_asins_param(raw: object) -> None:
    """asins 参数类型非法时抛 DomainError 且不调用适配器。"""
    adapter = FakeReviewAdapter(review_result=_result())

    with pytest.raises(DomainError):
        run_review_step(adapter, _intent({"asins": raw}))

    assert adapter.calls == []
