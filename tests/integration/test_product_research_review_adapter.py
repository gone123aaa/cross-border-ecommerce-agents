"""选品调研 Amazon 评论适配器离线测试（httpx.MockTransport，不触网、不读 .env）。"""

from __future__ import annotations

import random
from datetime import UTC, datetime

import httpx
import pytest

from contexts.product_research.domain.models import Confidence, DataSource, Marketplace
from contexts.product_research.domain.ports import ReviewPort
from contexts.product_research.infrastructure.amazon_review_adapter import (
    AmazonReviewAdapter,
)
from contexts.product_research.infrastructure.compliance_http import (
    ROBOTS_AGENT_TOKEN,
    ComplianceHttpClient,
    CrawlerPolicy,
)
from contexts.product_research.infrastructure.supplier_renderer import (
    SupplierRenderError,
)

NOW = datetime(2026, 12, 24, 11, 0, tzinfo=UTC)
DEFAULT_ROBOTS = "User-agent: *\nAllow: /\n"
POLICY = CrawlerPolicy(
    timeout_seconds=5.0,
    max_retries=2,
    min_delay_seconds=1.0,
    max_delay_seconds=2.0,
)


class _Recorder:
    """记录请求与随机延迟，便于断言合规抓取行为。"""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.sleeps: list[float] = []


def _transport(recorder: _Recorder, handler) -> httpx.MockTransport:
    def wrapped(request: httpx.Request) -> httpx.Response:
        recorder.requests.append(request)
        return handler(request)

    return httpx.MockTransport(wrapped)


def _adapter(
    handler,
    *,
    policy: CrawlerPolicy = POLICY,
    recorder: _Recorder | None = None,
) -> tuple[AmazonReviewAdapter, _Recorder]:
    """构造注入假睡眠与预设随机源的评论适配器。"""
    recorder = recorder or _Recorder()
    http = ComplianceHttpClient(
        policy,
        transport=_transport(recorder, handler),
        sleep=recorder.sleeps.append,
        rng=random.Random(7),
    )
    return AmazonReviewAdapter(http, now=lambda: NOW), recorder


def _robots_handler(handler, *, robots_status: int = 200, robots_text: str = DEFAULT_ROBOTS):
    """返回先响应 robots.txt、其余交给业务处理器的处理器。"""
    robots = httpx.Response(robots_status, text=robots_text)
    return lambda request: robots if request.url.path == "/robots.txt" else handler(request)


def _card(
    review_id: str,
    stars: str,
    title: str,
    body: str,
    *,
    date: str = "Reviewed in the United States on January 2, 2026",
) -> str:
    """构造单条 Amazon 评论卡片 HTML。"""
    return f"""
    <div id="customer_review-{review_id}" data-hook="review">
      <i data-hook="review-star-rating"><span class="a-icon-alt">{stars} out of 5 stars</span></i>
      <a data-hook="review-title"><span>{title}</span></a>
      <span data-hook="review-date">{date}</span>
      <span data-hook="review-body"><span>{body}</span></span>
    </div>
    """


def _page(*cards: str) -> str:
    """构造评论页面 HTML。"""
    return "<html><body>" + "".join(cards) + "</body></html>"


def _review_pages(pages: dict[str, httpx.Response]):
    """按 /product-reviews/<asin> 路由返回评论页。"""

    def handler(request: httpx.Request) -> httpx.Response:
        for asin, response in pages.items():
            if request.url.path == f"/product-reviews/{asin}":
                return response
        return httpx.Response(404, text="not found")

    return _robots_handler(handler)


def _review_urls(recorder: _Recorder) -> list[str]:
    return [str(r.url) for r in recorder.requests if r.url.path != "/robots.txt"]


