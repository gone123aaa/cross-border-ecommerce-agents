"""选品调研数据源自动回退包装器：优先主数据源（OKData），失败或空结果回退现有抓取。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal

from contexts.product_research.domain.models import (
    DEFAULT_MARKETPLACE,
    AmazonProductDetail,
    AmazonSearchResult,
    CategoryTreeResult,
    KeywordSuggestionResult,
    Marketplace,
    ReviewFetchResult,
    SupplierPlatform,
    SupplierSearchResult,
    TrendSeries,
)


class FallbackTrendAdapter:
    """趋势端口：主源（Google Trends 抓取）不可用或空结果时回退备源（OKData）。"""

    def __init__(self, primary: object, secondary: object) -> None:
        self._primary = primary
        self._secondary = secondary

    def fetch_trend(
        self,
        keyword: str,
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        timeframe: str = "12m",
    ) -> TrendSeries:
        result = self._primary.fetch_trend(keyword, marketplace, timeframe)  # type: ignore[attr-defined]
        if result.available and result.points:
            return result
        fallback = self._secondary.fetch_trend(keyword, marketplace, timeframe)  # type: ignore[attr-defined]
        if not fallback.available and result.message:
            return replace(
                fallback,
                message=f"{fallback.message}；Google Trends 原失败原因：{result.message}",
            )
        return fallback


class FallbackAmazonAdapter:
    """Amazon 商品/详情端口：主源不可用时回退备源。"""

    def __init__(self, primary: object, secondary: object) -> None:
        self._primary = primary
        self._secondary = secondary

    def search_products(
        self, keyword: str, marketplace: Marketplace = DEFAULT_MARKETPLACE, limit: int = 10
    ) -> AmazonSearchResult:
        result = self._primary.search_products(keyword, marketplace, limit)  # type: ignore[attr-defined]
        if result.available and result.products:
            return result
        return self._secondary.search_products(keyword, marketplace, limit)  # type: ignore[attr-defined]

    def fetch_product_detail(
        self, asin: str, marketplace: Marketplace = DEFAULT_MARKETPLACE
    ) -> AmazonProductDetail:
        result = self._primary.fetch_product_detail(asin, marketplace)  # type: ignore[attr-defined]
        if result.available and result.title:
            return result
        return self._secondary.fetch_product_detail(asin, marketplace)  # type: ignore[attr-defined]


class FallbackCategoryAdapter:
    """类目端口：主源不可用时回退备源。"""

    def __init__(self, primary: object, secondary: object) -> None:
        self._primary = primary
        self._secondary = secondary

    def fetch_category_tree(
        self,
        category_name: str,
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        depth: int = 2,
    ) -> CategoryTreeResult:
        result = self._primary.fetch_category_tree(category_name, marketplace, depth)  # type: ignore[attr-defined]
        if result.available and result.tree:
            return result
        return self._secondary.fetch_category_tree(category_name, marketplace, depth)  # type: ignore[attr-defined]


class FallbackReviewAdapter:
    """评论端口：主源不可用时回退备源。"""

    def __init__(self, primary: object, secondary: object) -> None:
        self._primary = primary
        self._secondary = secondary

    def fetch_reviews(
        self,
        asins: Sequence[str],
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        limit: int = 20,
    ) -> ReviewFetchResult:
        result = self._primary.fetch_reviews(asins, marketplace, limit)  # type: ignore[attr-defined]
        if result.available and result.reviews:
            return result
        return self._secondary.fetch_reviews(asins, marketplace, limit)  # type: ignore[attr-defined]


class FallbackKeywordAdapter:
    """关键词端口：主源不可用时回退备源。"""

    def __init__(self, primary: object, secondary: object) -> None:
        self._primary = primary
        self._secondary = secondary

    def fetch_keyword_suggestions(
        self,
        seed_keyword: str,
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        limit: int = 20,
    ) -> KeywordSuggestionResult:
        result = self._primary.fetch_keyword_suggestions(seed_keyword, marketplace, limit)  # type: ignore[attr-defined]
        if result.available and result.suggestions:
            return result
        return self._secondary.fetch_keyword_suggestions(seed_keyword, marketplace, limit)  # type: ignore[attr-defined]


class FallbackSupplierAdapter:
    """供应商端口：主源不可用时回退备源。"""

    def __init__(self, primary: object, secondary: object) -> None:
        self._primary = primary
        self._secondary = secondary

    def search_suppliers(
        self,
        product_name: str,
        platform: SupplierPlatform = SupplierPlatform.ALIBABA_1688,
        min_price: Decimal | None = None,
        max_price: Decimal | None = None,
        min_order_quantity: int | None = None,
        limit: int = 10,
    ) -> SupplierSearchResult:
        result = self._primary.search_suppliers(  # type: ignore[attr-defined]
            product_name, platform, min_price, max_price, min_order_quantity, limit
        )
        if result.available and result.suppliers:
            return result
        return self._secondary.search_suppliers(  # type: ignore[attr-defined]
            product_name, platform, min_price, max_price, min_order_quantity, limit
        )
