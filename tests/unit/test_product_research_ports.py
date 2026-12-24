"""阶段 2：选品调研基础设施端口（Protocol）与测试替身契约测试（离线）。"""

import inspect
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from contexts.product_research.domain.models import (
    AmazonProduct,
    AmazonProductDetail,
    AmazonSearchResult,
    Confidence,
    DataSource,
    Marketplace,
    TrendPoint,
    TrendSeries,
)
from contexts.product_research.domain.ports import AmazonProductPort, LLMPort, TrendPort
from contexts.product_research.infrastructure.fake_data_adapters import (
    FakeAmazonProductAdapter,
    FakeTrendAdapter,
)
from contexts.product_research.infrastructure.fake_llm_adapter import FakeLLMAdapter
from contexts.product_research.infrastructure.llm_adapter import LLMError

NOW = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)


def test_ports_are_protocols_with_expected_methods():
    """LLM、Amazon 数据源与趋势数据源均以 Protocol 暴露约定方法。"""
    expected = {
        LLMPort: ["chat"],
        AmazonProductPort: ["search_products", "fetch_product_detail"],
        TrendPort: ["fetch_trend"],
    }
    for protocol, methods in expected.items():
        assert getattr(protocol, "_is_protocol", False), protocol.__name__
        for method in methods:
            assert callable(getattr(protocol, method)), f"{protocol.__name__}.{method}"


def test_port_signatures():
    """端口方法签名与调用约定一致。"""
    assert list(inspect.signature(LLMPort.chat).parameters) == [
        "self",
        "system_prompt",
        "user_prompt",
    ]
    assert list(inspect.signature(AmazonProductPort.search_products).parameters) == [
        "self",
        "keyword",
        "marketplace",
        "limit",
    ]
    assert list(inspect.signature(AmazonProductPort.fetch_product_detail).parameters) == [
        "self",
        "asin",
        "marketplace",
    ]
    assert list(inspect.signature(TrendPort.fetch_trend).parameters) == [
        "self",
        "keyword",
        "marketplace",
        "timeframe",
    ]


def test_fake_adapters_satisfy_ports():
    """测试替身结构上满足各自端口约定。"""
    assert isinstance(FakeLLMAdapter(), LLMPort)
    assert isinstance(FakeAmazonProductAdapter(), AmazonProductPort)
    assert isinstance(FakeTrendAdapter(), TrendPort)


def test_fake_llm_adapter_records_calls_and_queues_responses():
    """假 LLM 按顺序返回响应并记录每次调用的提示词。"""
    fake = FakeLLMAdapter(responses=["first", "second"], default_response="fallback")

    assert fake.chat("sys-1", "user-1") == "first"
    assert fake.chat("sys-2", "user-2") == "second"
    assert fake.chat("sys-3", "user-3") == "fallback"
    assert fake.calls == [("sys-1", "user-1"), ("sys-2", "user-2"), ("sys-3", "user-3")]


def test_fake_llm_adapter_raises_queued_exception_and_exhaustion():
    """假 LLM 可注入异常；无响应且无默认值时报错。"""
    error = RuntimeError("llm down")
    fake = FakeLLMAdapter(responses=[error])

    with pytest.raises(RuntimeError, match="llm down"):
        fake.chat("sys", "user")

    empty = FakeLLMAdapter()
    with pytest.raises(LLMError):
        empty.chat("sys", "user")


def _assert_fallback_meta(result, expected_source_name: str):
    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.source_name == expected_source_name
    assert result.fetched_at == NOW
    assert result.message


