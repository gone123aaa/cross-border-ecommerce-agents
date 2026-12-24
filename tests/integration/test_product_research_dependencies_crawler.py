"""应用容器装配爬虫策略与共享 HTTP 客户端的离线测试（不发网络请求）。"""

from __future__ import annotations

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
from contexts.product_research.interface.dependencies import (
    build_product_research_container,
)
from shared.infrastructure.config import Settings


def _settings() -> Settings:
    """构造不读取本机 .env 的测试配置。"""
    return Settings(
        _env_file=None,
        database_url="sqlite:///:memory:",
        jwt_secret="unit-test-jwt-secret-0123456789abcdef",
        llm_base_url="https://llm.example.local/v1",
        llm_api_key="sk-test-secret-key",
        llm_model="test-model",
        crawler_timeout_seconds=7.0,
        crawler_max_retries=3,
        crawler_min_delay_seconds=0.5,
        crawler_max_delay_seconds=1.5,
    )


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
        llm.close()
