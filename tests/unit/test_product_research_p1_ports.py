"""选品调研 P1 端口（类目/评论/关键词/供应商）与假适配器契约测试（离线）。"""

import inspect
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from contexts.product_research.domain.models import (
    CategoryNode,
    CategoryTreeResult,
    Confidence,
    DataSource,
    KeywordSuggestionResult,
    Marketplace,
    ReviewFetchResult,
    ReviewItem,
    SupplierItem,
    SupplierPlatform,
    SupplierSearchResult,
)
from contexts.product_research.domain.ports import (
    CategoryPort,
    KeywordPort,
    ReviewPort,
    SupplierPort,
)
from contexts.product_research.infrastructure.fake_data_adapters import (
    FakeCategoryAdapter,
    FakeKeywordAdapter,
    FakeReviewAdapter,
    FakeSupplierAdapter,
)

NOW = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)


def test_p1_ports_are_protocols_with_expected_methods() -> None:
    """P1 四个数据端口均以 Protocol 暴露约定方法。"""
    expected = {
        CategoryPort: ["fetch_category_tree"],
        ReviewPort: ["fetch_reviews"],
        KeywordPort: ["fetch_keyword_suggestions"],
        SupplierPort: ["search_suppliers"],
    }
    for protocol, methods in expected.items():
        assert getattr(protocol, "_is_protocol", False), protocol.__name__
        for method in methods:
            assert callable(getattr(protocol, method)), f"{protocol.__name__}.{method}"


def test_p1_port_signatures() -> None:
    """P1 端口方法签名与输入输出约定一致。"""
    assert list(inspect.signature(CategoryPort.fetch_category_tree).parameters) == [
        "self",
        "category_name",
        "marketplace",
        "depth",
    ]
    assert list(inspect.signature(ReviewPort.fetch_reviews).parameters) == [
        "self",
        "asins",
        "marketplace",
        "limit",
    ]
    assert list(
        inspect.signature(KeywordPort.fetch_keyword_suggestions).parameters
    ) == [
        "self",
        "seed_keyword",
        "marketplace",
        "limit",
    ]
    assert list(inspect.signature(SupplierPort.search_suppliers).parameters) == [
        "self",
        "product_name",
        "platform",
        "min_price",
        "max_price",
        "min_order_quantity",
        "limit",
    ]


def test_fake_p1_adapters_satisfy_ports() -> None:
    """P1 测试替身结构上满足各自端口约定。"""
    assert isinstance(FakeCategoryAdapter(), CategoryPort)
    assert isinstance(FakeReviewAdapter(), ReviewPort)
    assert isinstance(FakeKeywordAdapter(), KeywordPort)
    assert isinstance(FakeSupplierAdapter(), SupplierPort)


def _assert_fallback_meta(result, expected_source_name: str = "兜底数据") -> None:
    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.source_name == expected_source_name
    assert result.fetched_at == NOW
    assert result.message


def test_fake_category_default_fallback_marks_source_and_records_calls() -> None:
    """假类目适配器默认返回兜底空结构、记录调用并显式标记 fallback。"""
    fake = FakeCategoryAdapter(now=lambda: NOW)

    result = fake.fetch_category_tree("Pet Supplies", Marketplace.US, 3)

    assert result.category_name == "Pet Supplies"
    assert result.marketplace is Marketplace.US
    assert result.depth == 3
    assert result.tree == ()
    _assert_fallback_meta(result)
    assert fake.calls == [("Pet Supplies", Marketplace.US, 3)]


def test_fake_category_returns_configured_result_and_raises_error() -> None:
    """假类目适配器可返回预置结果与抛出预置异常。"""
    node = CategoryNode(
        name="Pet Supplies",
        node_id="pet-supplies",
        level=0,
        bsr_benchmark=1200,
        market_size_estimate="月均销量约 10 万件（估算）",
        children=(),
    )
    configured = CategoryTreeResult(
        category_name="Pet Supplies",
        marketplace=Marketplace.US,
        depth=2,
        tree=(node,),
        source=DataSource.LIVE,
        source_name="Amazon 类目树（amazon.com）",
        fetched_at=NOW,
        confidence=Confidence.MEDIUM,
        available=True,
        message="",
    )
    assert FakeCategoryAdapter(category_tree=configured).fetch_category_tree(
        "Pet Supplies"
    ) is configured

    with pytest.raises(RuntimeError, match="category boom"):
        FakeCategoryAdapter(error=RuntimeError("category boom")).fetch_category_tree(
            "Pet Supplies"
        )