def test_review_adapter_parses_multiple_asins_and_marks_live_source() -> None:
    """解析多个 ASIN 评论页并返回 LIVE、来源、获取时间与 Medium 置信度。"""
    handler = _review_pages(
        {
            "B001": httpx.Response(
                200,
                text=_page(
                    _card(
                        "R1",
                        "5.0",
                        "Quiet and easy to clean",
                        "Love this fountain, very quiet at night.",
                    ),
                    _card(
                        "R2",
                        "4.0",
                        "Durable",
                        "Works great.",
                        date="Reviewed on January 5, 2026",
                    ),
                ),
            ),
            "B002": httpx.Response(
                200,
                text=_page(_card("R3", "2.0", "Leaks a lot", "It leaks water and is noisy.")),
            ),
        }
    )
    adapter, recorder = _adapter(handler)
    assert isinstance(adapter, ReviewPort)

    result = adapter.fetch_reviews(["B001", "B002"], Marketplace.US, limit=10)

    assert result.available is True
    assert result.source is DataSource.LIVE
    assert result.confidence is Confidence.MEDIUM
    assert result.asins == ("B001", "B002")
    assert result.marketplace is Marketplace.US
    assert result.limit == 10
    assert len(result.reviews) == 3
    first = result.reviews[0]
    assert first.review_id == "R1"
    assert first.asin == "B001"
    assert first.rating == 5
    assert first.title == "Quiet and easy to clean"
    assert first.body == "Love this fountain, very quiet at night."
    assert first.reviewed_at == "Reviewed in the United States on January 2, 2026"
    assert result.reviews[1].rating == 4
    assert result.reviews[2].asin == "B002"
    assert result.reviews[2].rating == 2
    assert result.source_name == "Amazon 商品评论页（amazon.com）"
    assert result.fetched_at == NOW
    assert result.message and "评论" in result.message

    urls = _review_urls(recorder)
    assert len(urls) == 2
    assert urls[0].startswith("https://www.amazon.com/product-reviews/B001")
    assert "reviewerType=all_reviews" in urls[0]
    assert urls[1].startswith("https://www.amazon.com/product-reviews/B002")
    robots_requests = [r for r in recorder.requests if r.url.path == "/robots.txt"]
    assert len(robots_requests) == 1
    assert str(robots_requests[0].url) == "https://www.amazon.com/robots.txt"
    assert ROBOTS_AGENT_TOKEN in robots_requests[0].headers["user-agent"]
    assert all(1.0 <= delay <= 2.0 for delay in recorder.sleeps)


def test_review_adapter_truncates_at_limit_and_stops_requesting_more_asins() -> None:
    """达到 limit 后截断评论并停止抓取后续 ASIN 页面。"""
    page = _page(
        _card("R1", "5.0", "Great", "Quiet and durable."),
        _card("R2", "4.0", "Good", "Works fine."),
        _card("R3", "3.0", "Okay", "Average."),
        _card("R4", "2.0", "Bad", "It leaks."),
    )
    handler = _review_pages(
        {
            "B001": httpx.Response(200, text=page),
            "B002": httpx.Response(200, text=page),
        }
    )
    adapter, recorder = _adapter(handler)

    result = adapter.fetch_reviews(["B001", "B002"], limit=2)

    assert [review.review_id for review in result.reviews] == ["R1", "R2"]
    assert len(result.reviews) == 2
    assert len(_review_urls(recorder)) == 1
    assert "/product-reviews/B001" in _review_urls(recorder)[0]


def test_review_adapter_title_skips_rating_span_inside_title_anchor() -> None:
    """标题锚点内同时含评分图标文本时只取真实标题文本。"""
    html = _page(
        """
        <div id="customer_review-R1" data-hook="review">
          <i data-hook="review-star-rating"><span class="a-icon-alt">5.0 out of 5 stars</span></i>
          <a data-hook="review-title">
            <span class="a-icon-alt">5.0 out of 5 stars</span>
            <span>Real review title</span>
          </a>
          <span data-hook="review-body"><span>Quiet and durable.</span></span>
        </div>
        """
    )
    adapter, _ = _adapter(_review_pages({"B001": httpx.Response(200, text=html)}))

    result = adapter.fetch_reviews(["B001"], limit=5)

    assert len(result.reviews) == 1
    assert result.reviews[0].title == "Real review title"
    assert result.reviews[0].rating == 5


def test_review_adapter_marks_high_confidence_with_five_reviews() -> None:
    """解析到至少 5 条评论时置信度为 High。"""
    page = _page(
        *[
            _card(f"R{index}", "5.0", f"Title {index}", f"Great product {index}.")
            for index in range(1, 6)
        ]
    )
    adapter, _ = _adapter(
        _review_pages({"B001": httpx.Response(200, text=page)})
    )

    result = adapter.fetch_reviews(["B001"], limit=5)

    assert len(result.reviews) == 5
    assert result.confidence is Confidence.HIGH


