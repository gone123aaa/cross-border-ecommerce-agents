"""OKData 付费数据 API 适配器（选品调研可选数据源，HTTP 直连）。

实现现有 Amazon/Category/Review/Keyword/Supplier 端口与海外补充 OverseasPort：
- 每次调用带 Authorization Bearer 与唯一 Idempotency-Key；
- 统计调用次数与 meta.billing.amount，超过单次调用上限直接拒绝（不发请求）；
- 错误消息不包含 API Key 或服务端响应正文；
- 失败或未配置 Key 时按现有语义返回 fallback 结果，不阻断整条流程。
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from contexts.product_research.domain.models import (
    DEFAULT_MARKETPLACE,
    AmazonProduct,
    AmazonProductDetail,
    AmazonSearchResult,
    CategoryNode,
    CategoryTreeResult,
    Confidence,
    DataSource,
    KeywordSuggestionResult,
    Marketplace,
    OverseasBlock,
    OverseasItem,
    OverseasResult,
    ReviewFetchResult,
    ReviewItem,
    SupplierItem,
    SupplierPlatform,
    SupplierSearchResult,
    TrendPoint,
    TrendSeries,
)

_MARKETPLACE_COUNTRY = {
    Marketplace.US: "US",
    Marketplace.UK: "GB",
    Marketplace.DE: "DE",
    Marketplace.JP: "JP",
    Marketplace.CA: "CA",
}
_MARKETPLACE_CURRENCY = {
    Marketplace.US: "USD",
    Marketplace.UK: "GBP",
    Marketplace.DE: "EUR",
    Marketplace.JP: "JPY",
    Marketplace.CA: "CAD",
}
_OKDATA_SOURCE_PREFIX = "OKData"
# OKData google.history.search_interest 支持的 window 值映射
_TREND_WINDOW_BY_TIMEFRAME: dict[str, str] = {
    "12m": "12m",
    "6m": "12m",
    "3m": "90d",
    "30d": "30d",
    "90d": "90d",
    "5y": "5y",
    "today 12-m": "12m",
    "today 6-m": "12m",
    "today 3-m": "90d",
    "now 30-d": "30d",
    "today 5-y": "5y",
}


class OkDataError(Exception):
    """OKData 调用失败（消息不含 Key 与响应正文）。"""


class OkDataConfigError(OkDataError):
    """未配置 OKData API Key。"""


class OkDataBudgetError(OkDataError):
    """超过单次调研的 OKData 调用次数上限。"""


def _to_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _to_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        if isinstance(value, float):
            return int(value) if value.is_integer() else None
        parsed = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    return int(parsed) if parsed.is_finite() and parsed == int(parsed) else None


def _to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed == parsed else None


def _parse_dt(value: Any) -> datetime:
    if isinstance(value, str) and value.strip():
        try:
            text = value.strip().replace("Z", "+00:00")
            parsed = datetime.fromisoformat(text)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=UTC)
            return parsed.astimezone(UTC)
        except ValueError:
            pass
    return datetime.now(UTC)


@dataclass(frozen=True)
class OkDataPage:
    """一次 OKData 调用的解析结果（条目/单对象、获取时间与费用）。"""

    items: tuple[Mapping[str, Any], ...]
    item: Mapping[str, Any] | None
    fetched_at: datetime
    cost: Decimal


class OkDataHttpClient:
    """OKData HTTP 客户端：认证、幂等键、调用计数与费用统计、错误脱敏。"""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        client: httpx.Client | None = None,
        timeout_seconds: float = 30.0,
        max_calls: int = 20,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = (api_key or "").strip()
        self._client = client or httpx.Client(timeout=timeout_seconds)
        self._owns_client = client is None
        self._timeout_seconds = timeout_seconds
        self._max_calls = max(int(max_calls), 1)
        self.calls = 0
        self.total_cost = Decimal("0")

    def close(self) -> None:
        """关闭内部创建的 HTTP 客户端。"""
        if self._owns_client:
            self._client.close()

    @property
    def max_calls(self) -> int:
        """单次调研允许的最大调用次数。"""
        return self._max_calls

    def reset_run(self) -> None:
        """开始新的一次调研：清零调用次数与累计费用。"""
        self.calls = 0
        self.total_cost = Decimal("0")

    def new_run_client(self) -> OkDataHttpClient:
        """创建共享 HTTP 客户端但拥有独立调用计数/费用的运行级客户端。"""
        return OkDataHttpClient(
            self._base_url,
            self._api_key,
            client=self._client,
            timeout_seconds=self._timeout_seconds,
            max_calls=self._max_calls,
        )

    def call(self, capability_id: str, params: Mapping[str, Any] | None = None) -> OkDataPage:
        """调用一个 OKData 接口（GET），返回解析后的数据页。

        Raises:
            OkDataConfigError: 未配置 API Key。
            OkDataBudgetError: 已达到单次调用次数上限（不发请求）。
            OkDataError: HTTP 失败、业务码非 ok 或响应结构非法。
        """
        if not self._api_key:
            raise OkDataConfigError("OKDATA_API_KEY 未配置")
        if self.calls >= self._max_calls:
            raise OkDataBudgetError(f"已达单次 OKData 调用上限 {self._max_calls}")
        path = "/v1/" + capability_id.replace(".", "/")
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Idempotency-Key": str(uuid.uuid4()),
        }
        try:
            response = self._client.get(
                f"{self._base_url}{path}", params=params or {}, headers=headers
            )
        except httpx.HTTPError as exc:
            raise OkDataError(f"{capability_id} 请求失败：{exc.__class__.__name__}") from exc
        if response.status_code >= 400:
            raise OkDataError(f"{capability_id} HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise OkDataError(f"{capability_id} 响应不是合法 JSON") from exc
        if not isinstance(payload, Mapping) or payload.get("code") != "ok":
            code = payload.get("code") if isinstance(payload, Mapping) else "invalid"
            raise OkDataError(f"{capability_id} 返回失败：{code}")
        self.calls += 1
        meta = payload.get("meta") if isinstance(payload.get("meta"), Mapping) else {}
        billing = meta.get("billing") if isinstance(meta.get("billing"), Mapping) else {}
        cost = _to_decimal(billing.get("amount")) or Decimal("0")
        self.total_cost += cost
        fetched_at = _parse_dt(meta.get("fetched_at"))
        data = payload.get("data") if isinstance(payload.get("data"), Mapping) else {}
        raw_items = data.get("items")
        items = (
            tuple(item for item in raw_items if isinstance(item, Mapping))
            if isinstance(raw_items, list)
            else ()
        )
        raw_item = data.get("item")
        item = raw_item if isinstance(raw_item, Mapping) else None
        return OkDataPage(items=items, item=item, fetched_at=fetched_at, cost=cost)


def _fail_message(action: str, exc: Exception) -> str:
    """生成不含 Key/响应正文的降级说明。"""
    if isinstance(exc, OkDataConfigError):
        return f"{action}不可用：OKData 未配置 API Key，已降级"
    if isinstance(exc, OkDataBudgetError):
        return f"{action}不可用：{exc}，已降级"
    if isinstance(exc, OkDataError):
        return f"{action}不可用：{exc}，已降级"
    return f"{action}不可用：{exc.__class__.__name__}，已降级"


def _trend_points_from_items(
    items: Sequence[Mapping[str, Any]], keyword: str
) -> tuple[TrendPoint, ...]:
    """把 google.history.search_interest 返回的 keyword_history 条目映射为趋势点。"""
    target: Mapping[str, Any] | None = None
    for item in items:
        if str(item.get("keyword") or "").strip() == keyword:
            target = item
            break
    if target is None and items:
        target = items[0]
    if target is None:
        return ()
    raw_points = target.get("points")
    if not isinstance(raw_points, list):
        return ()
    points: list[TrendPoint] = []
    for raw in raw_points:
        if not isinstance(raw, Mapping):
            continue
        raw_date = raw.get("date")
        if not isinstance(raw_date, str) or not raw_date.strip():
            continue
        value = _to_decimal(raw.get("search_index"))
        if value is None:
            value = _to_decimal(raw.get("value"))
        if value is None:
            continue
        points.append(TrendPoint(date=raw_date.strip()[:10], value=value))
    return tuple(points)


def _product_from_row(
    row: Mapping[str, Any],
    marketplace: Marketplace,
    fetched_at: datetime,
    source_name: str,
) -> AmazonProduct | None:
    asin = str(row.get("id") or "").strip()
    title = str(row.get("title") or "").strip()
    if not asin or not title:
        return None
    shop = row.get("shop") if isinstance(row.get("shop"), Mapping) else {}
    images = row.get("images") if isinstance(row.get("images"), list) else []
    image_url = str(images[0]) if images and isinstance(images[0], str) else ""
    return AmazonProduct(
        asin=asin,
        title=title,
        price=_to_decimal(row.get("price")),
        currency=str(row.get("currency") or _MARKETPLACE_CURRENCY.get(marketplace, "USD")),
        rating=_to_float(row.get("rating")),
        review_count=_to_int(row.get("reviews")),
        brand=str(shop.get("name") or row.get("brand") or ""),
        url=str(row.get("url") or ""),
        image_url=image_url,
        source=DataSource.LIVE,
        fetched_at=fetched_at,
    )


def _overseas_items(
    rows: Sequence[Mapping[str, Any]], limit: int, marketplace: Marketplace
) -> tuple[OverseasItem, ...]:
    items: list[OverseasItem] = []
    for row in rows:
        title = str(row.get("title") or "").strip()
        if not title:
            continue
        shop = row.get("shop") if isinstance(row.get("shop"), Mapping) else {}
        items.append(
            OverseasItem(
                title=title,
                url=str(row.get("url") or ""),
                price=_to_decimal(row.get("price")),
                currency=str(row.get("currency") or ""),
                rating=_to_float(row.get("rating")),
                sold=_to_int(row.get("sold")),
                reviews=_to_int(row.get("reviews")),
                shop=str(shop.get("name") or row.get("seller") or ""),
            )
        )
        if len(items) >= limit:
            break
    return tuple(items)


class OkDataResearchAdapter:
    """OKData 选品调研适配器：实现 Amazon/类目/评论/关键词/供应商与海外补充端口。"""

    def __init__(self, client: OkDataHttpClient) -> None:
        self._client = client

    def close(self) -> None:
        """关闭底层客户端。"""
        self._client.close()

    # ---------- 趋势（Google Trends via OKData） ----------

    def fetch_trend(
        self,
        keyword: str,
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        timeframe: str = "12m",
    ) -> TrendSeries:
        """通过 google.history.search_interest 获取关键词趋势，失败/空结果按 fallback 降级。"""
        keyword_clean = keyword.strip()
        if not keyword_clean:
            raise ValueError("搜索关键词不能为空")
        timeframe_clean = timeframe.strip()
        if not timeframe_clean:
            raise ValueError("时间范围不能为空")
        country = _MARKETPLACE_COUNTRY[marketplace]
        source_name = f"OKData · Google Trends（{country}）"
        window = _TREND_WINDOW_BY_TIMEFRAME.get(timeframe_clean)
        if window is None:
            return TrendSeries(
                keyword=keyword_clean,
                marketplace=marketplace,
                timeframe=timeframe_clean,
                points=(),
                source=DataSource.FALLBACK,
                source_name=source_name,
                fetched_at=datetime.now(UTC),
                confidence=Confidence.LOW,
                available=False,
                message=f"OKData Google Trends 不支持时间范围 {timeframe_clean}",
            )
        try:
            page = self._client.call(
                "google.history.search_interest",
                {"keywords": [keyword_clean], "window": window, "country": country},
            )
        except Exception as exc:  # noqa: BLE001 - 数据源失败按 fallback 降级
            return TrendSeries(
                keyword=keyword_clean,
                marketplace=marketplace,
                timeframe=timeframe_clean,
                points=(),
                source=DataSource.FALLBACK,
                source_name=source_name,
                fetched_at=datetime.now(UTC),
                confidence=Confidence.LOW,
                available=False,
                message=_fail_message("Google Trends", exc),
            )
        points = _trend_points_from_items(page.items, keyword_clean)
        if not points:
            return TrendSeries(
                keyword=keyword_clean,
                marketplace=marketplace,
                timeframe=timeframe_clean,
                points=(),
                source=DataSource.FALLBACK,
                source_name=source_name,
                fetched_at=page.fetched_at,
                confidence=Confidence.LOW,
                available=False,
                message="OKData Google Trends 未返回有效趋势数据",
            )
        if len(points) >= 8:
            confidence = Confidence.HIGH
        elif len(points) >= 4:
            confidence = Confidence.MEDIUM
        else:
            confidence = Confidence.LOW
        return TrendSeries(
            keyword=keyword_clean,
            marketplace=marketplace,
            timeframe=timeframe_clean,
            points=points,
            source=DataSource.LIVE,
            source_name=source_name,
            fetched_at=page.fetched_at,
            confidence=confidence,
            available=True,
        )

    # ---------- Amazon 商品搜索/详情 ----------

    def search_products(
        self, keyword: str, marketplace: Marketplace = DEFAULT_MARKETPLACE, limit: int = 10
    ) -> AmazonSearchResult:
        """通过 amazon.products.search 获取 Amazon 商品搜索列表。"""
        source_name = "OKData · 亚马逊商品搜索（amazon.products.search）"
        try:
            page = self._client.call(
                "amazon.products.search",
                {
                    "query": keyword,
                    "country": _MARKETPLACE_COUNTRY[marketplace],
                    "view": "compact",
                },
            )
        except Exception as exc:  # noqa: BLE001 - 数据源失败按 fallback 降级
            return AmazonSearchResult(
                keyword=keyword,
                marketplace=marketplace,
                products=(),
                source=DataSource.FALLBACK,
                source_name=source_name,
                fetched_at=datetime.now(UTC),
                confidence=Confidence.LOW,
                available=False,
                message=_fail_message("Amazon 商品搜索", exc),
            )
        products = tuple(
            product
            for row in page.items
            if (product := _product_from_row(row, marketplace, page.fetched_at, source_name))
            is not None
        )[:limit]
        if not products:
            return AmazonSearchResult(
                keyword=keyword,
                marketplace=marketplace,
                products=(),
                source=DataSource.FALLBACK,
                source_name=source_name,
                fetched_at=page.fetched_at,
                confidence=Confidence.LOW,
                available=False,
                message="OKData 未返回 Amazon 商品",
            )
        confidence = Confidence.HIGH if len(products) >= min(5, limit) else Confidence.MEDIUM
        return AmazonSearchResult(
            keyword=keyword,
            marketplace=marketplace,
            products=products,
            source=DataSource.LIVE,
            source_name=source_name,
            fetched_at=page.fetched_at,
            confidence=confidence,
            available=True,
        )

    def fetch_product_detail(
        self, asin: str, marketplace: Marketplace = DEFAULT_MARKETPLACE
    ) -> AmazonProductDetail:
        """通过 amazon.products.get 获取 Amazon 商品详情。"""
        source_name = "OKData · 亚马逊商品详情（amazon.products.get）"
        try:
            page = self._client.call(
                "amazon.products.get",
                {"id": asin, "country": _MARKETPLACE_COUNTRY[marketplace], "view": "compact"},
            )
        except Exception as exc:  # noqa: BLE001
            message = _fail_message("Amazon 商品详情", exc)
            return self._detail_fallback(asin, marketplace, source_name, message)
        row = page.item or (page.items[0] if page.items else None)
        title = str(row.get("title") or "").strip() if row else ""
        if row is None or not title:
            return self._detail_fallback(
                asin, marketplace, source_name, "OKData 未返回 Amazon 商品详情"
            )
        shop = row.get("shop") if isinstance(row.get("shop"), Mapping) else {}
        ext = row.get("ext") if isinstance(row.get("ext"), Mapping) else {}
        bullets = row.get("bullets") or row.get("features") or row.get("bullet_points") or []
        images = row.get("images") if isinstance(row.get("images"), list) else []
        return AmazonProductDetail(
            asin=str(row.get("id") or asin),
            marketplace=marketplace,
            title=title,
            brand=str(shop.get("name") or row.get("brand") or ""),
            price=_to_decimal(row.get("price")),
            currency=str(row.get("currency") or _MARKETPLACE_CURRENCY.get(marketplace, "USD")),
            rating=_to_float(row.get("rating")),
            review_count=_to_int(row.get("reviews")),
            bullet_count=len(bullets) if isinstance(bullets, list) else 0,
            image_count=len(images),
            has_video=bool(row.get("has_video") or ext.get("has_video")),
            has_a_plus=bool(row.get("has_a_plus") or ext.get("has_a_plus")),
            bsr=_to_int(row.get("bsr") or ext.get("bsr") or ext.get("best_sellers_rank")),
            source=DataSource.LIVE,
            source_name=source_name,
            fetched_at=page.fetched_at,
            confidence=Confidence.HIGH,
            available=True,
        )

    @staticmethod
    def _detail_fallback(
        asin: str, marketplace: Marketplace, source_name: str, message: str
    ) -> AmazonProductDetail:
        return AmazonProductDetail(
            asin=asin,
            marketplace=marketplace,
            title="",
            brand="",
            price=None,
            currency=_MARKETPLACE_CURRENCY.get(marketplace, "USD"),
            rating=None,
            review_count=None,
            bullet_count=0,
            image_count=0,
            has_video=False,
            has_a_plus=False,
            bsr=None,
            source=DataSource.FALLBACK,
            source_name=source_name,
            fetched_at=datetime.now(UTC),
            confidence=Confidence.LOW,
            available=False,
            message=message,
        )

    # ---------- 类目穿透 ----------

    def fetch_category_tree(
        self,
        category_name: str,
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        depth: int = 2,
    ) -> CategoryTreeResult:
        """通过 amazon.list.bestseller_categories 构建类目树（按深度最多下钻一层）。"""
        source_name = "OKData · 亚马逊畅销榜类目（amazon.list.bestseller_categories）"
        try:
            page = self._client.call(
                "amazon.list.bestseller_categories", {"view": "compact"}
            )
        except Exception as exc:  # noqa: BLE001
            return self._category_fallback(
                category_name, marketplace, depth, source_name, _fail_message("Amazon 类目", exc)
            )
        roots = [
            CategoryNode(
                name=str(row.get("name") or row.get("name_en") or row.get("id") or "").strip(),
                node_id=str(row.get("id") or "").strip(),
                level=_to_int(row.get("level")) or 1,
            )
            for row in page.items
            if str(row.get("name") or "").strip()
        ]
        if not roots:
            return self._category_fallback(
                category_name, marketplace, depth, source_name, "OKData 未返回 Amazon 类目"
            )
        tree = tuple(roots)
        wanted = (category_name or "").strip().casefold()
        if wanted and depth >= 2:
            match = next((node for node in roots if wanted in node.name.casefold()), None)
            if match is not None and match.node_id:
                try:
                    child_page = self._client.call(
                        "amazon.list.bestseller_categories",
                        {"id": match.node_id, "view": "compact"},
                    )
                    children = tuple(
                        CategoryNode(
                            name=str(row.get("name") or row.get("id") or "").strip(),
                            node_id=str(row.get("id") or "").strip(),
                            level=(match.level + 1),
                        )
                        for row in child_page.items
                        if str(row.get("name") or "").strip()
                    )
                    if children:
                        tree = (CategoryNode(
                            name=match.name,
                            node_id=match.node_id,
                            level=match.level,
                            children=children,
                        ),)
                except Exception:  # noqa: BLE001 - 子类目失败保留根类目
                    pass
        return CategoryTreeResult(
            category_name=category_name,
            marketplace=marketplace,
            depth=depth,
            tree=tree,
            source=DataSource.LIVE,
            source_name=source_name,
            fetched_at=page.fetched_at,
            confidence=Confidence.HIGH if len(tree) >= min(5, 10) else Confidence.MEDIUM,
            available=True,
        )

    @staticmethod
    def _category_fallback(
        category_name: str,
        marketplace: Marketplace,
        depth: int,
        source_name: str,
        message: str,
    ) -> CategoryTreeResult:
        return CategoryTreeResult(
            category_name=category_name,
            marketplace=marketplace,
            depth=depth,
            tree=(),
            source=DataSource.FALLBACK,
            source_name=source_name,
            fetched_at=datetime.now(UTC),
            confidence=Confidence.LOW,
            available=False,
            message=message,
        )

    # ---------- 评论 ----------

    def fetch_reviews(
        self,
        asins: Sequence[str],
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        limit: int = 20,
    ) -> ReviewFetchResult:
        """通过 amazon.products.reviews.list 逐 ASIN 获取评论（每 ASIN 通常 10 条）。"""
        source_name = "OKData · 亚马逊商品评论（amazon.products.reviews.list）"
        cleaned = [str(item).strip() for item in asins if str(item).strip()]
        reviews: list[ReviewItem] = []
        fetched_at: datetime | None = None
        last_error = ""
        for asin in cleaned:
            if len(reviews) >= limit:
                break
            try:
                page = self._client.call(
                    "amazon.products.reviews.list",
                    {"id": asin, "country": _MARKETPLACE_COUNTRY[marketplace], "view": "compact"},
                )
            except Exception as exc:  # noqa: BLE001
                last_error = _fail_message("Amazon 评论", exc)
                break
            fetched_at = fetched_at or page.fetched_at
            for row in page.items:
                rating = _to_int(row.get("rating"))
                text = str(row.get("text") or row.get("translation") or "").strip()
                if rating is None or rating < 1 or rating > 5:
                    continue
                reviews.append(
                    ReviewItem(
                        review_id=str(row.get("id") or f"{asin}-{len(reviews)}"),
                        asin=str(row.get("product_id") or asin),
                        rating=rating,
                        title="",
                        body=text,
                        reviewed_at=str(row.get("published_at") or ""),
                    )
                )
                if len(reviews) >= limit:
                    break
        if not reviews:
            return ReviewFetchResult(
                asins=tuple(cleaned),
                marketplace=marketplace,
                limit=limit,
                reviews=(),
                source=DataSource.FALLBACK,
                source_name=source_name,
                fetched_at=fetched_at or datetime.now(UTC),
                confidence=Confidence.LOW,
                available=False,
                message=last_error or "OKData 未返回 Amazon 评论",
            )
        return ReviewFetchResult(
            asins=tuple(cleaned),
            marketplace=marketplace,
            limit=limit,
            reviews=tuple(reviews),
            source=DataSource.LIVE,
            source_name=source_name,
            fetched_at=fetched_at or datetime.now(UTC),
            confidence=Confidence.MEDIUM if reviews else Confidence.LOW,
            available=True,
        )

    # ---------- 关键词 ----------

    def fetch_keyword_suggestions(
        self,
        seed_keyword: str,
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        limit: int = 20,
    ) -> KeywordSuggestionResult:
        """通过 amazon.list.search_suggestions（+ 可选搜索量）返回关键词建议。"""
        source_name = "OKData · 亚马逊搜索联想词（amazon.list.search_suggestions）"
        try:
            page = self._client.call(
                "amazon.list.search_suggestions",
                {"query": seed_keyword, "view": "brief"},
            )
        except Exception as exc:  # noqa: BLE001
            return self._keyword_fallback(
                seed_keyword, marketplace, limit, source_name, _fail_message("Amazon 关键词", exc)
            )
        suggestions: list[str] = []
        for row in page.items:
            text = ""
            if isinstance(row, str):
                text = row.strip()
            else:
                for key in ("name", "keyword", "query", "text", "title", "suggestion"):
                    value = row.get(key)
                    if isinstance(value, str) and value.strip():
                        text = value.strip()
                        break
            if text and text not in suggestions:
                suggestions.append(text)
            if len(suggestions) >= limit:
                break
        if not suggestions:
            return self._keyword_fallback(
                seed_keyword, marketplace, limit, source_name, "OKData 未返回关键词建议"
            )
        volumes: tuple[tuple[str, int], ...] = ()
        try:
            volume_page = self._client.call(
                "amazon.keywords.volume.list",
                {"query": ",".join(suggestions[:20]), "view": "compact"},
            )
            collected: list[tuple[str, int]] = []
            for row in volume_page.items:
                kw = str(row.get("keyword") or "").strip()
                # 真实契约中搜索量字段为 search_index（keyword_related 对象）
                volume = _to_int(row.get("search_index")) or _to_int(row.get("search_volume"))
                if kw and volume is not None and volume >= 0:
                    collected.append((kw, volume))
            volumes = tuple(collected)
        except Exception:  # noqa: BLE001 - 搜索量失败不影响联想词结果
            volumes = ()
        return KeywordSuggestionResult(
            seed_keyword=seed_keyword,
            marketplace=marketplace,
            limit=limit,
            suggestions=tuple(suggestions),
            source=DataSource.LIVE,
            source_name=source_name,
            fetched_at=page.fetched_at,
            confidence=Confidence.HIGH if len(suggestions) >= min(5, limit) else Confidence.MEDIUM,
            available=True,
            message="" if volumes else "搜索量为空（OKData 未返回或查询失败）",
            volumes=volumes,
        )

    @staticmethod
    def _keyword_fallback(
        seed_keyword: str,
        marketplace: Marketplace,
        limit: int,
        source_name: str,
        message: str,
    ) -> KeywordSuggestionResult:
        return KeywordSuggestionResult(
            seed_keyword=seed_keyword,
            marketplace=marketplace,
            limit=limit,
            suggestions=(),
            source=DataSource.FALLBACK,
            source_name=source_name,
            fetched_at=datetime.now(UTC),
            confidence=Confidence.LOW,
            available=False,
            message=message,
        )

    # ---------- 供应商 ----------

    def search_suppliers(
        self,
        product_name: str,
        platform: SupplierPlatform = SupplierPlatform.ALIBABA_1688,
        min_price: Decimal | None = None,
        max_price: Decimal | None = None,
        min_order_quantity: int | None = None,
        limit: int = 10,
    ) -> SupplierSearchResult:
        """通过 alibaba_1688.products.search 获取 1688 供应商报价。"""
        source_name = "OKData · 1688 商品搜索（alibaba_1688.products.search）"
        if platform is not SupplierPlatform.ALIBABA_1688:
            return self._supplier_fallback(
                product_name, platform, source_name, "OKData 仅支持 1688 供应商搜索"
            )
        params: dict[str, Any] = {"query": product_name, "view": "compact"}
        if min_price is not None:
            params["price_min"] = format(min_price, "f")
        if max_price is not None:
            params["price_max"] = format(max_price, "f")
        try:
            page = self._client.call("alibaba_1688.products.search", params)
        except Exception as exc:  # noqa: BLE001
            return self._supplier_fallback(
                product_name, platform, source_name, _fail_message("1688 供应商搜索", exc)
            )
        suppliers: list[SupplierItem] = []
        for row in page.items:
            title = str(row.get("title") or "").strip()
            if not title:
                continue
            shop = row.get("shop") if isinstance(row.get("shop"), Mapping) else {}
            ext = row.get("ext") if isinstance(row.get("ext"), Mapping) else {}
            moq = (
                _to_int(row.get("min_order"))
                or _to_int(row.get("moq"))
                or _to_int(ext.get("min_order_quantity"))
                or _to_int(ext.get("moq"))
            )
            if min_order_quantity is not None and moq is not None and moq < min_order_quantity:
                continue
            suppliers.append(
                SupplierItem(
                    name=str(shop.get("name") or title),
                    platform=platform,
                    price=_to_decimal(row.get("price")),
                    min_order_quantity=moq,
                    shop_rating=_to_float(shop.get("rating") or row.get("rating")),
                    url=str(row.get("url") or ""),
                    currency=str(row.get("currency") or "CNY"),
                )
            )
            if len(suppliers) >= limit:
                break
        if not suppliers:
            return self._supplier_fallback(
                product_name, platform, source_name, "OKData 未返回 1688 供应商"
            )
        return SupplierSearchResult(
            product_name=product_name,
            platform=platform,
            suppliers=tuple(suppliers),
            source=DataSource.LIVE,
            source_name=source_name,
            fetched_at=page.fetched_at,
            confidence=Confidence.HIGH if len(suppliers) >= min(5, limit) else Confidence.MEDIUM,
            available=True,
        )

    @staticmethod
    def _supplier_fallback(
        product_name: str,
        platform: SupplierPlatform,
        source_name: str,
        message: str,
    ) -> SupplierSearchResult:
        return SupplierSearchResult(
            product_name=product_name,
            platform=platform,
            suppliers=(),
            source=DataSource.FALLBACK,
            source_name=source_name,
            fetched_at=datetime.now(UTC),
            confidence=Confidence.LOW,
            available=False,
            message=message,
        )

    # ---------- 海外补充 ----------

    def fetch_overseas(
        self,
        keyword: str,
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        sources: Sequence[str] = (),
        limit: int = 10,
    ) -> OverseasResult:
        """按所选海外数据源抓取 Walmart / eBay / TikTok Shop 数据块。"""
        blocks: list[OverseasBlock] = []
        for source in sources:
            if source == "walmart":
                blocks.extend(self._walmart_blocks(keyword, limit))
            elif source == "ebay":
                blocks.append(self._ebay_block(keyword, limit))
            elif source == "tiktok_shop":
                blocks.extend(self._tiktok_blocks(keyword, limit))
        return OverseasResult(keyword=keyword, marketplace=marketplace, blocks=tuple(blocks))

    def _overseas_block(
        self,
        key: str,
        label: str,
        source_name: str,
        capability: str,
        params: Mapping[str, Any],
        limit: int,
        marketplace: Marketplace,
    ) -> OverseasBlock:
        try:
            page = self._client.call(capability, params)
        except Exception as exc:  # noqa: BLE001
            return OverseasBlock(
                key=key,
                label=label,
                source=DataSource.FALLBACK,
                source_name=source_name,
                fetched_at=datetime.now(UTC),
                available=False,
                message=_fail_message(label, exc),
            )
        items = _overseas_items(page.items, limit, marketplace)
        if not items:
            return OverseasBlock(
                key=key,
                label=label,
                source=DataSource.FALLBACK,
                source_name=source_name,
                fetched_at=page.fetched_at,
                available=False,
                message=f"OKData 未返回 {label} 数据",
            )
        return OverseasBlock(
            key=key,
            label=label,
            source=DataSource.LIVE,
            source_name=source_name,
            fetched_at=page.fetched_at,
            available=True,
            items=items,
        )

    def _walmart_blocks(self, keyword: str, limit: int) -> list[OverseasBlock]:
        blocks = [
            self._overseas_block(
                "walmart_search",
                "Walmart 商品搜索",
                "Walmart via okdata（walmart.products.search）",
                "walmart.products.search",
                {"query": keyword, "view": "compact"},
                limit,
                DEFAULT_MARKETPLACE,
            )
        ]
        try:
            categories = self._client.call(
                "walmart.categories.list", {"view": "compact"}
            )
            first = next(
                (str(row.get("id")) for row in categories.items if row.get("id")), ""
            )
            if first:
                blocks.append(
                    self._overseas_block(
                        "walmart_bestsellers",
                        "Walmart 畅销榜",
                        "Walmart via okdata（walmart.products.bestsellers.list）",
                        "walmart.products.bestsellers.list",
                        {"id": first, "view": "compact"},
                        limit,
                        DEFAULT_MARKETPLACE,
                    )
                )
        except Exception:  # noqa: BLE001 - 畅销榜失败不影响搜索块
            pass
        return blocks

    def _ebay_block(self, keyword: str, limit: int) -> OverseasBlock:
        return self._overseas_block(
            "ebay_sold",
            "eBay 近 7 天已售",
            "eBay via okdata（ebay.products.sold.list）",
            "ebay.products.sold.list",
            {"query": keyword, "days": "7", "view": "compact"},
            limit,
            DEFAULT_MARKETPLACE,
        )

    def _tiktok_blocks(self, keyword: str, limit: int) -> list[OverseasBlock]:
        return [
            self._overseas_block(
                "tiktok_shop_trending",
                "TikTok Shop 热卖榜",
                "TikTok Shop via okdata（tiktok.shop.products.trending）",
                "tiktok.shop.products.trending",
                {"country": "MY", "view": "compact"},
                limit,
                DEFAULT_MARKETPLACE,
            ),
            self._overseas_block(
                "tiktok_shop_search",
                "TikTok Shop 商品搜索",
                "TikTok Shop via okdata（tiktok.search.shop_products）",
                "tiktok.search.shop_products",
                {"query": keyword, "country": "US", "view": "compact"},
                limit,
                DEFAULT_MARKETPLACE,
            ),
        ]
