"""Amazon 商品评论适配器（基于合规 HTTP 客户端解析公开评论页 HTML）。

遵守 robots.txt 与低频随机延迟；抓取失败、被阻断或页面无法解析时返回空评论结构：
source=fallback、confidence=Low、available=False，并带用户可读说明，不绕过反爬。
情感分数、称赞点、抱怨点与改进建议由应用层依据确定性词典规则计算。
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import quote, urlencode

from bs4 import BeautifulSoup, Tag

from contexts.product_research.domain.models import (
    DEFAULT_MARKETPLACE,
    DEFAULT_REVIEW_COUNT,
    Confidence,
    DataSource,
    Marketplace,
    ReviewFetchResult,
    ReviewItem,
)
from contexts.product_research.infrastructure.amazon_adapter import MARKETPLACE_DOMAINS
from contexts.product_research.infrastructure.compliance_http import (
    ComplianceHttpClient,
    CrawlerError,
)
from contexts.product_research.infrastructure.supplier_renderer import (
    SupplierPageRenderer,
    SupplierRenderError,
)

# 评论卡片等待选择器（无头渲染路径使用）
_REVIEW_WAIT_SELECTOR = (
    '[data-hook="review"], li[id^="customer_review-"], '
    'article[data-testid="arp-review"]'
)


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
    """提取节点纯文本并合并空白；节点为空返回空字符串。"""
    if node is None:
        return ""
    return " ".join(node.get_text(" ", strip=True).split())


def _parse_star_rating(text: str) -> int | None:
    """从「4.0 out of 5 stars」文本解析 1-5 的整数星评；无法解析返回 None。"""
    match = re.search(r"(\d+(?:\.\d+)?)\s*out\s+of\s+5", text or "", flags=re.IGNORECASE)
    if match is None:
        return None
    value = Decimal(match.group(1)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    rating = int(value)
    if rating < 1 or rating > 5:
        return None
    return rating


def _extract_review_title(card: Tag) -> str:
    """提取评论标题文本；真实页面标题锚点内可能混有评分图标文本，需跳过。"""
    title_node = card.select_one('[data-hook="review-title"]')
    if title_node is None:
        return ""
    candidates: list[str] = []
    for span in title_node.select("span"):
        classes = span.get("class") or []
        if "a-icon-alt" in classes:
            continue
        text = _clean_text(span)
        if text:
            candidates.append(text)
    if candidates:
        return candidates[-1]
    return _clean_text(title_node)


def _clean_review_id(card: Tag, asin: str, index: int) -> str:
    """提取评论 ID（去掉 customer_review- 前缀）；缺失时用 ASIN-序号兜底。"""
    review_id = (card.get("id") or "").strip()
    if not review_id:
        article = card.select_one('article[data-testid="arp-review"]')
        if article is not None:
            review_id = (article.get("id") or "").strip()
    if review_id.startswith("customer_review-"):
        review_id = review_id[len("customer_review-") :]
    return review_id or f"{asin}-{index}"


def _parse_legacy_review_card(card: Tag, asin: str, index: int) -> ReviewItem | None:
    """解析旧版评论卡片（data-hook="review"）；缺少评分或内容返回 None。"""
    rating = _parse_star_rating(
        _clean_text(
            card.select_one('[data-hook="review-star-rating"] .a-icon-alt')
            or card.select_one('[data-hook="review-star-rating"]')
            or card.select_one("i.review-rating span")
        )
    )
    if rating is None:
        return None
    title = _extract_review_title(card)
    body = _clean_text(
        card.select_one('[data-hook="review-body"] span')
        or card.select_one('[data-hook="review-body"]')
    )
    if not title and not body:
        return None
    return ReviewItem(
        review_id=_clean_review_id(card, asin, index),
        asin=asin,
        rating=rating,
        title=title,
        body=body,
        reviewed_at=_clean_text(card.select_one('[data-hook="review-date"]')),
    )


def _parse_arp_review_card(card: Tag, asin: str, index: int) -> ReviewItem | None:
    """解析新版评论卡片（li customer_review + article.arp-review）；无效返回 None。"""
    stars = card.select_one(
        '.arp-stars [role="img"][aria-label], '
        '[data-testid="arp-review-stars"] [aria-label]'
    )
    star_text = (
        str(stars.get("aria-label") or "")
        if stars is not None
        else _clean_text(card.select_one('[data-testid="arp-review-stars"]'))
    )
    rating = _parse_star_rating(star_text)
    if rating is None:
        return None
    title = _clean_text(
        card.select_one(".arp-review-title-content")
        or card.select_one('[data-testid="arp-review-title"]')
    )
    body = _clean_text(
        card.select_one(".arp-review-body")
        or card.select_one('[data-testid="arp-review-body"]')
    )
    if not title and not body:
        return None
    return ReviewItem(
        review_id=_clean_review_id(card, asin, index),
        asin=asin,
        rating=rating,
        title=title,
        body=body,
        reviewed_at=_clean_text(
            card.select_one(".arp-review-date")
            or card.select_one('[data-testid="arp-review-date"]')
        ),
    )


def _parse_reviews(html: str, asin: str) -> list[ReviewItem]:
    """解析单个 ASIN 评论页 HTML 中的评论卡片（兼容旧版与新版 arp-review 布局）。"""
    soup = BeautifulSoup(html, "html.parser")
    legacy_cards = soup.select('[data-hook="review"]')
    if legacy_cards:
        cards, parser = legacy_cards, _parse_legacy_review_card
    else:
        new_cards = soup.select('li[id^="customer_review-"]') or soup.select(
            'article[data-testid="arp-review"]'
        )
        cards, parser = new_cards, _parse_arp_review_card
    reviews: list[ReviewItem] = []
    for index, card in enumerate(cards, start=1):
        item = parser(card, asin, index)
        if item is not None:
            reviews.append(item)
    return reviews


def _review_url(asin: str, marketplace: Marketplace) -> str:
    """构造 Amazon 公开评论页 URL。"""
    domain = MARKETPLACE_DOMAINS[marketplace]
    query = urlencode(
        {
            "ie": "UTF8",
            "reviewerType": "all_reviews",
            "sortBy": "recent",
            "pageNumber": "1",
        }
    )
    return f"https://www.{domain}/product-reviews/{quote(asin, safe='')}?{query}"


class AmazonReviewAdapter:
    """Amazon 商品评论适配器：结构上满足 ReviewPort。"""

    def __init__(
        self,
        http: ComplianceHttpClient,
        *,
        now: Callable[[], datetime] | None = None,
        renderer: SupplierPageRenderer | None = None,
    ) -> None:
        """初始化评论适配器。

        Args:
            http: 合规 HTTP 客户端（负责 robots、延迟、重试与阻断判定）。
            now: 获取时间的时钟函数，默认 UTC 当前时间。
            renderer: 可选的页面渲染器；提供时评论页改走无头浏览器渲染，不再发 HTTP 请求。
        """
        self._http = http
        self._now = now or _utc_now
        self._renderer = renderer

    def fetch_reviews(
        self,
        asins: Sequence[str],
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        limit: int = DEFAULT_REVIEW_COUNT,
    ) -> ReviewFetchResult:
        """按 ASIN 顺序抓取并解析公开评论页，最多返回 limit 条评论。

        Args:
            asins: Amazon 商品 ASIN 列表。
            marketplace: 目标站点，默认 US。
            limit: 最大评论数，默认 20。

        Returns:
            ReviewFetchResult；无可用评论时返回 fallback 空结构 + Low + 说明。

        Raises:
            ValueError: ASIN 列表为空、站点或数量非法。
        """
        if isinstance(asins, str):
            raw_asins: Sequence[object] = [asins]
        else:
            raw_asins = asins
        normalized: list[str] = []
        seen_asins: set[str] = set()
        for raw in raw_asins:
            cleaned = str(raw).strip()
            if not cleaned:
                continue
            key = cleaned.casefold()
            if key in seen_asins:
                continue
            seen_asins.add(key)
            normalized.append(cleaned)
        if not normalized:
            raise ValueError("ASIN 列表不能为空")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("limit 必须大于 0")
        mp = _resolve_marketplace(marketplace)
        source_name = f"Amazon 商品评论页（{MARKETPLACE_DOMAINS[mp]}）"

        reviews: list[ReviewItem] = []
        seen_reviews: set[tuple[str, str]] = set()
        failed_asins: list[str] = []
        for asin in normalized:
            if len(reviews) >= limit:
                break
            url = _review_url(asin, mp)
            if self._renderer is not None:
                # 配置了渲染器（Amazon 登录 Cookie）：单次无头渲染，失败不回退 HTTP
                try:
                    html = self._renderer.render(
                        url, wait_selector=_REVIEW_WAIT_SELECTOR
                    )
                except SupplierRenderError as exc:
                    failed_asins.append(f"{asin}（{exc}）")
                    continue
            else:
                try:
                    html = self._http.fetch_text(url)
                except CrawlerError as exc:
                    failed_asins.append(f"{asin}（{exc}）")
                    continue
            for review in _parse_reviews(html, asin):
                if len(reviews) >= limit:
                    break
                key = (review.asin, review.review_id)
                if key in seen_reviews:
                    continue
                seen_reviews.add(key)
                reviews.append(review)

        if not reviews:
            if failed_asins:
                message = f"{source_name} 获取失败：{'; '.join(failed_asins)}"
            else:
                message = (
                    f"{source_name} 未解析到评论数据"
                    "（页面结构可能变化或暂无评论）"
                )
            return ReviewFetchResult(
                asins=tuple(normalized),
                marketplace=mp,
                limit=limit,
                reviews=(),
                source=DataSource.FALLBACK,
                source_name=source_name,
                fetched_at=self._now(),
                confidence=Confidence.LOW,
                available=False,
                message=message,
            )

        if failed_asins:
            confidence = (
                Confidence.HIGH if len(reviews) >= 5 else Confidence.LOW
            )
            message = (
                f"仅基于 {source_name} 抓取 {len(reviews)} 条评论；"
                f"部分 ASIN 获取失败：{'; '.join(failed_asins)}"
            )
        else:
            confidence = (
                Confidence.HIGH if len(reviews) >= 5 else Confidence.MEDIUM
            )
            message = f"仅基于 {source_name} 抓取并分析 {len(reviews)} 条评论"
        return ReviewFetchResult(
            asins=tuple(normalized),
            marketplace=mp,
            limit=limit,
            reviews=tuple(reviews),
            source=DataSource.LIVE,
            source_name=source_name,
            fetched_at=self._now(),
            confidence=confidence,
            available=True,
            message=message,
        )
