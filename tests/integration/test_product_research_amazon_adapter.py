"""阶段 2：Amazon 商品适配器离线测试（httpx.MockTransport，不触网、不读 .env）。"""

from __future__ import annotations

import random
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest

from contexts.product_research.domain.models import Confidence, DataSource, Marketplace
from contexts.product_research.infrastructure.amazon_adapter import AmazonProductAdapter
from contexts.product_research.infrastructure.compliance_http import (
    ROBOTS_AGENT_TOKEN,
    ComplianceHttpClient,
    CrawlerPolicy,
)

NOW = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)
DEFAULT_ROBOTS = "User-agent: *\nAllow: /\n"
POLICY = CrawlerPolicy(
    timeout_seconds=5.0,
    max_retries=2,
    min_delay_seconds=1.0,
    max_delay_seconds=2.0,
)


def _card(
    asin: str = "B000TEST01",
    title: str = "Acme Wireless Mouse",
    brand: str = "Acme",
    price_offscreen: str | None = "$29.99",
    price_symbol: str = "$",
    price_whole: str = "29",
    price_fraction: str = "99",
    rating: str = "4.5 out of 5 stars",
    reviews: str = "1,234",
    href: str | None = None,
    image: str = "https://img.example/mouse.jpg",
) -> str:
    """构造 Amazon 搜索结果商品卡片 HTML。"""
    href = href if href is not None else f"/dp/{asin}"
    offscreen_html = (
        f'<span class="a-offscreen">{price_offscreen}</span>' if price_offscreen is not None else ""
    )
    price_html = ""
    if offscreen_html or price_symbol or price_whole or price_fraction:
        price_html = (
            '<span class="a-price">'
            f"{offscreen_html}"
            f'<span class="a-price-symbol">{price_symbol}</span>'
            f'<span class="a-price-whole">{price_whole}</span>'
            f'<span class="a-price-fraction">{price_fraction}</span>'
            "</span>"
        )
    return f"""
    <div data-component-type="s-search-result" data-asin="{asin}">
      <div data-cy="title-recipe">
        <h2><a href="{href}"><span>{title}</span></a></h2>
        <div class="a-row a-size-base a-color-secondary">
          <span class="a-color-base">{brand}</span>
        </div>
      </div>
      {price_html}
      <span class="a-icon-alt">{rating}</span>
      <a href="#customerReviews"><span>{reviews}</span></a>
      <img class="s-image" src="{image}">
    </div>
    """


def _search_html(*cards: str) -> str:
    """拼接搜索结果页 HTML。"""
    return f"<html><body>{''.join(cards)}</body></html>"


def _detail_html(
    *,
    title: str = "Acme Wireless Mouse",
    byline: str = "Visit the Acme Store",
    price: str = "$29.99",
    price_symbol: str | None = None,
    rating: str = "4.5 out of 5 stars",
    reviews: str = "1,234 ratings",
    bullets: int = 5,
    images: int = 6,
    video: bool = True,
    aplus: bool = True,
    bsr_text: str = "Best Sellers Rank: #1,234 in Home & Kitchen (See Top 100 in Home & Kitchen)",
) -> str:
    """构造 Amazon 商品详情页 HTML。"""
    bullet_items = "".join(
        f'<li><span class="a-list-item">Feature {i}</span></li>' for i in range(bullets)
    )
    image_items = "".join(f'<img src="https://img.example/{i}.jpg">' for i in range(images))
    video_html = '<div id="main-video-container"></div>' if video else ""
    aplus_html = '<div id="aplus"></div>' if aplus else ""
    if price_symbol is None:
        price_html = (
            f'<div id="corePrice_feature_div"><span class="a-offscreen">{price}</span></div>'
        )
    else:
        price_html = (
            '<div id="corePrice_feature_div"><span class="a-price">'
            f'<span class="a-offscreen">{price}</span>'
            f'<span class="a-price-symbol">{price_symbol}</span>'
            "</span></div>"
        )
    return f"""
    <html><body>
      {video_html}
      {aplus_html}
      <span id="productTitle">{title}</span>
      <a id="bylineInfo">{byline}</a>
      {price_html}
      <span id="acrPopover" title="{rating}"></span>
      <span id="acrCustomerReviewText">{reviews}</span>
      <ul id="feature-bullets">{bullet_items}</ul>
      <div id="altImages">{image_items}</div>
      <div id="detailBullets_feature_div">{bsr_text}</div>
    </body></html>
    """


