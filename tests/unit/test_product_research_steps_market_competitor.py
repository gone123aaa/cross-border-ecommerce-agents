"""选品调研市场概览与竞品步骤确定性单元测试（离线）。"""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from contexts.product_research.application.steps import (
    estimate_monthly_sales,
    run_competitor_step,
    run_market_overview_step,
    score_listing_quality,
)
from contexts.product_research.domain.models import (
    AmazonProduct,
    AmazonProductDetail,
    AmazonSearchResult,
    Confidence,
    DataSource,
    DomainError,
    Intent,
    IntentResult,
    Marketplace,
    StepStatus,
)
from contexts.product_research.domain.rules import build_intent_result
from contexts.product_research.infrastructure.fake_data_adapters import (
    FakeAmazonProductAdapter,
)

NOW = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)


def _intent(params: dict | None = None) -> IntentResult:
    return build_intent_result(
        "宠物饮水机完整调研",
        Intent.FULL_PIPELINE,
        "宠物饮水机",
        Marketplace.US,
        params or {},
    )


def _product(
    asin: str,
    *,
    price: str | None = "29.99",
    rating: float | None = 4.5,
    review_count: int | None = 100,
    brand: str = "BrandA",
    title: str = "Pet Water Fountain",
    source: DataSource = DataSource.LIVE,
    fetched_at: datetime = NOW,
) -> AmazonProduct:
    return AmazonProduct(
        asin=asin,
        title=title,
        price=Decimal(price) if price is not None else None,
        currency="USD",
        rating=rating,
        review_count=review_count,
        brand=brand,
        url=f"https://www.amazon.com/dp/{asin}",
        image_url=f"https://img.example/{asin}.jpg",
        source=source,
        fetched_at=fetched_at,
    )


def _search(products: list[AmazonProduct], **overrides: object) -> AmazonSearchResult:
    base: dict[str, object] = {
        "keyword": "宠物饮水机",
        "marketplace": Marketplace.US,
        "products": tuple(products),
        "source": DataSource.LIVE,
        "source_name": "Amazon 搜索",
        "fetched_at": NOW,
        "confidence": Confidence.MEDIUM,
        "available": True,
        "message": "",
    }
    base.update(overrides)
    return AmazonSearchResult(**base)  # type: ignore[arg-type]


def _detail(asin: str, **overrides: object) -> AmazonProductDetail:
    base: dict[str, object] = {
        "asin": asin,
        "marketplace": Marketplace.US,
        "title": "Pet Water Fountain Stainless Steel Ultra Quiet Pump for Cats and Dogs",
        "brand": "BrandA",
        "price": Decimal("29.99"),
        "currency": "USD",
        "rating": 4.5,
        "review_count": 200,
        "bullet_count": 5,
        "image_count": 7,
        "has_video": True,
        "has_a_plus": True,
        "bsr": 1200,
        "source": DataSource.LIVE,
        "source_name": "Amazon 详情",
        "fetched_at": NOW,
        "confidence": Confidence.HIGH,
        "available": True,
        "message": "",
    }
    base.update(overrides)
    return AmazonProductDetail(**base)  # type: ignore[arg-type]


# ---------- 市场概览 ----------


def test_market_overview_computes_deterministic_statistics() -> None:
    """按样本计算价格均值/中位/极值/标准差、评分与评论统计、品牌集中度。"""
    products = [
        _product("A1", price="10.00", rating=4.0, review_count=10, brand="A"),
        _product("A2", price="20.00", rating=5.0, review_count=20, brand="A"),
        _product("A3", price="30.00", rating=3.0, review_count=30, brand="B"),
        _product("A4", price="40.00", rating=4.0, review_count=40, brand="C"),
        _product("A5", price="50.00", rating=5.0, review_count=50, brand="D"),
        _product("A6", price=None, rating=None, review_count=None, brand=""),
    ]
    adapter = FakeAmazonProductAdapter(search_result=_search(products))
    output = run_market_overview_step(adapter, _intent())

    assert output.step.value == "market_overview"
    assert output.status is StepStatus.COMPLETED
    assert output.source is DataSource.LIVE
    assert output.confidence is Confidence.MEDIUM
    assert output.llm_calls == 0
    data = output.data
    assert data["keyword"] == "宠物饮水机"
    assert data["marketplace"] == "US"
    assert data["total_product_count"] == 6
    assert data["price_stats"] == {
        "count": 5,
        "average": 30.0,
        "median": 30.0,
        "min": 10.0,
        "max": 50.0,
        "std_dev": 14.14,
    }
    assert data["rating_stats"] == {
        "count": 5,
        "average": 4.2,
        "min": 3.0,
        "max": 5.0,
    }
    assert data["review_stats"] == {
        "count": 5,
        "total": 150,
        "average": 30.0,
        "median": 30.0,
        "max": 50,
    }
    assert data["brand_count"] == 4
    assert data["brand_concentration"] == pytest.approx(0.8)
    assert data["top_brands"][0] == {"brand": "A", "count": 2, "share": 0.4}
    assert [item["brand"] for item in data["top_brands"]] == ["A", "B", "C", "D"]
    assert data["new_product_count"] is None
    assert data["new_product_ratio"] is None
    assert "新品" in data["new_product_note"]
    assert data["source"] == "live"
    assert data["source_name"] == "Amazon 搜索"
    assert data["fetched_at"] == NOW.isoformat()
    assert data["available"] is True
    assert adapter.search_calls == [("宠物饮水机", Marketplace.US, 10)]