def test_fake_review_default_fallback_marks_source_and_records_calls() -> None:
    """假评论适配器默认返回兜底空结构并记录 ASIN 列表与站点。"""
    fake = FakeReviewAdapter(now=lambda: NOW)

    result = fake.fetch_reviews(["B001", "B002"], Marketplace.UK, 15)

    assert result.asins == ("B001", "B002")
    assert result.marketplace is Marketplace.UK
    assert result.limit == 15
    assert result.reviews == ()
    _assert_fallback_meta(result)
    assert fake.calls == [(("B001", "B002"), Marketplace.UK, 15)]


def test_fake_review_returns_configured_result_and_raises_error() -> None:
    """假评论适配器可返回预置评论与抛出预置异常。"""
    item = ReviewItem(
        review_id="R001",
        asin="B001",
        rating=5,
        title="Great",
        body="Very quiet and easy to clean",
        reviewed_at="2026-12-01",
    )
    configured = ReviewFetchResult(
        asins=("B001",),
        marketplace=Marketplace.US,
        limit=10,
        reviews=(item,),
        source=DataSource.LIVE,
        source_name="Amazon 评论页（amazon.com）",
        fetched_at=NOW,
        confidence=Confidence.MEDIUM,
        available=True,
        message="",
    )
    assert FakeReviewAdapter(review_result=configured).fetch_reviews(["B001"]) is (
        configured
    )

    with pytest.raises(RuntimeError, match="review boom"):
        FakeReviewAdapter(error=RuntimeError("review boom")).fetch_reviews(["B001"])


def test_fake_keyword_default_fallback_marks_source_and_records_calls() -> None:
    """假关键词适配器默认返回兜底空建议结构并记录调用。"""
    fake = FakeKeywordAdapter(now=lambda: NOW)

    result = fake.fetch_keyword_suggestions("water fountain", Marketplace.DE, 12)

    assert result.seed_keyword == "water fountain"
    assert result.marketplace is Marketplace.DE
    assert result.limit == 12
    assert result.suggestions == ()
    _assert_fallback_meta(result)
    assert fake.calls == [("water fountain", Marketplace.DE, 12)]


def test_fake_keyword_returns_configured_result_and_raises_error() -> None:
    """假关键词适配器可返回预置建议与抛出预置异常。"""
    configured = KeywordSuggestionResult(
        seed_keyword="water fountain",
        marketplace=Marketplace.US,
        limit=10,
        suggestions=("pet water fountain", "quiet water fountain"),
        source=DataSource.LIVE,
        source_name="Amazon 搜索建议（amazon.com）",
        fetched_at=NOW,
        confidence=Confidence.MEDIUM,
        available=True,
        message="",
    )
    assert FakeKeywordAdapter(suggestion_result=configured).fetch_keyword_suggestions(
        "water fountain"
    ) is configured

    with pytest.raises(RuntimeError, match="keyword boom"):
        FakeKeywordAdapter(error=RuntimeError("keyword boom")).fetch_keyword_suggestions(
            "water fountain"
        )


def test_fake_supplier_default_fallback_marks_source_and_records_calls() -> None:
    """假供应商适配器默认返回兜底空结构并记录筛选参数。"""
    fake = FakeSupplierAdapter(now=lambda: NOW)

    result = fake.search_suppliers(
        "宠物饮水机",
        SupplierPlatform.ALIBABA,
        Decimal("1.00"),
        Decimal("20.00"),
        50,
        8,
    )

    assert result.product_name == "宠物饮水机"
    assert result.platform is SupplierPlatform.ALIBABA
    assert result.suppliers == ()
    _assert_fallback_meta(result)
    assert fake.calls == [
        (
            "宠物饮水机",
            SupplierPlatform.ALIBABA,
            Decimal("1.00"),
            Decimal("20.00"),
            50,
            8,
        )
    ]


def test_fake_supplier_returns_configured_result_and_raises_error() -> None:
    """假供应商适配器可返回预置结果与抛出预置异常。"""
    supplier = SupplierItem(
        name="深圳某宠物用品厂",
        platform=SupplierPlatform.ALIBABA_1688,
        price=Decimal("18.50"),
        min_order_quantity=50,
        shop_rating=4.9,
        revenue="年营收 1000 万",
        contact="contact@example.com",
        url="https://example.com/supplier/1",
        currency="CNY",
    )
    configured = SupplierSearchResult(
        product_name="宠物饮水机",
        platform=SupplierPlatform.ALIBABA_1688,
        suppliers=(supplier,),
        source=DataSource.LIVE,
        source_name="1688 搜索结果页",
        fetched_at=NOW,
        confidence=Confidence.MEDIUM,
        available=True,
        message="",
    )
    assert FakeSupplierAdapter(search_result=configured).search_suppliers(
        "宠物饮水机"
    ) is configured

    with pytest.raises(RuntimeError, match="supplier boom"):
        FakeSupplierAdapter(error=RuntimeError("supplier boom")).search_suppliers(
            "宠物饮水机"
        )
