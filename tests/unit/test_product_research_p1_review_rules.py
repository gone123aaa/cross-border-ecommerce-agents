"""选品调研 P1 评论分析领域规则单元测试（离线）。"""

from contexts.product_research.domain.models import ReviewItem
from contexts.product_research.domain.rules import (
    classify_review_sentiment,
    extract_pain_points,
    extract_praise_points,
    map_pain_points_to_suggestions,
)


def _review(
    review_id: str,
    rating: int,
    title: str,
    body: str,
    *,
    asin: str = "B000000001",
) -> ReviewItem:
    """构造评论样本。"""
    return ReviewItem(
        review_id=review_id,
        asin=asin,
        rating=rating,
        title=title,
        body=body,
        reviewed_at="2026-01-02",
    )


def test_sentiment_uses_keyword_lexicon_and_tie_is_neutral() -> None:
    """词典情感：正负关键词计数比较，持平或无关键词为中性。"""
    assert classify_review_sentiment("Very quiet and easy to clean") == "positive"
    assert classify_review_sentiment("It leaks and is noisy") == "negative"
    assert classify_review_sentiment("Arrived on time") == "neutral"
    assert classify_review_sentiment("quiet but leaks") == "neutral"
    assert classify_review_sentiment("") == "neutral"


def test_praise_points_only_from_good_reviews_sorted_by_count() -> None:
    """称赞点只从好评（评分 >=4）提取正面关键词，按次数降序、关键词升序。"""
    reviews = (
        _review("r1", 5, "Quiet fountain", "Very quiet, easy to clean and durable."),
        _review("r2", 4, "Durable", "Durable and quiet."),
        _review("r3", 3, "Okay", "Quiet enough."),
        _review("r4", 2, "Noisy", "Very quiet but leaks."),
    )

    points = extract_praise_points(reviews, limit=2)

    assert points == [
        {"keyword": "durable", "count": 3},
        {"keyword": "quiet", "count": 3},
    ]
    all_points = extract_praise_points(reviews)
    counts = {item["keyword"]: item["count"] for item in all_points}
    assert counts["easy to clean"] == 1
    # 差评与非正面词汇不进入称赞点
    assert "leaks" not in counts
    assert "noisy" not in counts


def test_pain_points_only_from_bad_reviews_sorted_by_count() -> None:
    """抱怨点只从差评（评分 <=2）提取负面关键词，按次数降序、关键词升序。"""
    reviews = (
        _review("r1", 2, "Leaks a lot", "It leaks and is noisy."),
        _review("r2", 1, "Broke", "Stopped working, poor quality."),
        _review("r3", 4, "Great", "No noisy or leaks here."),
        _review("r4", 3, "Average", "It leaks sometimes."),
    )

    points = extract_pain_points(reviews, limit=5)

    assert points == [
        {"keyword": "leaks", "count": 2},
        {"keyword": "broke", "count": 1},
        {"keyword": "noisy", "count": 1},
        {"keyword": "poor quality", "count": 1},
        {"keyword": "stopped working", "count": 1},
    ]


def test_pain_points_empty_without_bad_reviews() -> None:
    """没有差评时抱怨点为空，且 limit 必须为正。"""
    assert extract_pain_points((_review("r1", 5, "Great", "Love it"),)) == []
    assert extract_praise_points((_review("r1", 1, "Bad", "Leaks"),)) == []


def test_map_pain_points_to_suggestions_dedupes_and_ignores_unknown() -> None:
    """改进建议按差评关键词映射、去重并保持输入顺序，未知关键词忽略。"""
    pain_points = [
        {"keyword": "leaks", "count": 2},
        {"keyword": "leak", "count": 1},
        {"keyword": "unknown", "count": 1},
        {"keyword": "noisy", "count": 1},
    ]

    assert map_pain_points_to_suggestions(pain_points) == [
        "改进密封与水箱结构，解决漏水问题",
        "优化降噪结构，降低运行噪音",
    ]
    assert map_pain_points_to_suggestions([]) == []