class _Recorder:
    """记录离线请求与睡眠延迟。"""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.sleeps: list[float] = []


def _transport(recorder: _Recorder, handler):
    """包装请求处理器：记录请求后交给业务处理器。"""

    def wrapped(request: httpx.Request) -> httpx.Response:
        recorder.requests.append(request)
        return handler(request)

    return httpx.MockTransport(wrapped)


def _adapter(
    handler,
    *,
    policy: CrawlerPolicy = POLICY,
    recorder: _Recorder | None = None,
) -> tuple[AmazonProductAdapter, _Recorder]:
    """构造注入假睡眠与预设随机源的 Amazon 适配器。"""
    recorder = recorder or _Recorder()
    http = ComplianceHttpClient(
        policy,
        transport=_transport(recorder, handler),
        sleep=recorder.sleeps.append,
        rng=random.Random(7),
    )
    return AmazonProductAdapter(http, now=lambda: NOW), recorder


def _robots_handler(html_handler, *, robots_status: int = 200, robots_text: str = DEFAULT_ROBOTS):
    """返回先响应 robots.txt、其余交给 html_handler 的处理器。"""
    robots = httpx.Response(robots_status, text=robots_text)
    return lambda request: robots if request.url.path == "/robots.txt" else html_handler(request)


def _search_urls(recorder: _Recorder) -> list[str]:
    """仅返回搜索/详情页请求 URL（排除 robots.txt）。"""
    return [str(r.url) for r in recorder.requests if r.url.path != "/robots.txt"]


def test_search_parses_products_and_marks_live_source():
    """搜索页解析商品字段并返回 LIVE、来源、获取时间与置信度。"""
    html = _search_html(_card(), _card(asin="B000TEST02", title="Beta Mouse", brand="Beta"))

    adapter, recorder = _adapter(_robots_handler(lambda request: httpx.Response(200, text=html)))
    result = adapter.search_products("wireless mouse", Marketplace.US, limit=10)

    assert result.available is True
    assert result.source is DataSource.LIVE
    assert result.confidence is Confidence.MEDIUM
    assert result.keyword == "wireless mouse"
    assert result.marketplace is Marketplace.US
    assert result.source_name == "Amazon 搜索结果页（amazon.com）"
    assert result.fetched_at == NOW
    assert result.message and "可能不完整" in result.message
    assert len(result.products) == 2

    product = result.products[0]
    assert product.asin == "B000TEST01"
    assert product.title == "Acme Wireless Mouse"
    assert product.price == Decimal("29.99")
    assert product.currency == "USD"
    assert product.rating == 4.5
    assert product.review_count == 1234
    assert product.brand == "Acme"
    assert product.url == "https://www.amazon.com/dp/B000TEST01"
    assert product.image_url == "https://img.example/mouse.jpg"
    assert product.source is DataSource.LIVE
    assert product.fetched_at == NOW
    assert result.products[1].asin == "B000TEST02"
    assert result.products[1].brand == "Beta"

    urls = _search_urls(recorder)
    assert urls == ["https://www.amazon.com/s?k=wireless+mouse&ref=nb_sb_noss"]
    robots_requests = [r for r in recorder.requests if r.url.path == "/robots.txt"]
    assert len(robots_requests) == 1
    assert str(robots_requests[0].url) == "https://www.amazon.com/robots.txt"
    assert ROBOTS_AGENT_TOKEN in robots_requests[0].headers["user-agent"]
    assert all(1.0 <= delay <= 2.0 for delay in recorder.sleeps)
    assert len(recorder.sleeps) == 2


def test_search_with_five_products_is_high_confidence_and_respects_limit():
    """解析到至少 5 个商品时置信度为 High，并按 limit 截断。"""
    cards = [_card(asin=f"B000TEST0{i}", title=f"Mouse {i}") for i in range(6)]
    html = _search_html(*cards)

    adapter, _ = _adapter(_robots_handler(lambda request: httpx.Response(200, text=html)))
    result = adapter.search_products("mouse", Marketplace.US, limit=5)

    assert len(result.products) == 5
    assert result.confidence is Confidence.HIGH
    assert [p.asin for p in result.products] == [f"B000TEST0{i}" for i in range(5)]