def test_market_overview_limit_from_additional_params() -> None:
    """additional_params.product_count 控制搜索样本数量。"""
    adapter = FakeAmazonProductAdapter(search_result=_search([_product("A1")]))
    run_market_overview_step(adapter, _intent({"product_count": 3}))
    assert adapter.search_calls == [("宠物饮水机", Marketplace.US, 3)]


def test_market_overview_invalid_product_count_raises() -> None:
    """product_count 非法（非正整数或布尔）时抛 DomainError。"""
    adapter = FakeAmazonProductAdapter()
    with pytest.raises(DomainError):
        run_market_overview_step(adapter, _intent({"product_count": 0}))
    with pytest.raises(DomainError):
        run_market_overview_step(adapter, _intent({"product_count": "abc"}))
    with pytest.raises(DomainError):
        run_market_overview_step(adapter, _intent({"product_count": True}))
    assert adapter.search_calls == []


def test_market_overview_fallback_empty_structure() -> None:
    """默认假适配器返回兜底空结构：空统计 + fallback + Low + 说明。"""
    adapter = FakeAmazonProductAdapter()
    output = run_market_overview_step(adapter, _intent())

    assert output.status is StepStatus.COMPLETED
    assert output.source is DataSource.FALLBACK
    assert output.confidence is Confidence.LOW
    data = output.data
    assert data["total_product_count"] == 0
    assert data["price_stats"]["count"] == 0
    assert data["price_stats"]["average"] is None
    assert data["rating_stats"]["average"] is None
    assert data["review_stats"]["total"] == 0
    assert data["brand_count"] == 0
    assert data["brand_concentration"] is None
    assert data["top_brands"] == []
    assert data["available"] is False
    assert "兜底" in output.message


def test_market_overview_unavailable_even_with_products_is_fallback() -> None:
    """适配器标记不可用时按兜底空结构处理，不输出统计。"""
    adapter = FakeAmazonProductAdapter(
        search_result=_search(
            [_product("A1")], available=False, source=DataSource.FALLBACK, message="抓取失败"
        )
    )
    output = run_market_overview_step(adapter, _intent())
    assert output.data["total_product_count"] == 0
    assert output.confidence is Confidence.LOW
    assert output.source is DataSource.FALLBACK
    assert "抓取失败" in output.message


def test_market_overview_error_propagates_to_pipeline() -> None:
    """适配器抛异常时不在步骤内吞掉，交由编排层统一降级。"""
    adapter = FakeAmazonProductAdapter(search_error=RuntimeError("网络超时"))
    with pytest.raises(RuntimeError):
        run_market_overview_step(adapter, _intent())


# ---------- Listing 完整度与销量估算 ----------


def test_score_listing_quality_full_marks_is_100() -> None:
    """标题充足、5 点、7 图、视频、A+ 得满分 100。"""
    score = score_listing_quality(
        title="x" * 120,
        bullet_count=5,
        image_count=7,
        has_video=True,
        has_a_plus=True,
    )
    assert score == 100


def test_score_listing_quality_partial_and_empty() -> None:
    """部分字段按档位计分，空 Listing 为 0。"""
    assert (
        score_listing_quality(
            title="x" * 80, bullet_count=3, image_count=4, has_video=False, has_a_plus=False
        )
        == 15 + 18 + 18
    )
    assert (
        score_listing_quality(
            title="short", bullet_count=1, image_count=1, has_video=False, has_a_plus=False
        )
        == 5 + 10 + 10
    )
    assert (
        score_listing_quality(
            title="", bullet_count=0, image_count=0, has_video=False, has_a_plus=False
        )
        == 0
    )
    assert (
        score_listing_quality(
            title="x" * 40, bullet_count=99, image_count=99, has_video=True, has_a_plus=True
        )
        == 90
    )


