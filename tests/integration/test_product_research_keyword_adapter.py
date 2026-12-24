"""选品调研 Amazon 搜索建议适配器离线测试（httpx.MockTransport，不触网、不读 .env）。"""

from __future__ import annotations

import json
import random
from datetime import UTC, datetime

import httpx
import pytest

from contexts.product_research.domain.models import Confidence, DataSource, Marketplace
from contexts.product_research.infrastructure.amazon_keyword_adapter import (
    AmazonKeywordAdapter,
)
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
) -> tuple[AmazonKeywordAdapter, _Recorder]:
    """构造注入假睡眠与预设随机源的搜索建议适配器。"""
    recorder = recorder or _Recorder()
    http = ComplianceHttpClient(
        policy,
        transport=_transport(recorder, handler),
        sleep=recorder.sleeps.append,
        rng=random.Random(7),
    )
    return AmazonKeywordAdapter(http, now=lambda: NOW), recorder


def _robots_handler(handler, *, robots_status: int = 200, robots_text: str = DEFAULT_ROBOTS):
    """返回先响应 robots.txt、其余交给业务处理器的处理器。"""
    robots = httpx.Response(robots_status, text=robots_text)
    return lambda request: robots if request.url.path == "/robots.txt" else handler(request)


def _suggestions_payload(*values: str) -> str:
    """构造 Amazon 搜索建议 JSON 响应。"""
    return json.dumps(
        {"suggestions": [{"value": value, "refTag": "prefix"} for value in values]}
    )


def _api_urls(recorder: _Recorder) -> list[str]:
    return [str(r.url) for r in recorder.requests if r.url.path != "/robots.txt"]


def test_keyword_adapter_parses_suggestions_and_marks_live_source() -> None:
    """解析搜索建议 JSON 并返回 LIVE、来源、获取时间与置信度。"""
    payload = _suggestions_payload(
        "pet water fountain",
        "quiet water fountain",
        "water fountain for cats",
        "water fountain with filter",
        "water fountain stainless steel",
    )
    adapter, recorder = _adapter(
        _robots_handler(lambda request: httpx.Response(200, text=payload))
    )

    result = adapter.fetch_keyword_suggestions(
        "water fountain", Marketplace.US, limit=10
    )

    assert result.available is True
    assert result.source is DataSource.LIVE
    assert result.confidence is Confidence.HIGH
    assert result.seed_keyword == "water fountain"
    assert result.marketplace is Marketplace.US
    assert result.limit == 10
    assert result.suggestions == (
        "pet water fountain",
        "quiet water fountain",
        "water fountain for cats",
        "water fountain with filter",
        "water fountain stainless steel",
    )
    assert result.source_name == "Amazon 搜索建议（amazon.com）"
    assert result.fetched_at == NOW
    assert result.message and "启发式" in result.message

    urls = _api_urls(recorder)
    assert len(urls) == 1
    assert urls[0].startswith("https://completion.amazon.com/api/2017/suggestions?")
    assert "prefix=water+fountain" in urls[0]
    assert "mid=ATVPDKIKX0DER" in urls[0]
    assert "suggestion-type=KEYWORD" in urls[0]
    robots_requests = [r for r in recorder.requests if r.url.path == "/robots.txt"]
    assert len(robots_requests) == 1
    assert str(robots_requests[0].url) == "https://completion.amazon.com/robots.txt"
    assert ROBOTS_AGENT_TOKEN in robots_requests[0].headers["user-agent"]
    assert all(1.0 <= delay <= 2.0 for delay in recorder.sleeps)


@pytest.mark.parametrize(
    ("marketplace", "mid", "lop", "domain"),
    [
        (Marketplace.US, "ATVPDKIKX0DER", "en_US", "amazon.com"),
        (Marketplace.UK, "A1F83G8C2ARO7P", "en_GB", "amazon.co.uk"),
        (Marketplace.DE, "A1PA6795UKMFR9", "de_DE", "amazon.de"),
        (Marketplace.JP, "A1VC38T7YXB528", "ja_JP", "amazon.co.jp"),
        (Marketplace.CA, "A2EUQ1WTGCTBG2", "en_CA", "amazon.ca"),
    ],
)
def test_keyword_adapter_uses_marketplace_market_id_and_locale(
    marketplace: Marketplace, mid: str, lop: str, domain: str
) -> None:
    """不同站点使用对应的市场 ID、语言与来源名称。"""
    adapter, recorder = _adapter(
        _robots_handler(
            lambda request: httpx.Response(
                200, text=_suggestions_payload("pet water fountain")
            )
        )
    )

    result = adapter.fetch_keyword_suggestions("water fountain", marketplace, limit=5)

    assert result.marketplace is marketplace
    assert result.source_name == f"Amazon 搜索建议（{domain}）"
    url = _api_urls(recorder)[0]
    assert f"mid={mid}" in url
    assert f"lop={lop}" in url