@pytest.mark.parametrize(
    ("marketplace", "domain", "currency"),
    [
        (Marketplace.US, "amazon.com", "USD"),
        (Marketplace.UK, "amazon.co.uk", "GBP"),
        (Marketplace.DE, "amazon.de", "EUR"),
        (Marketplace.JP, "amazon.co.jp", "JPY"),
        (Marketplace.CA, "amazon.ca", "CAD"),
    ],
)
def test_search_uses_marketplace_domain_and_currency(marketplace, domain, currency):
    """不同站点使用对应域名、币种与来源名称。"""
    html = _search_html(_card(price_offscreen="19.99"))
    adapter, recorder = _adapter(_robots_handler(lambda request: httpx.Response(200, text=html)))

    result = adapter.search_products("mouse", marketplace, limit=10)

    assert result.source is DataSource.LIVE
    assert result.source_name == f"Amazon 搜索结果页（{domain}）"
    assert result.products[0].currency == currency
    assert result.products[0].url == f"https://www.{domain}/dp/B000TEST01"
    assert _search_urls(recorder) == [f"https://www.{domain}/s?k=mouse&ref=nb_sb_noss"]


def test_search_deduplicates_asin_skips_empty_title_and_tolerates_missing_fields():
    """同 ASIN 去重、标题为空跳过；字段缺失时保留商品并用空值表示。"""
    cards = [
        _card(asin="B000TEST01", title="Mouse One"),
        _card(asin="B000TEST01", title="Mouse One Duplicate"),
        _card(asin="B000TEST02", title="   "),
        (
            '<div data-component-type="s-search-result" data-asin="B000TEST03">'
            '<h2><a href="/dp/B000TEST03"><span>No Price Mouse</span></a></h2>'
            "</div>"
        ),
    ]
    html = _search_html(*cards)
    adapter, _ = _adapter(_robots_handler(lambda request: httpx.Response(200, text=html)))

    result = adapter.search_products("mouse", Marketplace.US, limit=10)

    assert [p.asin for p in result.products] == ["B000TEST01", "B000TEST03"]
    incomplete = result.products[1]
    assert incomplete.price is None
    assert incomplete.rating is None
    assert incomplete.review_count is None
    assert incomplete.brand == ""
    assert incomplete.image_url == ""
    assert incomplete.url == "https://www.amazon.com/dp/B000TEST03"
    assert incomplete.source is DataSource.LIVE


def test_search_handles_split_price_and_suffix_counts():
    """缺少 offscreen 价格时用拆分价格节点；评论数支持 K/M 后缀与逗号。"""
    card = (
        '<div data-component-type="s-search-result" data-asin="B000TEST09">'
        '<h2><a href="/dp/B000TEST09"><span>Split Price Mouse</span></a></h2>'
        '<span class="a-price">'
        '<span class="a-price-symbol">$</span>'
        '<span class="a-price-whole">1,299</span>'
        '<span class="a-price-fraction">50</span>'
        "</span>"
        '<span class="a-icon-alt">4.2 out of 5 stars</span>'
        '<span aria-label="2.3K ratings">2.3K</span>'
        "</div>"
    )
    adapter, _ = _adapter(
        _robots_handler(lambda request: httpx.Response(200, text=_search_html(card)))
    )

    result = adapter.search_products("mouse", Marketplace.US, limit=10)

    product = result.products[0]
    assert product.price == Decimal("1299.50")
    assert product.rating == 4.2
    assert result.products[0].review_count == 2300


def test_search_follows_robots_disallow_without_fetching_search_page():
    """robots.txt 禁止路径时不请求搜索页，返回空结构 + Low + 说明。"""
    robots_text = f"User-agent: {ROBOTS_AGENT_TOKEN}\nDisallow: /s\n"
    handler = _robots_handler(
        lambda request: pytest.fail("robots 禁止后不应请求搜索页"),
        robots_text=robots_text,
    )
    adapter, recorder = _adapter(handler)

    result = adapter.search_products("mouse", Marketplace.US, limit=10)

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.products == ()
    assert result.fetched_at == NOW
    assert "robots.txt" in result.message
    assert _search_urls(recorder) == []
    assert len(recorder.requests) == 1


