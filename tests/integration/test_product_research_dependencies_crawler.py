"""应用容器装配爬虫策略与共享 HTTP 客户端的离线测试（不发网络请求）。"""

from __future__ import annotations

from contexts.product_research.infrastructure.amazon_review_adapter import (
    AmazonReviewAdapter,
)
from contexts.product_research.infrastructure.amazon_review_renderer import (
    AmazonReviewPageRenderer,
)
from contexts.product_research.infrastructure.compliance_http import (
    BROWSER_ACCEPT,
    BROWSER_ACCEPT_ENCODING,
    BROWSER_USER_AGENTS,
    ComplianceHttpClient,
)
from contexts.product_research.infrastructure.fake_data_adapters import (
    FakeCategoryAdapter,
    FakeKeywordAdapter,
    FakeReviewAdapter,
    FakeSupplierAdapter,
    FakeTrendAdapter,
)
from contexts.product_research.infrastructure.fake_llm_adapter import FakeLLMAdapter
from contexts.product_research.infrastructure.supplier_adapter import (
    SupplierSearchAdapter,
)
from contexts.product_research.infrastructure.supplier_renderer import (
    PlaywrightSupplierRenderer,
)
from contexts.product_research.interface.dependencies import (
    build_product_research_container,
)
from shared.infrastructure.config import Settings