def test_keyword_adapter_limits_and_skips_invalid_items() -> None:
    """仅保留有效建议并按照 limit 截断；建议不足时置信度为 Medium。"""
    payload = json.dumps(
        {
            "suggestions": [
                {"value": " first suggestion "},
                {"value": ""},
                {"refTag": "missing-value"},
                "not-a-dict",
                {"value": "second suggestion"},
                {"value": "third suggestion"},
            ]
        }
    )
    adapter, _ = _adapter(
        _robots_handler(lambda request: httpx.Response(200, text=payload))
    )

    result = adapter.fetch_keyword_suggestions("water", limit=2)

    assert result.suggestions == ("first suggestion", "second suggestion")
    assert result.confidence is Confidence.MEDIUM
    assert result.available is True


def test_keyword_adapter_blocked_response_returns_fallback() -> None:
    """403/429/503 等被阻断响应返回 fallback 空结构且不绕过。"""
    adapter, recorder = _adapter(
        _robots_handler(lambda request: httpx.Response(403, text="Access Denied"))
    )

    result = adapter.fetch_keyword_suggestions("water fountain")

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.suggestions == ()
    assert result.seed_keyword == "water fountain"
    assert result.marketplace is Marketplace.US
    assert "搜索建议" in result.source_name
    assert "获取失败" in result.message
    assert len(_api_urls(recorder)) == 1


def test_keyword_adapter_respects_robots_disallow() -> None:
    """robots.txt 禁止抓取时返回 fallback 且不发起业务请求。"""
    robots = "User-agent: *\nDisallow: /\n"
    adapter, recorder = _adapter(
        _robots_handler(
            lambda request: httpx.Response(200, text=_suggestions_payload("x")),
            robots_text=robots,
        )
    )

    result = adapter.fetch_keyword_suggestions("water fountain")

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.suggestions == ()
    assert _api_urls(recorder) == []


@pytest.mark.parametrize(
    "payload",
    [
        "not json",
        "{}",
        json.dumps({"suggestions": []}),
        json.dumps({"suggestions": [{"value": ""}]}),
    ],
)
def test_keyword_adapter_empty_or_invalid_payload_returns_fallback(payload: str) -> None:
    """响应不是有效 JSON 或没有有效建议时返回 fallback 空结构 + Low + 说明。"""
    adapter, _ = _adapter(
        _robots_handler(lambda request: httpx.Response(200, text=payload))
    )

    result = adapter.fetch_keyword_suggestions("water fountain")

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.suggestions == ()
    assert "未解析到" in result.message


def test_keyword_adapter_validates_seed_and_limit() -> None:
    """空种子词与非法 limit 抛出 ValueError，不发起任何请求。"""
    recorder = _Recorder()
    adapter = AmazonKeywordAdapter(
        ComplianceHttpClient(
            POLICY,
            transport=_transport(recorder, lambda request: httpx.Response(200, text="")),
            sleep=recorder.sleeps.append,
            rng=random.Random(7),
        ),
        now=lambda: NOW,
    )

    with pytest.raises(ValueError):
        adapter.fetch_keyword_suggestions("   ", Marketplace.US, limit=10)
    with pytest.raises(ValueError):
        adapter.fetch_keyword_suggestions("water fountain", Marketplace.US, limit=0)
    assert recorder.requests == []


@pytest.mark.live
def test_keyword_adapter_live_amazon_autocomplete() -> None:
    """真实 Amazon 搜索建议连通性测试（live，默认跳过，需显式运行）。"""
    policy = CrawlerPolicy(
        timeout_seconds=10.0,
        max_retries=1,
        min_delay_seconds=1.0,
        max_delay_seconds=2.0,
    )
    http = ComplianceHttpClient(policy)
    try:
        adapter = AmazonKeywordAdapter(http)
        result = adapter.fetch_keyword_suggestions("water fountain", Marketplace.US)
    finally:
        http.close()

    assert result.source_name.startswith("Amazon 搜索建议")
    assert isinstance(result.available, bool)