def test_estimate_monthly_sales_prefers_bsr_then_review_count() -> None:
    """有 BSR 时按排名分档估算，无 BSR 时按评论数估算，均无返回 None。"""
    assert estimate_monthly_sales(50, 99999) == (3000, "bsr")
    assert estimate_monthly_sales(1000, 99999) == (1200, "bsr")
    assert estimate_monthly_sales(5000, None) == (400, "bsr")
    assert estimate_monthly_sales(20000, None) == (120, "bsr")
    assert estimate_monthly_sales(50000, None) == (40, "bsr")
    assert estimate_monthly_sales(50001, None) == (10, "bsr")
    assert estimate_monthly_sales(None, 200) == (10, "review_count")
    assert estimate_monthly_sales(None, 0) == (0, "review_count")
    assert estimate_monthly_sales(None, None) == (None, "none")
    assert estimate_monthly_sales(0, 200) == (10, "review_count")


# ---------- 竞品分析 ----------


def test_competitor_step_enriches_details_and_computes_metrics() -> None:
    """搜索后拉取详情，输出竞品指标、价格区间、平均评分与 Listing 完整度。"""
    product = _product("B001", price="25.00", rating=4.0, review_count=100, brand="BrandA")
    adapter = FakeAmazonProductAdapter(
        search_result=_search([product]),
        detail=_detail("B001", price=Decimal("29.99"), rating=4.5, review_count=200, bsr=1200),
    )
    output = run_competitor_step(adapter, _intent())

    assert output.step.value == "competitor"
    assert output.status is StepStatus.COMPLETED
    assert output.source is DataSource.LIVE
    assert output.confidence is Confidence.MEDIUM
    assert adapter.detail_calls == [("B001", Marketplace.US)]
    data = output.data
    assert data["competitor_count"] == 1
    assert data["price_range"] == {"min": 29.99, "max": 29.99}
    assert data["average_rating"] == 4.5
    assert data["available"] is True
    item = data["competitors"][0]
    assert item["asin"] == "B001"
    assert item["price"] == 29.99
    assert item["rating"] == 4.5
    assert item["review_count"] == 200
    assert item["bsr"] == 1200
    assert item["estimated_sales"] == 400
    assert item["estimated_sales_basis"] == "bsr"
    assert item["brand"] == "BrandA"
    assert item["detail_available"] is True
    assert item["listing_quality_score"] == 90
    assert item["source"] == "live"


def test_competitor_step_detail_unavailable_degrades_item_and_marks_mixed() -> None:
    """详情不可用时保留搜索字段，BSR/页面分置空，销量回退评论估算，整体标记 MIXED。"""
    product = _product("B002", price="19.99", rating=4.1, review_count=200, brand="BrandB")
    adapter = FakeAmazonProductAdapter(
        search_result=_search([product]),
        detail=_detail("B002", available=False, source=DataSource.FALLBACK, message="详情兜底"),
    )
    output = run_competitor_step(adapter, _intent())

    assert output.source is DataSource.MIXED
    assert output.confidence is Confidence.LOW
    assert "详情" in output.message
    item = output.data["competitors"][0]
    assert item["asin"] == "B002"
    assert item["price"] == 19.99
    assert item["bsr"] is None
    assert item["listing_quality_score"] is None
    assert item["estimated_sales"] == 10
    assert item["estimated_sales_basis"] == "review_count"
    assert item["detail_available"] is False
    assert item["source"] == "live"


def test_competitor_step_detail_error_is_caught_per_item() -> None:
    """单个详情调用异常不抛出，该竞品降级为基础字段。"""
    product = _product("B003")
    adapter = FakeAmazonProductAdapter(
        search_result=_search([product]),
        detail_error=RuntimeError("详情页超时"),
    )
    output = run_competitor_step(adapter, _intent())
    assert output.data["competitor_count"] == 1
    assert output.data["competitors"][0]["detail_available"] is False
    assert output.source is DataSource.MIXED


def test_competitor_step_fallback_search_returns_empty_structure() -> None:
    """搜索兜底空结构时返回空竞品列表、fallback + Low 与说明。"""
    adapter = FakeAmazonProductAdapter()
    output = run_competitor_step(adapter, _intent())

    assert output.status is StepStatus.COMPLETED
    assert output.source is DataSource.FALLBACK
    assert output.confidence is Confidence.LOW
    assert output.data["competitor_count"] == 0
    assert output.data["competitors"] == []
    assert output.data["price_range"] == {"min": None, "max": None}
    assert output.data["average_rating"] is None
    assert output.data["available"] is False
    assert "兜底" in output.message
    assert adapter.detail_calls == []


def test_competitor_step_unit_search_uses_limit_param() -> None:
    """竞品步骤同样将 product_count 透传给搜索。"""
    adapter = FakeAmazonProductAdapter(search_result=_search([_product("B001")]))
    run_competitor_step(adapter, _intent({"product_count": 2}))
    assert adapter.search_calls == [("宠物饮水机", Marketplace.US, 2)]
