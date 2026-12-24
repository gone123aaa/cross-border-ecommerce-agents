"""Amazon 商品数据适配器（基于合规 HTTP 客户端解析搜索页与详情页）。

抓取失败、被阻断或解析不到数据时返回空结构：source=fallback、confidence=Low、
available=False，并带用户可读说明。解析规则仅依赖通用页面结构，不绕过任何校验。
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import quote, quote_plus, urljoin

from bs4 import BeautifulSoup, Tag

from contexts.product_research.domain.models import (
    DEFAULT_MARKETPLACE,
    DEFAULT_PRODUCT_COUNT,
    AmazonProduct,
    AmazonProductDetail,
    AmazonSearchResult,
    Confidence,
    DataSource,
    Marketplace,
)
from contexts.product_research.infrastructure.compliance_http import (
    ComplianceHttpClient,
    CrawlerError,
)

MARKETPLACE_DOMAINS: dict[Marketplace, str] = {
    Marketplace.US: "amazon.com",
    Marketplace.UK: "amazon.co.uk",
    Marketplace.DE: "amazon.de",
    Marketplace.JP: "amazon.co.jp",
    Marketplace.CA: "amazon.ca",
}

MARKETPLACE_CURRENCIES: dict[Marketplace, str] = {
    Marketplace.US: "USD",
    Marketplace.UK: "GBP",
    Marketplace.DE: "EUR",
    Marketplace.JP: "JPY",
    Marketplace.CA: "CAD",
}

# 价格文本中可识别的 ISO 币种代码（大小写不敏感，RMB 归并为 CNY）
_CURRENCY_CODES: dict[str, str] = {
    "SGD": "SGD",
    "USD": "USD",
    "GBP": "GBP",
    "EUR": "EUR",
    "CAD": "CAD",
    "JPY": "JPY",
    "CNY": "CNY",
    "RMB": "CNY",
    "AUD": "AUD",
}
_CURRENCY_CODE_PATTERN = re.compile(r"(?<![A-Z])(" + "|".join(_CURRENCY_CODES) + r")(?![A-Z])")
# 币种符号按长度从长到短匹配，避免 US$/CA$ 被误判为 S$/A$
_CURRENCY_SYMBOLS: tuple[tuple[str, str], ...] = (
    ("SG$", "SGD"),
    ("US$", "USD"),
    ("CA$", "CAD"),
    ("C$", "CAD"),
    ("A$", "AUD"),
    ("S$", "SGD"),
    ("£", "GBP"),
    ("€", "EUR"),
    ("￥", "JPY"),
    ("¥", "JPY"),
)
_DETAIL_PRICE_REGION_SELECTORS = (
    "#corePrice_feature_div",
    "#corePriceDisplay_desktop_feature_div",
    "#apex_desktop",
    "#price",
    "#buybox",
)

_CARD_SELECTORS = (
    'div[data-component-type="s-search-result"]',
    "div.s-result-item[data-asin]",
)
_TITLE_SELECTORS = (
    '[data-cy="title-recipe"] h2 a span',
    '[data-cy="title-recipe"] h2 span',
    "h2 a span",
    "h2 span",
)
_LINK_SELECTORS = (
    '[data-cy="title-recipe"] h2 a',
    "h2 a",
)
_BRAND_SELECTORS = (
    '[data-cy="title-recipe"] .a-row.a-size-base.a-color-secondary span.a-color-base',
    "div.a-row.a-size-base.a-color-secondary span.a-size-base-plus",
    "h2.a-size-mini span",
)
_BLOCKED_BRAND_TEXTS = frozenset({"sponsored", "ad", "广告", "赞助"})


def _utc_now() -> datetime:
    """返回当前 UTC 时间（带时区）。"""
    return datetime.now(UTC)


def _resolve_marketplace(marketplace: Marketplace | str) -> Marketplace:
    """将站点枚举或字符串规范化为 Marketplace；非法值抛 ValueError。"""
    if isinstance(marketplace, Marketplace):
        return marketplace
    try:
        return Marketplace(str(marketplace).strip().upper())
    except ValueError as exc:
        raise ValueError(f"不支持的站点: {marketplace}") from exc


def _clean_text(node: Tag | None) -> str:
    """提取节点文本并合并空白；节点缺失返回空串。"""
    if node is None:
        return ""
    return " ".join(node.get_text(" ", strip=True).split())


def _parse_currency(*texts: str, default: str) -> str:
    """按顺序从候选文本识别 ISO 币种代码；无法识别时回退默认币种。

    Args:
        *texts: 候选文本（如符号节点、offscreen 价格文本），按优先级排列。
        default: 站点默认货币代码（如 MARKETPLACE_CURRENCIES 中的值）。

    Returns:
        ISO 4217 币种代码字符串；裸 "$" 或未知符号/代码时返回 default。
    """
    for text in texts:
        cleaned = text.replace("\u00a0", " ").strip().upper()
        if not cleaned:
            continue
        # 优先识别明确的币种代码，如 SGD36.45 / RMB 36.45
        code_match = _CURRENCY_CODE_PATTERN.search(cleaned)
        if code_match:
            return _CURRENCY_CODES[code_match.group(1)]
        # 再识别币种符号，如 S$ / US$ / € / ￥
        for symbol, code in _CURRENCY_SYMBOLS:
            if symbol in cleaned:
                return code
    return default


def _parse_decimal_price(text: str) -> Decimal | None:
    """从价格文本中提取金额；兼容千分位逗号与逗号小数（如 29,99）。"""
    cleaned = text.replace("\u00a0", " ").strip()
    match = re.search(r"\d[\d.,]*", cleaned)
    if not match:
        return None
    raw = match.group(0).rstrip(".,")
    if not raw:
        return None
    if "," in raw and "." in raw:
        raw = raw.replace(",", "")
    elif "," in raw and raw.count(",") == 1 and len(raw.split(",")[1]) == 2:
        # 单逗号且恰好两位小数视为逗号小数（德/法等欧洲站点）
        raw = raw.replace(",", ".")
    else:
        raw = raw.replace(",", "")
    try:
        value = Decimal(raw)
    except InvalidOperation:
        return None
    if not value.is_finite() or value < 0:
        return None
    return value


def _parse_rating(text: str) -> float | None:
    """从 '4.5 out of 5 stars' 等文本中提取 0~5 的评分。"""
    match = re.search(r"(\d+(?:\.\d+)?)", text)
    if not match:
        return None
    value = float(match.group(1))
    if not 0 <= value <= 5:
        return None
    return value


def _parse_count(text: str) -> int | None:
    """从评论数文本中提取整数；支持 '1,234' 与 '2.3K'/'1.2M' 后缀。"""
    match = re.search(r"(\d[\d,]*\.?\d*)\s*([kKmM]?)", text)
    if not match:
        return None
    raw, suffix = match.group(1), match.group(2).upper()
    try:
        value = Decimal(raw.replace(",", ""))
    except InvalidOperation:
        return None
    if suffix == "K":
        value *= 1000
    elif suffix == "M":
        value *= 1_000_000
    if not value.is_finite() or value < 0:
        return None
    return int(value)


def _parse_bsr(soup: BeautifulSoup) -> int | None:
    """从畅销排名区域文本中提取第一个 BSR 数值。"""
    node = soup.select_one(
        "#detailBullets_feature_div, #productDetails_detailBullets_sections1, #prodDetails"
    )
    if node is None:
        return None
    text = _clean_text(node)
    match = re.search(r"#\s*([\d,]+)\s+in\s+", text)
    if not match:
        return None
    try:
        return int(match.group(1).replace(",", ""))
    except ValueError:
        return None


def _first_text(card: Tag, selectors: tuple[str, ...]) -> str:
    """按选择器顺序返回首个非空文本。"""
    for selector in selectors:
        text = _clean_text(card.select_one(selector))
        if text:
            return text
    return ""


def _clean_brand(text: str) -> str:
    """清理品牌文本：去 'Brand:'/'品牌:' 前缀与 'Visit the X Store' 外壳。"""
    cleaned = text.strip()
    if not cleaned or cleaned.lower() in _BLOCKED_BRAND_TEXTS:
        return ""
    cleaned = re.sub(r"^(?:brand|品牌)\s*[:：]\s*", "", cleaned, flags=re.IGNORECASE)
    match = re.fullmatch(r"visit the (.+?) store", cleaned, flags=re.IGNORECASE)
    if match:
        return match.group(1).strip()
    return cleaned.strip()


def _parse_card_price(card: Tag) -> Decimal | None:
    """解析商品卡片价格：优先 offscreen 文本，否则拼接整数/小数节点。"""
    offscreen = card.select_one(".a-price .a-offscreen")
    if offscreen is not None:
        price = _parse_decimal_price(_clean_text(offscreen))
        if price is not None:
            return price
    whole_node = card.select_one(".a-price-whole")
    fraction_node = card.select_one(".a-price-fraction")
    whole = _clean_text(whole_node).rstrip(".,")
    fraction = _clean_text(fraction_node)
    if not whole:
        return None
    combined = f"{whole}.{fraction}" if fraction else whole
    return _parse_decimal_price(combined)


def _parse_card_currency(card: Tag, default: str) -> str:
    """识别搜索卡片币种：符号节点优先，其次 offscreen 价格文本。"""
    symbol = _clean_text(card.select_one(".a-price .a-price-symbol"))
    offscreen = _clean_text(card.select_one(".a-price .a-offscreen"))
    return _parse_currency(symbol, offscreen, default=default)


def _parse_search_card(
    card: Tag,
    *,
    domain: str,
    currency: str,
    fetched_at: datetime,
) -> AmazonProduct | None:
    """解析单个搜索结果卡片；缺少 ASIN 或标题时返回 None。"""
    asin = (card.get("data-asin") or "").strip()
    title = _first_text(card, _TITLE_SELECTORS)
    if not asin or not title:
        return None

    brand_text = _first_text(card, _BRAND_SELECTORS)
    brand = _clean_brand(brand_text)

    link = card.select_one(", ".join(_LINK_SELECTORS))
    raw_href = (link.get("href") or "").strip() if link is not None else ""
    if raw_href:
        url = urljoin(f"https://www.{domain}", raw_href)
    else:
        url = f"https://www.{domain}/dp/{asin}"

    image_node = card.select_one("img.s-image")
    image_url = ""
    if image_node is not None:
        candidate = (
            image_node.get("src") or image_node.get("data-src") or ""
        ).strip()
        image_url = "" if candidate.startswith("{") else candidate

    rating_text = _clean_text(card.select_one("span.a-icon-alt"))
    reviews_text = _clean_text(
        card.select_one('a[href*="#customerReviews"] span, span[aria-label*="ratings"]')
    )

    return AmazonProduct(
        asin=asin,
        title=title,
        price=_parse_card_price(card),
        currency=_parse_card_currency(card, default=currency),
        rating=_parse_rating(rating_text),
        review_count=_parse_count(reviews_text),
        brand=brand,
        url=url,
        image_url=image_url,
        source=DataSource.LIVE,
        fetched_at=fetched_at,
    )


def _parse_search_products(
    html: str,
    *,
    domain: str,
    currency: str,
    limit: int,
    fetched_at: datetime,
) -> list[AmazonProduct]:
    """解析搜索结果页，按 ASIN 去重并截断到 limit。"""
    soup = BeautifulSoup(html, "html.parser")
    cards: list[Tag] = []
    seen: set[int] = set()
    for selector in _CARD_SELECTORS:
        for card in soup.select(selector):
            if id(card) not in seen:
                seen.add(id(card))
                cards.append(card)

    products: list[AmazonProduct] = []
    seen_asins: set[str] = set()
    for card in cards:
        product = _parse_search_card(
            card, domain=domain, currency=currency, fetched_at=fetched_at
        )
        if product is None or product.asin in seen_asins:
            continue
        seen_asins.add(product.asin)
        products.append(product)
        if len(products) >= limit:
            break
    return products


class AmazonProductAdapter:
    """Amazon 商品适配器：实现 AmazonProductPort。"""

    def __init__(
        self,
        http: ComplianceHttpClient,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """初始化适配器。

        Args:
            http: 合规 HTTP 客户端（含限速、robots 与重试策略）。
            now: 获取时间的时钟函数，默认 UTC 当前时间（测试可注入）。
        """
        self._http = http
        self._now = now or _utc_now

    def search_products(
        self,
        keyword: str,
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        limit: int = DEFAULT_PRODUCT_COUNT,
    ) -> AmazonSearchResult:
        """按关键词搜索 Amazon 商品页并解析前 limit 个商品。

        Args:
            keyword: 搜索关键词（不能为空）。
            marketplace: 目标站点，默认 US。
            limit: 最多返回商品数，默认 10。

        Returns:
            搜索结果；抓取失败/被阻断/无数据时返回 fallback 空结构（Low）。

        Raises:
            ValueError: 关键词为空、limit 小于 1 或站点不支持。
        """
        keyword_clean = keyword.strip()
        if not keyword_clean:
            raise ValueError("搜索关键词不能为空")
        if limit < 1:
            raise ValueError("limit 必须大于 0")
        mp = _resolve_marketplace(marketplace)
        domain = MARKETPLACE_DOMAINS[mp]
        currency = MARKETPLACE_CURRENCIES[mp]
        source_name = f"Amazon 搜索结果页（{domain}）"
        url = f"https://www.{domain}/s?k={quote_plus(keyword_clean)}&ref=nb_sb_noss"

        try:
            html = self._http.fetch_text(url)
        except CrawlerError as exc:
            return self._fallback_search(
                keyword_clean,
                mp,
                source_name,
                f"{source_name} 获取失败：{exc}",
            )

        fetched_at = self._now()
        products = _parse_search_products(
            html,
            domain=domain,
            currency=currency,
            limit=limit,
            fetched_at=fetched_at,
        )
        if not products:
            return self._fallback_search(
                keyword_clean,
                mp,
                source_name,
                f"{source_name} 未解析到商品数据（页面结构可能变化或暂无结果）",
            )

        confidence = (
            Confidence.HIGH if len(products) >= min(5, limit) else Confidence.MEDIUM
        )
        return AmazonSearchResult(
            keyword=keyword_clean,
            marketplace=mp,
            products=tuple(products),
            source=DataSource.LIVE,
            source_name=source_name,
            fetched_at=fetched_at,
            confidence=confidence,
            available=True,
            message=f"仅基于 {source_name} 前 {len(products)} 个商品，可能不完整",
        )

    def fetch_product_detail(
        self,
        asin: str,
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
    ) -> AmazonProductDetail:
        """获取单个商品详情页并解析 Listing 质量与 BSR 输入字段。

        Args:
            asin: Amazon 商品 ASIN（不能为空）。
            marketplace: 目标站点，默认 US。

        Returns:
            商品详情；抓取失败/被阻断/无数据时返回保留 ASIN 的 fallback 空结构（Low）。

        Raises:
            ValueError: ASIN 为空或站点不支持。
        """
        asin_clean = asin.strip()
        if not asin_clean:
            raise ValueError("商品 ASIN 不能为空")
        mp = _resolve_marketplace(marketplace)
        domain = MARKETPLACE_DOMAINS[mp]
        currency = MARKETPLACE_CURRENCIES[mp]
        source_name = f"Amazon 商品详情页（{domain}）"
        url = f"https://www.{domain}/dp/{quote(asin_clean, safe='')}"

        try:
            html = self._http.fetch_text(url)
        except CrawlerError as exc:
            return self._fallback_detail(
                asin_clean,
                mp,
                source_name,
                f"{source_name} 获取失败：{exc}",
            )

        fetched_at = self._now()
        detail = _parse_detail(
            html,
            asin=asin_clean,
            marketplace=mp,
            currency=currency,
            source_name=source_name,
            fetched_at=fetched_at,
        )
        if detail is None:
            return self._fallback_detail(
                asin_clean,
                mp,
                source_name,
                f"{source_name} 未解析到商品详情（页面结构可能变化或暂无数据）",
            )
        return detail

    def _fallback_search(
        self,
        keyword: str,
        marketplace: Marketplace,
        source_name: str,
        message: str,
    ) -> AmazonSearchResult:
        """构造搜索结果兜底空结构（fallback + Low + 说明）。"""
        return AmazonSearchResult(
            keyword=keyword,
            marketplace=marketplace,
            products=(),
            source=DataSource.FALLBACK,
            source_name=source_name,
            fetched_at=self._now(),
            confidence=Confidence.LOW,
            available=False,
            message=message,
        )

    def _fallback_detail(
        self,
        asin: str,
        marketplace: Marketplace,
        source_name: str,
        message: str,
    ) -> AmazonProductDetail:
        """构造商品详情兜底空结构（保留 ASIN，fallback + Low + 说明）。"""
        return AmazonProductDetail(
            asin=asin,
            marketplace=marketplace,
            title="",
            brand="",
            price=None,
            currency=MARKETPLACE_CURRENCIES[marketplace],
            rating=None,
            review_count=None,
            bullet_count=0,
            image_count=0,
            has_video=False,
            has_a_plus=False,
            bsr=None,
            source=DataSource.FALLBACK,
            source_name=source_name,
            fetched_at=self._now(),
            confidence=Confidence.LOW,
            available=False,
            message=message,
        )


def _parse_brand_detail(node: Tag | None) -> str:
    """解析详情页品牌文本（Visit the X Store / Brand: X）。"""
    text = _clean_text(node)
    if not text:
        return ""
    visit = re.search(r"visit the (.+?) store", text, flags=re.IGNORECASE)
    if visit:
        return visit.group(1).strip()
    brand = re.search(r"(?:brand|品牌)\s*[:：]\s*(.+)", text, flags=re.IGNORECASE)
    if brand:
        return brand.group(1).strip()
    return text


def _parse_detail_currency(
    soup: BeautifulSoup,
    price_node: Tag | None,
    default: str,
) -> str:
    """识别详情页价格区币种；无法识别时回退站点默认货币。

    Args:
        soup: 详情页 BeautifulSoup 文档。
        price_node: 已选定的价格节点（可能为 None）。
        default: 站点默认货币代码。

    Returns:
        ISO 4217 币种代码字符串；裸 "$" 或未知符号时返回 default。
    """
    candidates: list[str] = []
    if price_node is not None:
        # 价格节点位于 .a-price 内时，优先读取同组符号节点
        price_group = price_node.find_parent(class_="a-price")
        scope = price_group if price_group is not None else price_node
        symbol = scope.select_one(".a-price-symbol")
        if symbol is not None:
            candidates.append(_clean_text(symbol))
        candidates.append(_clean_text(price_node))
    # 核心价格区域内的币种符号与 offscreen 价格文本
    for selector in _DETAIL_PRICE_REGION_SELECTORS:
        region = soup.select_one(selector)
        if region is None:
            continue
        symbol = region.select_one(".a-price .a-price-symbol")
        if symbol is not None:
            candidates.append(_clean_text(symbol))
        offscreen = region.select_one(".a-price .a-offscreen")
        if offscreen is not None:
            candidates.append(_clean_text(offscreen))
    return _parse_currency(*candidates, default=default)


def _parse_detail(
    html: str,
    *,
    asin: str,
    marketplace: Marketplace,
    currency: str,
    source_name: str,
    fetched_at: datetime,
) -> AmazonProductDetail | None:
    """解析商品详情页；所有关键字段均缺失时返回 None。"""
    soup = BeautifulSoup(html, "html.parser")
    title = _clean_text(soup.select_one("#productTitle"))
    brand = _parse_brand_detail(soup.select_one("#bylineInfo"))

    price_node = (
        soup.select_one("#corePrice_feature_div .a-offscreen")
        or soup.select_one("#corePriceDisplay_desktop_feature_div .a-offscreen")
        or soup.select_one("#priceblock_ourprice")
        or soup.select_one(".a-price .a-offscreen")
    )
    price = _parse_decimal_price(_clean_text(price_node)) if price_node is not None else None
    resolved_currency = _parse_detail_currency(soup, price_node, default=currency)

    rating_text = ""
    popover = soup.select_one("#acrPopover")
    if popover is not None:
        rating_text = str(popover.get("title") or "").strip()
    if not rating_text:
        alt = soup.select_one("#averageCustomerReviews span.a-icon-alt")
        rating_text = _clean_text(alt)
    rating = _parse_rating(rating_text)

    review_node = soup.select_one("#acrCustomerReviewText")
    review_count = _parse_count(_clean_text(review_node)) if review_node is not None else None

    bullet_nodes = [
        li for li in soup.select("#feature-bullets li") if _clean_text(li)
    ]
    bullet_count = len(bullet_nodes)
    image_count = len(soup.select("#altImages img"))
    has_video = (
        soup.select_one("#main-video-container, .videoBlockIngress, [data-video-url]")
        is not None
    )
    has_a_plus = (
        soup.select_one("#aplus, #aplus_feature_div, .aplus-v2") is not None
    )
    bsr = _parse_bsr(soup)

    has_any_data = (
        bool(title)
        or bool(brand)
        or price is not None
        or rating is not None
        or review_count is not None
        or bullet_count > 0
        or image_count > 0
        or bsr is not None
    )
    if not has_any_data:
        return None

    return AmazonProductDetail(
        asin=asin,
        marketplace=marketplace,
        title=title,
        brand=brand,
        price=price,
        currency=resolved_currency,
        rating=rating,
        review_count=review_count,
        bullet_count=bullet_count,
        image_count=image_count,
        has_video=has_video,
        has_a_plus=has_a_plus,
        bsr=bsr,
        source=DataSource.LIVE,
        source_name=source_name,
        fetched_at=fetched_at,
        confidence=Confidence.HIGH,
        available=True,
        message="",
    )