def test_review_adapter_partial_asin_failure_keeps_available_reviews() -> None:
    """部分 ASIN 被阻断时保留其他 ASIN 的评论，并在说明中标注失败项。"""
    handler = _review_pages(
        {
            "B001": httpx.Response(403, text="Access Denied"),
            "B002": httpx.Response(
                200,
                text=_page(_card("R3", "2.0", "Leaks", "It leaks.")),
            ),
        }
    )
    adapter, recorder = _adapter(handler)

    result = adapter.fetch_reviews(["B001", "B002"], limit=5)

    assert result.available is True
    assert result.source is DataSource.LIVE
    assert [review.review_id for review in result.reviews] == ["R3"]
    assert result.confidence is Confidence.LOW
    assert "B001" in result.message and "获取失败" in result.message
    # 403 不重试、不绕过
    b001_requests = [r for r in _review_urls(recorder) if "/B001" in r]
    assert len(b001_requests) == 1


def test_review_adapter_all_blocked_returns_fallback() -> None:
    """所有 ASIN 都被阻断时返回 fallback 空结构 + Low + 说明。"""
    adapter, _ = _adapter(
        _review_pages({"B001": httpx.Response(403, text="Access Denied")})
    )

    result = adapter.fetch_reviews(["B001"])

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.reviews == ()
    assert result.asins == ("B001",)
    assert "获取失败" in result.message


def test_review_adapter_respects_robots_disallow() -> None:
    """robots.txt 禁止抓取时返回 fallback 且不发起评论页请求。"""
    adapter, recorder = _adapter(
        _robots_handler(
            lambda request: httpx.Response(
                200, text=_page(_card("R1", "5.0", "Great", "Love it."))
            ),
            robots_text="User-agent: *\nDisallow: /\n",
        )
    )

    result = adapter.fetch_reviews(["B001"])

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.reviews == ()
    assert _review_urls(recorder) == []


@pytest.mark.parametrize(
    "html",
    [
        "",
        "<html><body>no reviews here</body></html>",
        _page(_card("BAD", "not-a-rating", "Broken", "Missing rating.")),
        _page(
            '<div data-hook="review" id="customer_review-NO-BODY">'
            '<i data-hook="review-star-rating">'
            '<span class="a-icon-alt">5.0 out of 5 stars</span>'
            "</i></div>"
        ),
    ],
)
def test_review_adapter_invalid_html_returns_fallback(html: str) -> None:
    """空页面、结构变化或卡片缺少评分/正文时返回 fallback 空结构 + 说明。"""
    adapter, _ = _adapter(
        _review_pages({"B001": httpx.Response(200, text=html)})
    )

    result = adapter.fetch_reviews(["B001"])

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.reviews == ()
    assert "未解析到" in result.message


def test_review_adapter_validates_asins_and_limit() -> None:
    """空 ASIN 列表、空白 ASIN 或非法 limit 抛出 ValueError，不发请求。"""
    recorder = _Recorder()
    adapter = AmazonReviewAdapter(
        ComplianceHttpClient(
            POLICY,
            transport=_transport(recorder, lambda request: httpx.Response(200, text="")),
            sleep=recorder.sleeps.append,
            rng=random.Random(7),
        ),
        now=lambda: NOW,
    )

    with pytest.raises(ValueError):
        adapter.fetch_reviews([])
    with pytest.raises(ValueError):
        adapter.fetch_reviews(["   "])
    with pytest.raises(ValueError):
        adapter.fetch_reviews(["B001"], limit=0)
    assert recorder.requests == []


@pytest.mark.live
def test_review_adapter_live_amazon_fetch() -> None:
    """真实网络连通性测试（live，默认跳过，运行前需用户批准）。"""
    with ComplianceHttpClient(
        CrawlerPolicy(
            timeout_seconds=10.0,
            max_retries=1,
            min_delay_seconds=1.0,
            max_delay_seconds=2.0,
        )
    ) as http:
        result = AmazonReviewAdapter(http).fetch_reviews(["B08N5WRWNW"], limit=5)

    assert result.source_name == "Amazon 商品评论页（amazon.com）"
    assert result.marketplace is Marketplace.US