def test_fake_amazon_default_fallback_marks_source_and_records_calls():
    """假 Amazon 适配器默认返回兜底空结构，显式标记 source=fallback 与 Low。"""
    fake = FakeAmazonProductAdapter(now=lambda: NOW)

    search = fake.search_products("wireless mouse", Marketplace.UK, 5)
    detail = fake.fetch_product_detail("B000TEST01", Marketplace.US)

    assert search.keyword == "wireless mouse"
    assert search.marketplace is Marketplace.UK
    assert search.products == ()
    _assert_fallback_meta(search, "兜底数据")
    assert detail.asin == "B000TEST01"
    assert detail.marketplace is Marketplace.US
    assert detail.title == ""
    assert detail.bullet_count == 0
    _assert_fallback_meta(detail, "兜底数据")
    assert fake.search_calls == [("wireless mouse", Marketplace.UK, 5)]
    assert fake.detail_calls == [("B000TEST01", Marketplace.US)]


def test_fake_amazon_returns_configured_results_and_raises_configured_errors():
    """假 Amazon 适配器可返回预置结果，也可模拟异常。"""
    product = AmazonProduct(
        asin="B000TEST01",
        title="Acme Mouse",
        price=Decimal("29.99"),
        currency="USD",
        rating=4.5,
        review_count=1234,
        brand="Acme",
        url="https://www.amazon.com/dp/B000TEST01",
        image_url="https://img.example/mouse.jpg",
        source=DataSource.LIVE,
        fetched_at=NOW,
    )
    search_result = AmazonSearchResult(
        keyword="mouse",
        marketplace=Marketplace.US,
        products=(product,),
        source=DataSource.LIVE,
        source_name="Amazon 搜索结果页（amazon.com）",
        fetched_at=NOW,
        confidence=Confidence.MEDIUM,
        available=True,
        message="ok",
    )
    detail_result = AmazonProductDetail(
        asin="B000TEST01",
        marketplace=Marketplace.US,
        title="Acme Mouse",
        brand="Acme",
        price=Decimal("29.99"),
        currency="USD",
        rating=4.5,
        review_count=1234,
        bullet_count=5,
        image_count=6,
        has_video=True,
        has_a_plus=False,
        bsr=1234,
        source=DataSource.LIVE,
        source_name="Amazon 商品详情页（amazon.com）",
        fetched_at=NOW,
        confidence=Confidence.HIGH,
        available=True,
        message="",
    )
    fake = FakeAmazonProductAdapter(search_result=search_result, detail=detail_result)

    assert fake.search_products("mouse") is search_result
    assert fake.fetch_product_detail("B000TEST01") is detail_result

    failing = FakeAmazonProductAdapter(
        search_error=RuntimeError("search boom"),
        detail_error=RuntimeError("detail boom"),
    )
    with pytest.raises(RuntimeError, match="search boom"):
        failing.search_products("mouse")
    with pytest.raises(RuntimeError, match="detail boom"):
        failing.fetch_product_detail("B000TEST01")


def test_fake_trend_default_fallback_marks_source_and_records_calls():
    """假趋势适配器默认返回兜底空结构与 fallback 标识。"""
    fake = FakeTrendAdapter(now=lambda: NOW)

    series = fake.fetch_trend("mouse", Marketplace.DE, "12m")

    assert series.keyword == "mouse"
    assert series.marketplace is Marketplace.DE
    assert series.timeframe == "12m"
    assert series.points == ()
    _assert_fallback_meta(series, "兜底数据")
    assert fake.calls == [("mouse", Marketplace.DE, "12m")]


def test_fake_trend_returns_configured_series_and_raises_configured_error():
    """假趋势适配器可返回预置序列，也可模拟异常。"""
    point = TrendPoint(date="2026-01-01", value=Decimal("50"))
    series = TrendSeries(
        keyword="mouse",
        marketplace=Marketplace.US,
        timeframe="12m",
        points=(point,),
        source=DataSource.LIVE,
        source_name="Google Trends（美国）",
        fetched_at=NOW,
        confidence=Confidence.LOW,
        available=True,
        message="",
    )
    fake = FakeTrendAdapter(trend_series=series)
    assert fake.fetch_trend("mouse") is series

    failing = FakeTrendAdapter(error=RuntimeError("trend boom"))
    with pytest.raises(RuntimeError, match="trend boom"):
        failing.fetch_trend("mouse")