def test_robots_txt_is_cached_and_path_rules_are_respected():
    """robots.txt 按站点缓存；仅禁止 /dp/ 时搜索结果仍可抓取。"""
    robots_text = f"User-agent: {ROBOTS_AGENT_TOKEN}\nDisallow: /dp/\n"
    html = _search_html(_card())
    handler = _robots_handler(
        lambda request: httpx.Response(200, text=html), robots_text=robots_text
    )
    adapter, recorder = _adapter(handler)

    first = adapter.search_products("mouse", Marketplace.US, limit=10)
    second = adapter.search_products("mouse", Marketplace.US, limit=10)

    assert first.available is True and second.available is True
    robots_requests = [r for r in recorder.requests if r.url.path == "/robots.txt"]
    assert len(robots_requests) == 1
    assert len(_search_urls(recorder)) == 2


@pytest.mark.parametrize("status", [403, 429, 503])
def test_search_does_not_retry_or_bypass_blocked_status(status: int):
    """403/429/503 立即停止，不重试、不绕过，返回 fallback 空结构。"""
    search_calls: list[int] = []

    def html_handler(request: httpx.Request) -> httpx.Response:
        search_calls.append(1)
        return httpx.Response(status, text="blocked")

    adapter, recorder = _adapter(_robots_handler(html_handler))
    result = adapter.search_products("mouse", Marketplace.US, limit=10)

    assert len(search_calls) == 1
    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.products == ()
    assert f"HTTP {status}" in result.message
    assert "未尝试绕过" in result.message
    assert result.fetched_at == NOW
    assert len(_search_urls(recorder)) == 1


def test_search_detects_captcha_page_without_retry_or_bypass():
    """疑似验证码/Robot Check 页面立即停止，不重试、不绕过。"""
    search_calls: list[int] = []

    def html_handler(request: httpx.Request) -> httpx.Response:
        search_calls.append(1)
        return httpx.Response(200, text="<html><body>Enter the characters you see below (CAPTCHA)"
                                         "</body></html>")

    adapter, _ = _adapter(_robots_handler(html_handler))
    result = adapter.search_products("mouse", Marketplace.US, limit=10)

    assert len(search_calls) == 1
    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.products == ()
    assert "验证码" in result.message
    assert "未尝试绕过" in result.message


def test_robots_404_allows_fetch_and_robots_5xx_blocks_conservatively():
    """robots.txt 404 视为允许；robots.txt 5xx 按合规优先保守拒绝。"""
    html = _search_html(_card())

    allow_calls: list[int] = []

    def allow_html(request: httpx.Request) -> httpx.Response:
        allow_calls.append(1)
        return httpx.Response(200, text=html)

    allow_adapter, _ = _adapter(_robots_handler(allow_html, robots_status=404))
    allowed = allow_adapter.search_products("mouse", Marketplace.US, limit=10)
    assert allowed.available is True
    assert len(allow_calls) == 1

    block_adapter, block_recorder = _adapter(
        _robots_handler(allow_html, robots_status=503)
    )
    blocked = block_adapter.search_products("mouse", Marketplace.US, limit=10)
    assert blocked.available is False
    assert blocked.source is DataSource.FALLBACK
    assert blocked.confidence is Confidence.LOW
    assert "robots.txt" in blocked.message
    assert _search_urls(block_recorder) == []


def test_search_retries_transient_500_and_succeeds_within_max_retries():
    """500 等瞬态错误按 max_retries 重试，成功后正常返回；每次请求前有随机延迟。"""
    html = _search_html(_card())
    search_calls: list[int] = []

    def html_handler(request: httpx.Request) -> httpx.Response:
        search_calls.append(1)
        if len(search_calls) < 3:
            return httpx.Response(500, text="server error")
        return httpx.Response(200, text=html)

    adapter, recorder = _adapter(_robots_handler(html_handler), policy=POLICY)
    result = adapter.search_products("mouse", Marketplace.US, limit=10)

    assert result.available is True
    assert result.source is DataSource.LIVE
    assert len(search_calls) == 3
    # robots 1 次 + 搜索 3 次，每次请求前延迟
    assert len(recorder.sleeps) == 4
    assert all(1.0 <= delay <= 2.0 for delay in recorder.sleeps)


def test_search_gives_up_after_max_retries_on_persistent_500():
    """持续 500 重试到达 max_retries 后停止，返回 fallback 空结构与说明。"""
    search_calls: list[int] = []

    def html_handler(request: httpx.Request) -> httpx.Response:
        search_calls.append(1)
        return httpx.Response(500, text="server error")

    policy = CrawlerPolicy(
        timeout_seconds=5.0,
        max_retries=1,
        min_delay_seconds=0.0,
        max_delay_seconds=0.0,
    )
    adapter, recorder = _adapter(_robots_handler(html_handler), policy=policy)
    result = adapter.search_products("mouse", Marketplace.US, limit=10)

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.products == ()
    assert "HTTP 500" in result.message
    assert "重试 1 次" in result.message
    assert len(search_calls) == 2
    assert recorder.sleeps == []