class _FakeRenderer:
    """记录渲染调用的假渲染器；按 URL 返回预设 HTML 或抛异常。"""

    def __init__(
        self,
        *,
        pages: dict[str, str] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._pages = pages or {}
        self._error = error
        self.calls: list[dict] = []

    def render(self, url: str, *, wait_selector: str | None = None) -> str:
        self.calls.append({"url": url, "wait_selector": wait_selector})
        if self._error is not None:
            raise self._error
        for asin, html in self._pages.items():
            if f"/product-reviews/{asin}" in url:
                return html
        return ""


def test_review_adapter_uses_renderer_and_skips_http() -> None:
    """注入渲染器时通过无头浏览器获取评论页，不发 HTTP/robots 请求。"""
    html = _page(
        _card("R1", "5.0", "Quiet and easy to clean", "Very quiet at night."),
        _card("R2", "2.0", "Leaks a lot", "It leaks water and is noisy."),
    )
    renderer = _FakeRenderer(pages={"B001": html})
    base_adapter, recorder = _adapter(_review_pages({}))
    adapter = AmazonReviewAdapter(base_adapter._http, now=lambda: NOW, renderer=renderer)

    result = adapter.fetch_reviews(["B001"], Marketplace.US, limit=5)

    assert result.available is True
    assert result.source is DataSource.LIVE
    assert result.confidence is Confidence.MEDIUM
    assert len(result.reviews) == 2
    assert result.reviews[0].title == "Quiet and easy to clean"
    assert result.reviews[1].rating == 2
    assert len(renderer.calls) == 1
    assert "/product-reviews/B001" in renderer.calls[0]["url"]
    assert renderer.calls[0]["wait_selector"] == (
        '[data-hook="review"], li[id^="customer_review-"], '
        'article[data-testid="arp-review"]'
    )
    assert recorder.requests == []


def test_review_adapter_renderer_failure_returns_fallback_once() -> None:
    """渲染失败时只尝试一次并返回 fallback + 明确说明，不回退到 HTTP。"""
    renderer = _FakeRenderer(
        error=SupplierRenderError("Amazon 评论页 渲染失败：TimeoutError: timeout")
    )
    base_adapter, recorder = _adapter(_review_pages({}))
    adapter = AmazonReviewAdapter(base_adapter._http, now=lambda: NOW, renderer=renderer)

    result = adapter.fetch_reviews(["B001"], Marketplace.US, limit=5)

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.reviews == ()
    assert "获取失败" in result.message
    assert "渲染失败" in result.message
    assert len(renderer.calls) == 1
    assert recorder.requests == []


def _new_layout_card(
    review_id: str,
    stars: str,
    title: str,
    body: str,
    *,
    date: str = "Reviewed in the United States on November 21, 2026",
) -> str:
    """构造新版 Amazon 评论卡片（arp-review 布局）HTML。"""
    return f"""
    <li id="customer_review-{review_id}" class="arp-review-item">
      <article class="arp-review" data-testid="arp-review">
        <span class="a-profile-name" data-testid="arp-review-author">Tester</span>
        <h5 class="arp-review-title">
          <span class="arp-stars" data-testid="arp-review-stars">
            <span role="img" aria-label="{stars} out of 5 stars"></span>
          </span>
          <span class="arp-review-title-content" data-testid="arp-review-title">{title}</span>
        </h5>
        <div class="arp-review-date a-size-base" data-testid="arp-review-date">{date}</div>
        <div class="arp-review-body" data-testid="arp-review-body">
          <div class="arp-rich-review-content"><span>{body}</span></div>
        </div>
      </article>
    </li>
    """


def test_review_adapter_parses_new_arp_review_layout() -> None:
    """新版 Amazon 评论页（li customer_review + arp-review）可解析标题/星级/正文/日期。"""
    html = _page(
        _new_layout_card(
            "RNEW1", "5.0", "Works great", "Very quiet and easy to clean."
        ),
        _new_layout_card(
            "RNEW2",
            "2.0",
            "Leaks a lot",
            "It leaks water and is noisy.",
            date="Reviewed in the United States on September 8, 2026",
        ),
    )
    renderer = _FakeRenderer(pages={"B001": html})
    base_adapter, recorder = _adapter(_review_pages({}))
    adapter = AmazonReviewAdapter(base_adapter._http, now=lambda: NOW, renderer=renderer)

    result = adapter.fetch_reviews(["B001"], Marketplace.US, limit=5)

    assert result.available is True
    assert result.source is DataSource.LIVE
    assert len(result.reviews) == 2
    first = result.reviews[0]
    assert first.review_id == "RNEW1"
    assert first.rating == 5
    assert first.title == "Works great"
    assert first.body == "Very quiet and easy to clean."
    assert first.reviewed_at == "Reviewed in the United States on November 21, 2026"
    assert result.reviews[1].review_id == "RNEW2"
    assert result.reviews[1].rating == 2
    assert result.reviews[1].title == "Leaks a lot"
    assert recorder.requests == []
