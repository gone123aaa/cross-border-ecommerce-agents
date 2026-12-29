"""OKData 适配器离线测试：HTTP 桩验证鉴权头、幂等键、预算上限、字段映射与降级。"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest

from contexts.product_research.domain.models import (
    Confidence,
    DataSource,
    Marketplace,
    SupplierPlatform,
)
from contexts.product_research.domain.ports import (
    AmazonProductPort,
    CategoryPort,
    KeywordPort,
    ReviewPort,
    SupplierPort,
    TrendPort,
)
from contexts.product_research.infrastructure.fallback_adapters import (
    FallbackAmazonAdapter,
    FallbackTrendAdapter,
)
from contexts.product_research.infrastructure.okdata_adapter import (
    OkDataBudgetError,
    OkDataConfigError,
    OkDataError,
    OkDataHttpClient,
    OkDataResearchAdapter,
)

NOW = "2026-12-26T06:38:08.155Z"
NOW_DT = datetime(2026, 12, 26, 6, 38, 8, 155000, tzinfo=UTC)


def _page(items: list[dict[str, Any]], cost: str = "0.022", *, item: dict | None = None) -> dict:
    data: dict[str, Any] = {"items": items} if item is None else {"item": item}
    return {
        "code": "ok",
        "data": data,
        "meta": {
            "fetched_at": NOW,
            "billing": {"amount": cost, "currency": "USD"},
            "result_status": "complete",
        },
    }


def _make_adapter(handler, *, api_key: str = "okd_unit_test_key", max_calls: int = 20):
    requests: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    client = httpx.Client(transport=httpx.MockTransport(wrapped), timeout=5.0)
    ok_client = OkDataHttpClient(
        "https://api.okdata.online",
        api_key,
        client=client,
        max_calls=max_calls,
    )
    return OkDataResearchAdapter(ok_client), requests


PRODUCT_ROW = {
    "id": "B0ABC12345",
    "title": "Pet Water Fountain",
    "price": 29.99,
    "currency": "USD",
    "rating": 4.6,
    "reviews": 600,
    "sold": 1200,
    "url": "https://www.amazon.com/dp/B0ABC12345",
    "images": ["https://img.example/1.jpg"],
    "shop": {"id": "S1", "name": "BrandA"},
}


def test_client_sends_auth_and_unique_idempotency_key_and_tracks_cost():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=_page([], cost="0.0025"))

    adapter, requests = _make_adapter(handler)
    page = adapter._client.call("amazon.list.search_suggestions", {"query": "cup"})
    adapter._client.call("amazon.list.search_suggestions", {"query": "cup"})
    assert len(requests) == 2
    assert requests[0].headers["Authorization"] == "Bearer okd_unit_test_key"
    assert requests[0].headers["Idempotency-Key"] != requests[1].headers["Idempotency-Key"]
    assert requests[0].url.path == "/v1/amazon/list/search_suggestions"
    assert page.fetched_at == NOW_DT
    assert adapter._client.calls == 2
    assert adapter._client.total_cost == Decimal("0.005")
    adapter._client.reset_run()
    assert adapter._client.calls == 0 and adapter._client.total_cost == Decimal("0")


def test_client_enforces_budget_and_hides_key_and_body_on_errors():
    def ok_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_page([]))

    adapter, requests = _make_adapter(ok_handler, max_calls=1)
    adapter._client.call("amazon.list.search_suggestions", {"query": "cup"})
    with pytest.raises(OkDataBudgetError):
        adapter._client.call("amazon.list.search_suggestions", {"query": "cup"})
    assert len(requests) == 1

    def fail_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="secret-body and key okd_unit_test_key")

    adapter2, _ = _make_adapter(fail_handler)
    with pytest.raises(OkDataError) as exc_info:
        adapter2._client.call("amazon.products.search", {"query": "cup"})
    message = str(exc_info.value)
    assert "secret-body" not in message and "okd_unit_test_key" not in message
    assert "HTTP 500" in message

    adapter3, requests3 = _make_adapter(ok_handler, api_key="")
    with pytest.raises(OkDataConfigError):
        adapter3._client.call("amazon.products.search", {"query": "cup"})
    assert requests3 == []


def test_amazon_search_and_detail_mapping_and_fallback():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/amazon/products/search"):
            return httpx.Response(200, json=_page([PRODUCT_ROW, {"id": "", "title": "bad"}]))
        if request.url.path.endswith("/amazon/products/get"):
            return httpx.Response(
                200,
                json=_page(
                    [],
                    item={
                        **PRODUCT_ROW,
                        "bullets": ["a", "b"],
                        "has_video": True,
                        "ext": {"best_sellers_rank": 123, "has_a_plus": True},
                    },
                ),
            )
        return httpx.Response(404)

    adapter, requests = _make_adapter(handler)
    search = adapter.search_products("pet fountain", Marketplace.US, limit=10)
    assert search.source is DataSource.LIVE
    assert search.available is True
    assert search.fetched_at == NOW_DT
    assert "OKData" in search.source_name
    assert [p.asin for p in search.products] == ["B0ABC12345"]
    p = search.products[0]
    assert p.price == Decimal("29.99") and p.review_count == 600 and p.brand == "BrandA"
    assert requests[0].url.params["query"] == "pet fountain"
    assert requests[0].url.params["country"] == "US"
    assert requests[0].url.params["view"] == "compact"

    detail = adapter.fetch_product_detail("B0ABC12345", Marketplace.UK)
    assert detail.available is True and detail.bsr == 123
    assert detail.bullet_count == 2 and detail.has_video is True and detail.has_a_plus is True
    assert requests[1].url.params["country"] == "GB"

    adapter_err, _ = _make_adapter(lambda _r: httpx.Response(500))
    failed = adapter_err.search_products("x", Marketplace.US, limit=10)
    assert failed.source is DataSource.FALLBACK and failed.available is False
    assert failed.confidence is Confidence.LOW and "HTTP 500" in failed.message


def test_category_tree_review_and_supplier_mapping():
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/amazon/list/bestseller_categories"):
            if request.url.params.get("id") == "C1":
                return httpx.Response(200, json=_page([{"id": "C1-1", "name": "Coffee Makers"}]))
            return httpx.Response(
                200, json=_page([{"id": "C1", "name": "Kitchen"}, {"id": "C2", "name": "Beauty"}])
            )
        if path.endswith("/amazon/products/reviews/list"):
            return httpx.Response(
                200,
                json=_page(
                    [
                        {
                            "id": "R1",
                            "product_id": "B1",
                            "rating": 5,
                            "text": "great",
                            "published_at": "2026-12-01",
                        },
                        {"id": "R2", "product_id": "B1", "rating": 2, "text": "bad"},
                    ]
                ),
            )
        if path.endswith("/alibaba_1688/products/search"):
            return httpx.Response(
                200,
                json=_page(
                    [
                        {
                            "id": "O1",
                            "title": "Portable Coffee Maker",
                            "price": 39.5,
                            "currency": "CNY",
                            "url": "https://detail.1688.com/offer/1.html",
                            "rating": 4.8,
                            "min_order": 50,
                            "shop": {"name": "深圳工厂"},
                        }
                    ]
                ),
            )
        return httpx.Response(404)

    adapter, requests = _make_adapter(handler)
    tree = adapter.fetch_category_tree("Kitchen", Marketplace.US, depth=2)
    assert tree.available is True and tree.tree[0].name == "Kitchen"
    assert [c.name for c in tree.tree[0].children] == ["Coffee Makers"]
    # 该接口不接受 country 参数（真实验证发现传 country 会 400）
    assert all("country" not in dict(r.url.params) for r in requests)

    reviews = adapter.fetch_reviews(["B1"], Marketplace.US, limit=10)
    assert reviews.available is True and len(reviews.reviews) == 2
    assert reviews.reviews[0].rating == 5 and reviews.reviews[1].body == "bad"

    suppliers = adapter.search_suppliers("coffee maker", SupplierPlatform.ALIBABA_1688, limit=10)
    assert suppliers.available is True
    sup = suppliers.suppliers[0]
    assert sup.name == "深圳工厂" and sup.price == Decimal("39.5")
    assert sup.min_order_quantity == 50 and sup.shop_rating == 4.8
    unsupported = adapter.search_suppliers("x", SupplierPlatform.ALIBABA, limit=10)
    assert unsupported.available is False


def test_keyword_suggestions_with_volume_and_fallback():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/amazon/list/search_suggestions"):
            return httpx.Response(
                200,
                json=_page(
                    [
                        {"rank": 1, "name": "pet fountain filter", "heat": 100},
                        {"rank": 2, "name": "pet water fountain", "heat": 80},
                    ],
                    cost="0.0025",
                ),
            )
        if request.url.path.endswith("/amazon/keywords/volume/list"):
            return httpx.Response(
                200,
                json=_page(
                    [
                        {"keyword": "pet fountain filter", "search_index": 1200},
                        {"keyword": "pet water fountain", "search_index": 800},
                    ],
                    cost="0.028",
                ),
            )
        return httpx.Response(404)

    adapter, requests = _make_adapter(handler)
    result = adapter.fetch_keyword_suggestions("pet fountain", Marketplace.US, limit=5)
    assert result.available is True
    assert result.suggestions == ("pet fountain filter", "pet water fountain")
    assert dict(result.volumes) == {"pet fountain filter": 1200, "pet water fountain": 800}
    assert len(requests) == 2

    adapter_err, _ = _make_adapter(lambda _r: httpx.Response(500))
    failed = adapter_err.fetch_keyword_suggestions("x", Marketplace.US, limit=5)
    assert failed.source is DataSource.FALLBACK and failed.available is False


def test_overseas_blocks_mapping_and_partial_failure():
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/walmart/products/search"):
            return httpx.Response(
                200,
                json=_page(
                    [
                        {
                            "id": "W1",
                            "title": "Camp Coffee Kettle",
                            "price": 25.0,
                            "currency": "USD",
                            "rating": 4.7,
                            "reviews": 20,
                        }
                    ]
                ),
            )
        if path.endswith("/walmart/categories/list"):
            return httpx.Response(200, json=_page([{"id": "CAT1", "name": "Home"}]))
        if path.endswith("/walmart/products/bestsellers/list"):
            return httpx.Response(
                200, json=_page([{"id": "W2", "title": "Best Seller Kettle", "price": 20.0}])
            )
        if path.endswith("/ebay/products/sold/list"):
            return httpx.Response(500)
        if path.endswith("/tiktok/shop/products/trending"):
            return httpx.Response(
                200,
                json=_page(
                    [{"id": "T1", "title": "TikTok Kettle", "price": 15.0, "currency": "USD"}]
                ),
            )
        if path.endswith("/tiktok/search/shop_products"):
            return httpx.Response(
                200, json=_page([{"id": "T2", "title": "TikTok Search Kettle", "price": 18.0}])
            )
        return httpx.Response(404)

    adapter, requests = _make_adapter(handler)
    result = adapter.fetch_overseas(
        "camping coffee", Marketplace.US, ["walmart", "ebay", "tiktok_shop"], limit=5
    )
    blocks = {block.key: block for block in result.blocks}
    assert blocks["walmart_search"].available is True
    assert blocks["walmart_search"].items[0].title == "Camp Coffee Kettle"
    assert "via okdata" in blocks["walmart_search"].source_name
    assert blocks["walmart_bestsellers"].items[0].title == "Best Seller Kettle"
    assert blocks["ebay_sold"].available is False
    assert blocks["tiktok_shop_trending"].items[0].title == "TikTok Kettle"
    assert blocks["tiktok_shop_search"].items[0].title == "TikTok Search Kettle"
    assert len(requests) == 6

    adapter_nokey, _ = _make_adapter(handler, api_key="")
    empty = adapter_nokey.fetch_overseas("x", Marketplace.US, ["ebay"], limit=5)
    assert empty.blocks[0].available is False
    assert "API Key" in empty.blocks[0].message


def test_fallback_wrappers_use_primary_when_available_else_secondary():
    class Primary:
        def __init__(self, available: bool):
            self.available = available
            self.calls = 0

        def search_products(self, keyword, marketplace=Marketplace.US, limit=10):
            from contexts.product_research.domain.models import (
                AmazonProduct,
                AmazonSearchResult,
            )

            self.calls += 1
            products = ()
            if self.available:
                products = (
                    AmazonProduct(
                        asin="P1",
                        title="Primary Product",
                        price=None,
                        currency="USD",
                        rating=None,
                        review_count=None,
                        brand="",
                        url="",
                        image_url="",
                        source=DataSource.LIVE,
                        fetched_at=datetime.now(UTC),
                    ),
                )
            return AmazonSearchResult(
                keyword=keyword,
                marketplace=marketplace,
                products=products,
                source=DataSource.LIVE if self.available else DataSource.FALLBACK,
                source_name="okdata",
                fetched_at=datetime.now(UTC),
                confidence=Confidence.LOW,
                available=self.available,
            )

    class Secondary:
        def __init__(self):
            self.calls = 0

        def search_products(self, keyword, marketplace=Marketplace.US, limit=10):
            from contexts.product_research.domain.models import AmazonSearchResult

            self.calls += 1
            return AmazonSearchResult(
                keyword=keyword,
                marketplace=marketplace,
                products=(),
                source=DataSource.FALLBACK,
                source_name="scraper",
                fetched_at=datetime.now(UTC),
                confidence=Confidence.LOW,
                available=False,
            )

    primary = Primary(False)
    secondary = Secondary()
    FallbackAmazonAdapter(primary, secondary).search_products("x")
    assert primary.calls == 1 and secondary.calls == 1
    primary2 = Primary(True)
    secondary2 = Secondary()
    FallbackAmazonAdapter(primary2, secondary2).search_products("x")
    assert primary2.calls == 1 and secondary2.calls == 0


def test_okdata_and_fallback_adapters_satisfy_ports():
    """适配器与回退包装器必须满足端口方法名（防止方法名漂移导致按条降级）。"""
    adapter, _ = _make_adapter(lambda _r: httpx.Response(200, json=_page([])))
    for port in (AmazonProductPort, CategoryPort, ReviewPort, KeywordPort, SupplierPort):
        assert isinstance(adapter, port), port.__name__
    wrapper = FallbackAmazonAdapter(adapter, adapter)
    assert isinstance(wrapper, AmazonProductPort)


def test_trend_mapping_and_fallback():
    """google.history.search_interest 映射趋势点、传 country/window 与空结果降级。"""
    from contexts.product_research.domain.models import TrendSeries

    rows = [
        {
            "keyword": "宠物饮水机",
            "points": [
                {"date": "2025-12-21T00:00:00Z", "search_index": 23},
                {"date": "2025-12-28T00:00:00Z", "search_index": 41},
            ],
        }
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/google/history/search_interest"
        assert request.url.params["keywords"] == "宠物饮水机"
        assert request.url.params["window"] == "12m"
        assert request.url.params["country"] == "US"
        return httpx.Response(200, json=_page(rows, cost="0.022"))

    adapter, _ = _make_adapter(handler)
    series = adapter.fetch_trend("宠物饮水机", Marketplace.US, "12m")
    assert isinstance(series, TrendSeries)
    assert series.available is True
    assert series.source is DataSource.LIVE
    assert series.source_name == "OKData · Google Trends（US）"
    assert [(p.date, p.value) for p in series.points] == [
        ("2025-12-21", Decimal("23")),
        ("2025-12-28", Decimal("41")),
    ]
    assert series.confidence is Confidence.LOW

    empty_adapter, _ = _make_adapter(lambda _r: httpx.Response(200, json=_page([], cost="0.022")))
    empty = empty_adapter.fetch_trend("宠物饮水机", Marketplace.UK, "12m")
    assert empty.available is False
    assert empty.source is DataSource.FALLBACK
    assert "未返回有效趋势数据" in empty.message

    unsupported_adapter, requests = _make_adapter(
        lambda _r: httpx.Response(200, json=_page([]))
    )
    unsupported = unsupported_adapter.fetch_trend("x", Marketplace.US, "custom-range")
    assert unsupported.available is False
    assert requests == []


def test_fallback_trend_adapter_primary_then_okdata():
    """Google Trends 主源可用时返回主源；失败/空序列时回退 OKData 备源。"""
    from contexts.product_research.domain.models import TrendPoint, TrendSeries

    def _series(source_name: str, available: bool, offset: Decimal) -> TrendSeries:
        return TrendSeries(
            keyword="宠物饮水机",
            marketplace=Marketplace.US,
            timeframe="12m",
            points=(
                (TrendPoint(date="2025-12-21", value=offset),) if available else ()
            ),
            source=DataSource.LIVE if available else DataSource.FALLBACK,
            source_name=source_name,
            fetched_at=datetime.now(UTC),
            confidence=Confidence.HIGH if available else Confidence.LOW,
            available=available,
            message="" if available else "google down",
        )

    class Primary:
        def __init__(self, available: bool) -> None:
            self.available = available
            self.calls = 0

        def fetch_trend(self, keyword, marketplace=Marketplace.US, timeframe="12m"):
            self.calls += 1
            return _series("Google Trends", self.available, Decimal("10"))

    class Secondary:
        def __init__(self) -> None:
            self.calls = 0

        def fetch_trend(self, keyword, marketplace=Marketplace.US, timeframe="12m"):
            self.calls += 1
            return _series("OKData · Google Trends", True, Decimal("20"))

    primary = Primary(False)
    secondary = Secondary()
    result = FallbackTrendAdapter(primary, secondary).fetch_trend("宠物饮水机")
    assert result.source_name == "OKData · Google Trends"
    assert result.points[0].value == Decimal("20")
    assert primary.calls == 1 and secondary.calls == 1

    primary_ok = Primary(True)
    secondary_ok = Secondary()
    result_ok = FallbackTrendAdapter(primary_ok, secondary_ok).fetch_trend("宠物饮水机")
    assert result_ok.source_name == "Google Trends"
    assert primary_ok.calls == 1 and secondary_ok.calls == 0


def test_okdata_and_fallback_adapters_satisfy_trend_port():
    """OKData 适配器与趋势回退包装器满足 TrendPort 端口。"""
    adapter, _ = _make_adapter(lambda _r: httpx.Response(200, json=_page([])))
    assert isinstance(adapter, TrendPort)
    assert isinstance(FallbackTrendAdapter(adapter, adapter), TrendPort)
