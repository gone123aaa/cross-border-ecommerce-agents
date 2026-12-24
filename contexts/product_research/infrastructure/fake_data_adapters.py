"""选品调研外部数据源测试替身（Amazon 与趋势）。

默认返回兜底空结构并显式标记 source=fallback、confidence=Low、available=False，
用于阶段 3 应用层编排测试与契约测试；不发起任何网络请求。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from decimal import Decimal

from contexts.product_research.domain.models import (
    DEFAULT_CATEGORY_DEPTH,
    DEFAULT_KEYWORD_COUNT,
    DEFAULT_MARKETPLACE,
    DEFAULT_PRODUCT_COUNT,
    DEFAULT_REVIEW_COUNT,
    DEFAULT_SUPPLIER_COUNT,
    AmazonProductDetail,
    AmazonSearchResult,
    CategoryTreeResult,
    Confidence,
    DataSource,
    KeywordSuggestionResult,
    Marketplace,
    ReviewFetchResult,
    SupplierPlatform,
    SupplierSearchResult,
    TrendSeries,
)

FALLBACK_SOURCE_NAME = "兜底数据"


def _utc_now() -> datetime:
    """返回当前 UTC 时间（带时区）。"""
    return datetime.now(UTC)


class FakeAmazonProductAdapter:
    """内存假 Amazon 适配器：结构上满足 AmazonProductPort。"""

    def __init__(
        self,
        *,
        search_result: AmazonSearchResult | None = None,
        detail: AmazonProductDetail | None = None,
        search_error: Exception | None = None,
        detail_error: Exception | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """初始化假 Amazon 适配器。

        Args:
            search_result: 预置搜索结果；为 None 时返回兜底空结构。
            detail: 预置商品详情；为 None 时返回兜底空结构。
            search_error: 调用 search_products 时抛出的异常（可选）。
            detail_error: 调用 fetch_product_detail 时抛出的异常（可选）。
            now: 获取时间的时钟函数，默认 UTC 当前时间。
        """
        self._search_result = search_result
        self._detail = detail
        self._search_error = search_error
        self._detail_error = detail_error
        self._now = now or _utc_now
        self.search_calls: list[tuple[str, Marketplace, int]] = []
        self.detail_calls: list[tuple[str, Marketplace]] = []

    def search_products(
        self,
        keyword: str,
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        limit: int = DEFAULT_PRODUCT_COUNT,
    ) -> AmazonSearchResult:
        """记录调用并返回预置结果/兜底空结构，或抛出预置异常。"""
        self.search_calls.append((keyword, marketplace, limit))
        if self._search_error is not None:
            raise self._search_error
        if self._search_result is not None:
            return self._search_result
        return AmazonSearchResult(
            keyword=keyword,
            marketplace=marketplace,
            products=(),
            source=DataSource.FALLBACK,
            source_name=FALLBACK_SOURCE_NAME,
            fetched_at=self._now(),
            confidence=Confidence.LOW,
            available=False,
            message="兜底数据：未提供真实 Amazon 搜索结果，已显式标记为 fallback",
        )

    def fetch_product_detail(
        self,
        asin: str,
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
    ) -> AmazonProductDetail:
        """记录调用并返回预置详情/兜底空结构，或抛出预置异常。"""
        self.detail_calls.append((asin, marketplace))
        if self._detail_error is not None:
            raise self._detail_error
        if self._detail is not None:
            return self._detail
        return AmazonProductDetail(
            asin=asin,
            marketplace=marketplace,
            title="",
            brand="",
            price=None,
            currency="USD",
            rating=None,
            review_count=None,
            bullet_count=0,
            image_count=0,
            has_video=False,
            has_a_plus=False,
            bsr=None,
            source=DataSource.FALLBACK,
            source_name=FALLBACK_SOURCE_NAME,
            fetched_at=self._now(),
            confidence=Confidence.LOW,
            available=False,
            message="兜底数据：未提供真实 Amazon 商品详情，已显式标记为 fallback",
        )


class FakeTrendAdapter:
    """内存假趋势适配器：结构上满足 TrendPort。"""

    def __init__(
        self,
        *,
        trend_series: TrendSeries | None = None,
        error: Exception | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """初始化假趋势适配器。

        Args:
            trend_series: 预置趋势序列；为 None 时返回兜底空序列。
            error: 调用 fetch_trend 时抛出的异常（可选）。
            now: 获取时间的时钟函数，默认 UTC 当前时间。
        """
        self._trend_series = trend_series
        self._error = error
        self._now = now or _utc_now
        self.calls: list[tuple[str, Marketplace, str]] = []

    def fetch_trend(
        self,
        keyword: str,
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        timeframe: str = "12m",
    ) -> TrendSeries:
        """记录调用并返回预置序列/兜底空序列，或抛出预置异常。"""
        self.calls.append((keyword, marketplace, timeframe))
        if self._error is not None:
            raise self._error
        if self._trend_series is not None:
            return self._trend_series
        return TrendSeries(
            keyword=keyword,
            marketplace=marketplace,
            timeframe=timeframe,
            points=(),
            source=DataSource.FALLBACK,
            source_name=FALLBACK_SOURCE_NAME,
            fetched_at=self._now(),
            confidence=Confidence.LOW,
            available=False,
            message="兜底数据：未提供真实趋势数据，已显式标记为 fallback",
        )


class FakeCategoryAdapter:
    """内存假类目适配器：结构上满足 CategoryPort。"""

    def __init__(
        self,
        *,
        category_tree: CategoryTreeResult | None = None,
        error: Exception | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """初始化假类目适配器。

        Args:
            category_tree: 预置类目树结果；为 None 时返回兜底空树。
            error: 调用 fetch_category_tree 时抛出的异常（可选）。
            now: 获取时间的时钟函数，默认 UTC 当前时间。
        """
        self._category_tree = category_tree
        self._error = error
        self._now = now or _utc_now
        self.calls: list[tuple[str, Marketplace, int]] = []

    def fetch_category_tree(
        self,
        category_name: str,
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        depth: int = DEFAULT_CATEGORY_DEPTH,
    ) -> CategoryTreeResult:
        """记录调用并返回预置类目树/兜底空树，或抛出预置异常。"""
        self.calls.append((category_name, marketplace, depth))
        if self._error is not None:
            raise self._error
        if self._category_tree is not None:
            return self._category_tree
        return CategoryTreeResult(
            category_name=category_name,
            marketplace=marketplace,
            depth=depth,
            tree=(),
            source=DataSource.FALLBACK,
            source_name=FALLBACK_SOURCE_NAME,
            fetched_at=self._now(),
            confidence=Confidence.LOW,
            available=False,
            message="兜底数据：未提供真实类目数据，已显式标记为 fallback",
        )


class FakeReviewAdapter:
    """内存假评论适配器：结构上满足 ReviewPort。"""

    def __init__(
        self,
        *,
        review_result: ReviewFetchResult | None = None,
        error: Exception | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """初始化假评论适配器。

        Args:
            review_result: 预置评论抓取结果；为 None 时返回兜底空结构。
            error: 调用 fetch_reviews 时抛出的异常（可选）。
            now: 获取时间的时钟函数，默认 UTC 当前时间。
        """
        self._review_result = review_result
        self._error = error
        self._now = now or _utc_now
        self.calls: list[tuple[tuple[str, ...], Marketplace, int]] = []

    def fetch_reviews(
        self,
        asins: Sequence[str],
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        limit: int = DEFAULT_REVIEW_COUNT,
    ) -> ReviewFetchResult:
        """记录调用并返回预置评论结果/兜底空结构，或抛出预置异常。"""
        normalized_asins = tuple(asins)
        self.calls.append((normalized_asins, marketplace, limit))
        if self._error is not None:
            raise self._error
        if self._review_result is not None:
            return self._review_result
        return ReviewFetchResult(
            asins=normalized_asins,
            marketplace=marketplace,
            limit=limit,
            reviews=(),
            source=DataSource.FALLBACK,
            source_name=FALLBACK_SOURCE_NAME,
            fetched_at=self._now(),
            confidence=Confidence.LOW,
            available=False,
            message="兜底数据：未提供真实评论数据，已显式标记为 fallback",
        )


class FakeKeywordAdapter:
    """内存假关键词适配器：结构上满足 KeywordPort。"""

    def __init__(
        self,
        *,
        suggestion_result: KeywordSuggestionResult | None = None,
        error: Exception | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """初始化假关键词适配器。

        Args:
            suggestion_result: 预置搜索建议结果；为 None 时返回兜底空结构。
            error: 调用 fetch_keyword_suggestions 时抛出的异常（可选）。
            now: 获取时间的时钟函数，默认 UTC 当前时间。
        """
        self._suggestion_result = suggestion_result
        self._error = error
        self._now = now or _utc_now
        self.calls: list[tuple[str, Marketplace, int]] = []

    def fetch_keyword_suggestions(
        self,
        seed_keyword: str,
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        limit: int = DEFAULT_KEYWORD_COUNT,
    ) -> KeywordSuggestionResult:
        """记录调用并返回预置建议/兜底空结构，或抛出预置异常。"""
        self.calls.append((seed_keyword, marketplace, limit))
        if self._error is not None:
            raise self._error
        if self._suggestion_result is not None:
            return self._suggestion_result
        return KeywordSuggestionResult(
            seed_keyword=seed_keyword,
            marketplace=marketplace,
            limit=limit,
            suggestions=(),
            source=DataSource.FALLBACK,
            source_name=FALLBACK_SOURCE_NAME,
            fetched_at=self._now(),
            confidence=Confidence.LOW,
            available=False,
            message="兜底数据：未提供真实关键词建议，已显式标记为 fallback",
        )


class FakeSupplierAdapter:
    """内存假供应商适配器：结构上满足 SupplierPort。"""

    def __init__(
        self,
        *,
        search_result: SupplierSearchResult | None = None,
        error: Exception | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """初始化假供应商适配器。

        Args:
            search_result: 预置供应商寻源结果；为 None 时返回兜底空结构。
            error: 调用 search_suppliers 时抛出的异常（可选）。
            now: 获取时间的时钟函数，默认 UTC 当前时间。
        """
        self._search_result = search_result
        self._error = error
        self._now = now or _utc_now
        self.calls: list[
            tuple[
                str,
                SupplierPlatform,
                Decimal | None,
                Decimal | None,
                int | None,
                int,
            ]
        ] = []

    def search_suppliers(
        self,
        product_name: str,
        platform: SupplierPlatform = SupplierPlatform.ALIBABA_1688,
        min_price: Decimal | None = None,
        max_price: Decimal | None = None,
        min_order_quantity: int | None = None,
        limit: int = DEFAULT_SUPPLIER_COUNT,
    ) -> SupplierSearchResult:
        """记录调用并返回预置结果/兜底空结构，或抛出预置异常。"""
        self.calls.append(
            (product_name, platform, min_price, max_price, min_order_quantity, limit)
        )
        if self._error is not None:
            raise self._error
        if self._search_result is not None:
            return self._search_result
        return SupplierSearchResult(
            product_name=product_name,
            platform=platform,
            suppliers=(),
            source=DataSource.FALLBACK,
            source_name=FALLBACK_SOURCE_NAME,
            fetched_at=self._now(),
            confidence=Confidence.LOW,
            available=False,
            message="兜底数据：未提供真实供应商数据，已显式标记为 fallback",
        )