def _settings(**overrides) -> Settings:
    """构造不读取本机 .env 的测试配置。"""
    values = {
        "database_url": "sqlite:///:memory:",
        "jwt_secret": "unit-test-jwt-secret-0123456789abcdef",
        "llm_base_url": "https://llm.example.local/v1",
        "llm_api_key": "sk-test-secret-key",
        "llm_model": "test-model",
        "crawler_timeout_seconds": 7.0,
        "crawler_max_retries": 3,
        "crawler_min_delay_seconds": 0.5,
        "crawler_max_delay_seconds": 1.5,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_container_wires_crawler_policy_and_browser_http_client():
    """容器装配后策略开启阻断状态重试，共享 HTTP 客户端开启浏览器头且关闭 robots。"""
    container = build_product_research_container(
        _settings(),
        None,  # type: ignore[arg-type]
        trend=FakeTrendAdapter(),
        category=FakeCategoryAdapter(),
        review=FakeReviewAdapter(),
        keyword=FakeKeywordAdapter(),
        supplier=FakeSupplierAdapter(),
    )

    # 不注入 amazon 与 llm：amazon 使用共享 HTTP 客户端，llm 构造不触网
    llm, amazon, *_ = container._resolve_adapters()
    http = amazon._http
    try:
        assert llm is not None
        assert isinstance(http, ComplianceHttpClient)
        # 共享 HTTP 客户端关闭 robots 检查并启用浏览器请求头
        assert http._respect_robots is False
        assert http._client.headers["accept"] == BROWSER_ACCEPT
        assert http._client.headers["accept-language"] == "en-US,en;q=0.9"
        assert http._client.headers["accept-encoding"] == BROWSER_ACCEPT_ENCODING
        assert http._client.headers["user-agent"] in BROWSER_USER_AGENTS
        # 策略透传配置并开启阻断状态有限重试
        policy = http._policy
        assert policy.timeout_seconds == 7.0
        assert policy.max_retries == 3
        assert policy.min_delay_seconds == 0.5
        assert policy.max_delay_seconds == 1.5
        assert policy.retry_blocked_status is True
    finally:
        http.close()
        llm.close()


def test_container_policy_shared_by_adapters_and_trends():
    """同一容器内真实适配器共享策略与 HTTP 客户端；趋势适配器只使用策略。"""
    container = build_product_research_container(
        _settings(),
        None,  # type: ignore[arg-type]
        category=FakeCategoryAdapter(),
        review=FakeReviewAdapter(),
        keyword=FakeKeywordAdapter(),
    )

    llm, amazon, trend, *_ = container._resolve_adapters()
    try:
        assert trend._policy is amazon._http._policy
        assert trend._policy.retry_blocked_status is True
        assert amazon._http._respect_robots is False
    finally:
        amazon._http.close()


def test_container_does_not_wire_renderer_by_default():
    """默认关闭 1688 渲染开关：供应商适配器不装配渲染器，保持纯 HTTP 行为。"""
    container = build_product_research_container(
        _settings(),
        None,  # type: ignore[arg-type]
        amazon=object(),
        trend=FakeTrendAdapter(),
        category=FakeCategoryAdapter(),
        review=FakeReviewAdapter(),
        keyword=FakeKeywordAdapter(),
    )

    _, _, _, _, _, _, supplier = container._resolve_adapters()
    try:
        assert isinstance(supplier, SupplierSearchAdapter)
        assert supplier._renderer is None
    finally:
        container._llm.close()
        supplier._http.close()


def test_container_wires_playwright_renderer_when_1688_render_enabled():
    """开启 1688 渲染开关：按配置装配 playwright 渲染器并注入供应商适配器。"""
    container = build_product_research_container(
        _settings(
            supplier_browser_render_enabled=True,
            supplier_1688_cookie="sgcookie=secret-value; cookie2=abc",
            supplier_render_timeout_seconds=12.0,
            supplier_render_min_interval_seconds=5.0,
        ),
        None,  # type: ignore[arg-type]
        amazon=object(),
        trend=FakeTrendAdapter(),
        category=FakeCategoryAdapter(),
        review=FakeReviewAdapter(),
        keyword=FakeKeywordAdapter(),
    )

    _, _, _, _, _, _, supplier = container._resolve_adapters()
    try:
        assert isinstance(supplier, SupplierSearchAdapter)
        renderer = supplier._renderer
        assert isinstance(renderer, PlaywrightSupplierRenderer)
        assert renderer._cookies == [
            {
                "name": "sgcookie",
                "value": "secret-value",
                "domain": ".1688.com",
                "path": "/",
            },
            {
                "name": "cookie2",
                "value": "abc",
                "domain": ".1688.com",
                "path": "/",
            },
        ]
        assert renderer._timeout_seconds == 12.0
        assert renderer._min_interval_seconds == 5.0
        # 渲染器构造不启动浏览器、不导入 playwright、不触网
        assert renderer._last_render_at is None
    finally:
        container._llm.close()
        supplier._http.close()


def test_container_renderer_without_cookie_returns_fallback_without_network():
    """开启渲染但未配置 Cookie：1688 搜索直接返回明确降级，不启动浏览器、不发请求。"""
    container = build_product_research_container(
        _settings(supplier_browser_render_enabled=True, supplier_1688_cookie=""),
        None,  # type: ignore[arg-type]
        amazon=object(),
        trend=FakeTrendAdapter(),
        category=FakeCategoryAdapter(),
        review=FakeReviewAdapter(),
        keyword=FakeKeywordAdapter(),
    )

    _, _, _, _, _, _, supplier = container._resolve_adapters()
    try:
        result = supplier.search_suppliers("宠物饮水机")
        assert result.available is False
        assert "Cookie" in result.message
        assert "浏览器渲染" in result.message
    finally:
        container._llm.close()
        supplier._http.close()


def test_container_wires_amazon_review_proxy_only_for_review_adapter():
    """配置 Amazon 评论代理时仅评论适配器使用独立代理客户端，其余适配器不变。"""
    container = build_product_research_container(
        _settings(
            amazon_review_proxy_url=(
                "http://proxy-user:secret-pass@proxy.example.com:18347"
            )
        ),
        None,  # type: ignore[arg-type]
        llm=FakeLLMAdapter(),
        amazon=object(),
        trend=FakeTrendAdapter(),
        category=FakeCategoryAdapter(),
        keyword=FakeKeywordAdapter(),
        supplier=FakeSupplierAdapter(),
    )

    llm, amazon, trend, category, review, keyword, supplier = (
        container._resolve_adapters()
    )
    try:
        assert isinstance(review, AmazonReviewAdapter)
        assert isinstance(review._http, ComplianceHttpClient)
        # 独立代理客户端开启了 httpx 代理挂载，其余共享客户端不受影响
        assert review._http._client._mounts
        assert review._http._respect_robots is False
    finally:
        review._http.close()


def test_container_review_keeps_shared_http_client_without_proxy():
    """未配置评论代理时评论适配器继续共享容器 HTTP 客户端且不启用代理。"""
    container = build_product_research_container(
        _settings(),
        None,  # type: ignore[arg-type]
        llm=FakeLLMAdapter(),
        trend=FakeTrendAdapter(),
        category=FakeCategoryAdapter(),
        keyword=FakeKeywordAdapter(),
        supplier=FakeSupplierAdapter(),
    )

    llm, amazon, trend, category, review, keyword, supplier = (
        container._resolve_adapters()
    )
    try:
        assert isinstance(review, AmazonReviewAdapter)
        assert review._http is amazon._http
        assert not review._http._client._mounts
    finally:
        amazon._http.close()


def test_container_wires_amazon_review_renderer_when_cookie_configured():
    """配置 Amazon 评论 Cookie 时为评论适配器装配无头渲染器（优先于代理配置）。"""
    container = build_product_research_container(
        _settings(
            amazon_review_cookie="session-id=secret-session; x-main=secret-main",
            amazon_review_proxy_url=(
                "http://proxy-user:secret-pass@proxy.example.com:18347"
            ),
        ),
        None,  # type: ignore[arg-type]
        llm=FakeLLMAdapter(),
        amazon=object(),
        trend=FakeTrendAdapter(),
        category=FakeCategoryAdapter(),
        keyword=FakeKeywordAdapter(),
        supplier=FakeSupplierAdapter(),
    )

    llm, amazon, trend, category, review, keyword, supplier = (
        container._resolve_adapters()
    )
    try:
        assert isinstance(review, AmazonReviewAdapter)
        renderer = review._renderer
        assert isinstance(renderer, AmazonReviewPageRenderer)
        assert renderer._proxy_url == "http://proxy-user:secret-pass@proxy.example.com:18347"
        assert renderer._cookies == [
            {
                "name": "session-id",
                "value": "secret-session",
                "domain": ".amazon.com",
                "path": "/",
            },
            {
                "name": "x-main",
                "value": "secret-main",
                "domain": ".amazon.com",
                "path": "/",
            },
        ]
        # 配置了渲染 Cookie 时不再启用 HTTP 代理
        assert not review._http._client._mounts
    finally:
        review._http.close()