def test_search_retries_timeout_and_handles_persistent_network_error():
    """超时可重试恢复；持续网络异常在重试上限后返回 fallback 空结构。"""
    html = _search_html(_card())
    calls: list[int] = []

    def flaky(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("timed out", request=request)
        return httpx.Response(200, text=html)

    adapter, _ = _adapter(_robots_handler(flaky))
    recovered = adapter.search_products("mouse", Marketplace.US, limit=10)
    assert recovered.available is True
    assert len(calls) == 2

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("network down", request=request)

    policy = CrawlerPolicy(
        timeout_seconds=5.0,
        max_retries=1,
        min_delay_seconds=0.0,
        max_delay_seconds=0.0,
    )
    down_adapter, _ = _adapter(_robots_handler(down), policy=policy)
    fallback = down_adapter.search_products("mouse", Marketplace.US, limit=10)
    assert fallback.available is False
    assert fallback.source is DataSource.FALLBACK
    assert fallback.confidence is Confidence.LOW
    assert fallback.products == ()
    assert "网络" in fallback.message or "超时" in fallback.message


def test_search_returns_fallback_when_page_has_no_products():
    """页面可访问但未解析到商品卡片时，返回 fallback 空结构 + Low + 说明。"""
    adapter, _ = _adapter(
        _robots_handler(
            lambda request: httpx.Response(200, text="<html><body>no results</body></html>")
        )
    )

    result = adapter.search_products("mouse", Marketplace.US, limit=10)

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.products == ()
    assert "未解析到" in result.message


def test_search_validates_keyword_and_limit():
    """空关键词与非法 limit 抛出 ValueError，不发请求。"""
    recorder = _Recorder()
    adapter = AmazonProductAdapter(
        ComplianceHttpClient(
            POLICY,
            transport=_transport(recorder, lambda request: httpx.Response(200, text="")),
            sleep=recorder.sleeps.append,
            rng=random.Random(7),
        ),
        now=lambda: NOW,
    )

    with pytest.raises(ValueError):
        adapter.search_products("   ", Marketplace.US, limit=10)
    with pytest.raises(ValueError):
        adapter.search_products("mouse", Marketplace.US, limit=0)
    assert recorder.requests == []


def test_fetch_product_detail_parses_listing_quality_inputs():
    """详情页解析标题、品牌、五点描述数、图片数、视频、A+、BSR 等字段。"""
    html = _detail_html()
    adapter, _ = _adapter(_robots_handler(lambda request: httpx.Response(200, text=html)))

    detail = adapter.fetch_product_detail("B000TEST01", Marketplace.US)

    assert detail.available is True
    assert detail.source is DataSource.LIVE
    assert detail.confidence is Confidence.HIGH
    assert detail.asin == "B000TEST01"
    assert detail.marketplace is Marketplace.US
    assert detail.title == "Acme Wireless Mouse"
    assert detail.brand == "Acme"
    assert detail.price == Decimal("29.99")
    assert detail.currency == "USD"
    assert detail.rating == 4.5
    assert detail.review_count == 1234
    assert detail.bullet_count == 5
    assert detail.image_count == 6
    assert detail.has_video is True
    assert detail.has_a_plus is True
    assert detail.bsr == 1234
    assert detail.source_name == "Amazon 商品详情页（amazon.com）"
    assert detail.fetched_at == NOW


def test_fetch_product_detail_handles_brand_variants_and_missing_optional_sections():
    """品牌解析兼容 Brand: 前缀与无 Store 格式；缺失五点/视频/A+/BSR 时优雅降级。"""
    html = _detail_html(
        byline="Brand: Beta Goods",
        bullets=0,
        images=0,
        video=False,
        aplus=False,
        bsr_text="",
    )
    adapter, _ = _adapter(_robots_handler(lambda request: httpx.Response(200, text=html)))

    detail = adapter.fetch_product_detail("B000TEST02", Marketplace.US)

    assert detail.available is True
    assert detail.source is DataSource.LIVE
    assert detail.brand == "Beta Goods"
    assert detail.bullet_count == 0
    assert detail.image_count == 0
    assert detail.has_video is False
    assert detail.has_a_plus is False
    assert detail.bsr is None


@pytest.mark.parametrize(
    ("response", "expected_text"),
    [
        (httpx.Response(403, text="forbidden"), "HTTP 403"),
        (httpx.Response(503, text="unavailable"), "HTTP 503"),
        (httpx.Response(200, text="<html>captcha</html>"), "验证码"),
        (httpx.Response(200, text="<html><body></body></html>"), "未解析到"),
    ],
)
def test_fetch_product_detail_failure_returns_fallback_empty_structure(response, expected_text):
    """详情页抓取/解析失败时返回保留 ASIN 的空结构、fallback 标识与说明。"""
    adapter, _ = _adapter(_robots_handler(lambda request: response))

    detail = adapter.fetch_product_detail("B000TEST01", Marketplace.US)

    assert detail.available is False
    assert detail.source is DataSource.FALLBACK
    assert detail.confidence is Confidence.LOW
    assert detail.asin == "B000TEST01"
    assert detail.marketplace is Marketplace.US
    assert detail.title == ""
    assert detail.brand == ""
    assert detail.price is None
    assert detail.bullet_count == 0
    assert detail.image_count == 0
    assert detail.has_video is False
    assert detail.has_a_plus is False
    assert detail.bsr is None
    assert expected_text in detail.message
    assert detail.fetched_at == NOW


def test_fetch_product_detail_validates_asin():
    """空 ASIN 抛出 ValueError，不发请求。"""
    recorder = _Recorder()
    adapter = AmazonProductAdapter(
        ComplianceHttpClient(
            POLICY,
            transport=_transport(recorder, lambda request: httpx.Response(200, text="")),
            sleep=recorder.sleeps.append,
            rng=random.Random(7),
        ),
        now=lambda: NOW,
    )

    with pytest.raises(ValueError):
        adapter.fetch_product_detail("  ", Marketplace.US)
    assert recorder.requests == []


@pytest.mark.parametrize(
    "kwargs",
    [
        {"timeout_seconds": 0.0},
        {"max_retries": -1},
        {"min_delay_seconds": -0.1},
        {"max_delay_seconds": -0.1},
        {"min_delay_seconds": 3.0, "max_delay_seconds": 1.0},
    ],
)
def test_crawler_policy_rejects_invalid_values(kwargs):
    """爬虫策略参数校验：超时/重试/延迟必须合法。"""
    with pytest.raises(ValueError):
        CrawlerPolicy(**kwargs)


def test_search_card_recognizes_sgd_from_symbol_and_parses_split_price():
    """搜索卡片符号节点为 SGD 且整数带尾点时，价格正确且币种识别为 SGD。"""
    card = _card(
        asin="B000TEST10",
        title="Singapore Mouse",
        price_offscreen=None,
        price_symbol="SGD",
        price_whole="36.",
        price_fraction="45",
    )
    adapter, _ = _adapter(
        _robots_handler(lambda request: httpx.Response(200, text=_search_html(card)))
    )

    result = adapter.search_products("mouse", Marketplace.US, limit=10)

    product = result.products[0]
    assert product.price == Decimal("36.45")
    assert product.currency == "SGD"


@pytest.mark.parametrize(
    ("symbol", "expected_currency"),
    [
        ("SGD", "SGD"),
        ("S$", "SGD"),
        ("SG$", "SGD"),
        ("USD", "USD"),
        ("US$", "USD"),
        ("$", "USD"),
        ("GBP", "GBP"),
        ("£", "GBP"),
        ("EUR", "EUR"),
        ("€", "EUR"),
        ("CAD", "CAD"),
        ("C$", "CAD"),
        ("CA$", "CAD"),
        ("JPY", "JPY"),
        ("¥", "JPY"),
        ("￥", "JPY"),
        ("CNY", "CNY"),
        ("RMB", "CNY"),
        ("AUD", "AUD"),
        ("A$", "AUD"),
    ],
)
def test_search_card_maps_currency_symbols_to_iso_codes(symbol, expected_currency):
    """搜索卡片符号节点映射为 ISO 币种代码；裸 $ 保持 US 默认 USD。"""
    card = _card(
        price_offscreen=None,
        price_symbol=symbol,
        price_whole="36",
        price_fraction="45",
    )
    adapter, _ = _adapter(
        _robots_handler(lambda request: httpx.Response(200, text=_search_html(card)))
    )

    result = adapter.search_products("mouse", Marketplace.US, limit=10)

    assert result.products[0].currency == expected_currency


@pytest.mark.parametrize(
    ("offscreen", "expected_currency"),
    [
        ("SGD36.45", "SGD"),
        ("S$36.45", "SGD"),
        ("SG$36.45", "SGD"),
        ("US$36.45", "USD"),
        ("£36.45", "GBP"),
        ("€36.45", "EUR"),
        ("36,45 €", "EUR"),
        ("C$36.45", "CAD"),
        ("CA$36.45", "CAD"),
        ("¥1,200", "JPY"),
        ("RMB 36.45", "CNY"),
        ("A$36.45", "AUD"),
    ],
)
def test_search_card_recognizes_currency_from_offscreen_price_prefix(offscreen, expected_currency):
    """符号节点为裸 $ 时，从 offscreen 价格文本前缀识别币种。"""
    card = _card(
        price_offscreen=offscreen,
        price_symbol="$",
        price_whole="36",
        price_fraction="45",
    )
    adapter, _ = _adapter(
        _robots_handler(lambda request: httpx.Response(200, text=_search_html(card)))
    )

    result = adapter.search_products("mouse", Marketplace.US, limit=10)

    assert result.products[0].currency == expected_currency


@pytest.mark.parametrize("symbol", ["", "₩", "XYZ"])
def test_search_card_falls_back_to_marketplace_currency_for_unknown_symbol(symbol):
    """无法识别或缺失币种符号时回退站点默认货币（DE → EUR）。"""
    card = _card(
        price_offscreen=None,
        price_symbol=symbol,
        price_whole="36",
        price_fraction="45",
    )
    adapter, _ = _adapter(
        _robots_handler(lambda request: httpx.Response(200, text=_search_html(card)))
    )

    result = adapter.search_products("mouse", Marketplace.DE, limit=10)

    product = result.products[0]
    assert product.price == Decimal("36.45")
    assert product.currency == "EUR"


def test_fetch_product_detail_recognizes_currency_from_price_text():
    """详情页 offscreen 价格文本含 SGD 前缀时识别为 SGD。"""
    html = _detail_html(price="SGD36.45")
    adapter, _ = _adapter(_robots_handler(lambda request: httpx.Response(200, text=html)))

    detail = adapter.fetch_product_detail("B000TEST01", Marketplace.US)

    assert detail.price == Decimal("36.45")
    assert detail.currency == "SGD"


@pytest.mark.parametrize(
    ("price", "price_symbol", "expected_currency"),
    [
        ("$36.45", "SGD", "SGD"),
        ("S$36.45", "S$", "SGD"),
        ("36.45", "SGD", "SGD"),
    ],
)
def test_fetch_product_detail_recognizes_currency_from_price_symbol(
    price, price_symbol, expected_currency
):
    """详情页核心价格区 .a-price-symbol 可识别币种并覆盖裸 $。"""
    html = _detail_html(price=price, price_symbol=price_symbol)
    adapter, _ = _adapter(_robots_handler(lambda request: httpx.Response(200, text=html)))

    detail = adapter.fetch_product_detail("B000TEST01", Marketplace.US)

    assert detail.price == Decimal("36.45")
    assert detail.currency == expected_currency


@pytest.mark.parametrize(
    ("marketplace", "price", "price_symbol", "expected_currency"),
    [
        (Marketplace.DE, "19,99", None, "EUR"),
        (Marketplace.DE, "36.45", "XYZ", "EUR"),
        (Marketplace.US, "£36.45", None, "GBP"),
        (Marketplace.US, "36,45 €", None, "EUR"),
        (Marketplace.US, "￥1,200", None, "JPY"),
        (Marketplace.US, "36.45", None, "USD"),
    ],
)
def test_fetch_product_detail_detects_or_falls_back_to_marketplace_currency(
    marketplace, price, price_symbol, expected_currency
):
    """详情页识别价格文本币种；无符号或未知符号回退站点默认货币。"""
    html = _detail_html(price=price, price_symbol=price_symbol)
    adapter, _ = _adapter(_robots_handler(lambda request: httpx.Response(200, text=html)))

    detail = adapter.fetch_product_detail("B000TEST01", marketplace)

    assert detail.currency == expected_currency
