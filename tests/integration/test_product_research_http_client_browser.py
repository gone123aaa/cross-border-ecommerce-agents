"""合规 HTTP 客户端浏览器请求头、阻断状态重试与诊断信息离线测试。

使用 httpx.MockTransport，不触网、不读 .env。
"""

from __future__ import annotations

import random

import httpx
import pytest

from contexts.product_research.infrastructure import compliance_http
from contexts.product_research.infrastructure.compliance_http import (
    BROWSER_ACCEPT,
    BROWSER_ACCEPT_ENCODING,
    BROWSER_USER_AGENTS,
    DEFAULT_ACCEPT,
    DEFAULT_ACCEPT_LANGUAGE,
    DEFAULT_USER_AGENT,
    ComplianceHttpClient,
    CrawlerBlockedError,
    CrawlerFetchError,
    CrawlerPolicy,
)


class _Recorder:
    """记录离线请求与睡眠延迟。"""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.sleeps: list[float] = []


class _FixedRng(random.Random):
    """固定随机数源：choice 返回指定下标，uniform 返回固定延迟。"""

    def __init__(self, choice_index: int = 0, delay: float = 0.0) -> None:
        super().__init__(0)
        self._choice_index = choice_index
        self._delay = delay
        self.choice_calls = 0

    def choice(self, seq):
        self.choice_calls += 1
        return seq[self._choice_index]

    def uniform(self, a: float, b: float) -> float:
        return self._delay


def _transport(recorder: _Recorder, handler):
    """包装请求处理器：记录请求后交给业务处理器。"""

    def wrapped(request: httpx.Request) -> httpx.Response:
        recorder.requests.append(request)
        return handler(request)

    return httpx.MockTransport(wrapped)


def _policy(**kwargs) -> CrawlerPolicy:
    """构造无延迟测试策略，仅覆盖重试相关参数。"""
    defaults = {
        "timeout_seconds": 5.0,
        "max_retries": 2,
        "min_delay_seconds": 1.0,
        "max_delay_seconds": 2.0,
    }
    defaults.update(kwargs)
    return CrawlerPolicy(**defaults)


def _client(handler, recorder: _Recorder | None = None, **kwargs) -> ComplianceHttpClient:
    """构造注入 MockTransport 与假睡眠的 HTTP 客户端。"""
    recorder = recorder or _Recorder()
    kwargs.setdefault("policy", _policy())
    kwargs.setdefault("rng", random.Random(7))
    kwargs.setdefault("respect_robots", False)
    return ComplianceHttpClient(
        transport=_transport(recorder, handler),
        sleep=recorder.sleeps.append,
        **kwargs,
    )


def test_default_mode_keeps_original_headers_and_user_agent():
    """browser_headers 默认 False 时保持原有 UA 与请求头不变。"""
    recorder = _Recorder()
    client = _client(lambda request: httpx.Response(200, text="ok"), recorder)
    try:
        client.fetch_text("https://example.test/page")
    finally:
        client.close()

    headers = recorder.requests[0].headers
    assert headers["user-agent"] == DEFAULT_USER_AGENT
    assert headers["accept"] == DEFAULT_ACCEPT
    assert headers["accept-language"] == DEFAULT_ACCEPT_LANGUAGE
    # 默认模式请求头与原实现完全一致（不额外指定 Accept-Encoding）
    original = httpx.Client(
        headers={
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept": DEFAULT_ACCEPT,
            "Accept-Language": DEFAULT_ACCEPT_LANGUAGE,
        }
    )
    try:
        assert client._client.headers == original.headers
    finally:
        original.close()


def test_browser_headers_pick_ua_from_injected_rng_and_stay_fixed():
    """browser_headers=True 时按 rng 选定浏览器 UA，并在实例生命周期固定。"""
    recorder = _Recorder()
    rng = _FixedRng(choice_index=1)
    client = _client(
        lambda request: httpx.Response(200, text="ok"),
        recorder,
        rng=rng,
        browser_headers=True,
    )
    try:
        client.fetch_text("https://example.test/one")
        client.fetch_text("https://example.test/two")
    finally:
        client.close()

    assert rng.choice_calls == 1
    expected_ua = BROWSER_USER_AGENTS[1]
    assert len(BROWSER_USER_AGENTS) == 3
    assert all("Chrome/125.0.0.0" in ua for ua in BROWSER_USER_AGENTS)
    for request in recorder.requests:
        assert request.headers["user-agent"] == expected_ua
        assert request.headers["accept"] == BROWSER_ACCEPT
        assert request.headers["accept-language"] == DEFAULT_ACCEPT_LANGUAGE
        assert request.headers["accept-encoding"] == BROWSER_ACCEPT_ENCODING


def test_browser_headers_explicit_user_agent_overrides_random_selection():
    """browser_headers=True 但显式指定 user_agent 时不调用 rng 选择。"""
    recorder = _Recorder()
    rng = _FixedRng(choice_index=0)
    client = _client(
        lambda request: httpx.Response(200, text="ok"),
        recorder,
        rng=rng,
        browser_headers=True,
        user_agent="CustomUA/1.0",
    )
    try:
        client.fetch_text("https://example.test/page")
    finally:
        client.close()

    assert rng.choice_calls == 0
    assert recorder.requests[0].headers["user-agent"] == "CustomUA/1.0"
    assert recorder.requests[0].headers["accept"] == BROWSER_ACCEPT


def test_browser_headers_constants_match_reference_values():
    """浏览器常量与参考脚本保持一致。"""
    assert BROWSER_ACCEPT == "text/html,application/json,*/*"
    assert BROWSER_ACCEPT_ENCODING == "gzip, deflate"
    assert BROWSER_USER_AGENTS == (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    )


@pytest.mark.parametrize("status", [429, 503])
def test_blocked_status_not_retried_when_flag_disabled(status: int):
    """retry_blocked_status 默认 False：429/503 立即阻断且只请求一次。"""
    recorder = _Recorder()
    client = _client(lambda request: httpx.Response(status, text="blocked"), recorder)
    try:
        with pytest.raises(CrawlerBlockedError) as excinfo:
            client.fetch_text("https://example.test/page")
    finally:
        client.close()

    assert len(recorder.requests) == 1
    assert f"HTTP {status}" in str(excinfo.value)
    assert "未尝试绕过" in str(excinfo.value)
    assert "已重试" not in str(excinfo.value)
    assert client.request_attempts == 1


@pytest.mark.parametrize("status", [429, 503])
def test_blocked_status_exhausted_with_retry_flag_enabled(status: int):
    """retry_blocked_status=True：429/503 有限重试，耗尽后按阻断错误报告。"""
    recorder = _Recorder()
    client = _client(
        lambda request: httpx.Response(status, text="<html><body>Busy</body></html>"),
        recorder,
        policy=_policy(max_retries=2, retry_blocked_status=True),
    )
    try:
        with pytest.raises(CrawlerBlockedError) as excinfo:
            client.fetch_text("https://example.test/page")
    finally:
        client.close()

    assert len(recorder.requests) == 3
    assert len(recorder.sleeps) == 3
    message = str(excinfo.value)
    assert f"HTTP {status}" in message
    assert "已重试 2 次" in message
    assert "未尝试绕过" in message
    assert "响应摘要：Busy" in message
    assert client.request_attempts == 3
    assert client.last_status == status


@pytest.mark.parametrize("status", [429, 503])
def test_blocked_status_recovers_within_retry_budget(status: int):
    """retry_blocked_status=True：前两次 429/503，第三次 200 时成功返回。"""
    recorder = _Recorder()
    responses = iter(
        [
            httpx.Response(status, text="busy"),
            httpx.Response(status, text="busy"),
            httpx.Response(200, text="<html><body>ok</body></html>"),
        ]
    )
    client = _client(
        lambda request: next(responses),
        recorder,
        policy=_policy(max_retries=2, retry_blocked_status=True),
    )
    try:
        text = client.fetch_text("https://example.test/page")
    finally:
        client.close()

    assert "ok" in text
    assert len(recorder.requests) == 3
    assert client.request_attempts == 3
    assert client.last_status == 200
    assert client.last_error == ""
    assert client.last_final_url == "https://example.test/page"


def test_forbidden_status_never_retried_even_with_retry_flag():
    """403 即使开启 retry_blocked_status 也立即阻断、不重试，并附响应摘要。"""
    recorder = _Recorder()
    client = _client(
        lambda request: httpx.Response(403, text="<html><body>Forbidden</body></html>"),
        recorder,
        policy=_policy(retry_blocked_status=True),
    )
    try:
        with pytest.raises(CrawlerBlockedError) as excinfo:
            client.fetch_text("https://example.test/page")
    finally:
        client.close()

    message = str(excinfo.value)
    assert len(recorder.requests) == 1
    assert "HTTP 403，未尝试绕过" in message
    assert "响应摘要：Forbidden" in message
    assert client.request_attempts == 1


def test_captcha_page_never_retried_even_with_retry_flag():
    """200 验证码页即使开启 retry_blocked_status 也立即阻断、不重试。"""
    recorder = _Recorder()
    client = _client(
        lambda request: httpx.Response(
            200, text="<html><body>Enter the characters you see below CAPTCHA</body></html>"
        ),
        recorder,
        policy=_policy(retry_blocked_status=True),
    )
    try:
        with pytest.raises(CrawlerBlockedError) as excinfo:
            client.fetch_text("https://example.test/page")
    finally:
        client.close()

    message = str(excinfo.value)
    assert len(recorder.requests) == 1
    assert "验证码" in message
    assert "未尝试绕过" in message
    # 200 响应不附加非 200 正文摘要
    assert "响应摘要" not in message
    assert client.last_status == 200
    assert client.request_attempts == 1


@pytest.mark.parametrize("status", [408, 500, 502, 504])
def test_other_transient_statuses_keep_fetch_error_semantics(status: int):
    """408/500/502/504 原重试逻辑不变：耗尽后抛 CrawlerFetchError 而非阻断错误。"""
    recorder = _Recorder()
    client = _client(
        lambda request: httpx.Response(status, text="temporary"),
        recorder,
        policy=_policy(max_retries=2, retry_blocked_status=True),
    )
    try:
        with pytest.raises(CrawlerFetchError) as excinfo:
            client.fetch_text("https://example.test/page")
    finally:
        client.close()

    message = str(excinfo.value)
    assert len(recorder.requests) == 3
    assert f"HTTP {status}" in message
    assert "已重试 2 次" in message
    assert "响应摘要：temporary" in message


def test_error_message_contains_compacted_and_truncated_response_summary():
    """非 200 响应摘要压缩空白并截断到 220 字符；空正文不附加摘要。"""
    long_text = "word " * 200
    recorder = _Recorder()
    client = _client(
        lambda request: httpx.Response(
            404, text=f"<html><body><h1>Not   Found</h1><p>\n {long_text}\n</p></body></html>"
        ),
        recorder,
    )
    try:
        with pytest.raises(CrawlerFetchError) as excinfo:
            client.fetch_text("https://example.test/page")
    finally:
        client.close()

    message = str(excinfo.value)
    assert "HTTP 404" in message
    summary = message.split("；响应摘要：", 1)[1]
    assert summary.startswith("Not Found word word")
    assert len(summary) == 220
    assert "  " not in summary
    assert client.last_status == 404
    assert client.last_response_bytes == len(
        b"<html><body><h1>Not   Found</h1><p>\n " + long_text.encode() + b"\n</p></body></html>"
    )
    assert client.last_final_url == "https://example.test/page"
    assert "HTTP 404" in client.last_error
    assert client.request_attempts == 1


def test_error_message_omits_summary_when_body_empty():
    """响应正文为空白时错误消息不附加响应摘要。"""
    client = _client(lambda request: httpx.Response(403, text="   \n"))
    try:
        with pytest.raises(CrawlerBlockedError) as excinfo:
            client.fetch_text("https://example.test/page")
    finally:
        client.close()

    assert str(excinfo.value) == "HTTP 403，未尝试绕过"


def test_diagnostics_reset_between_calls_and_record_timeout():
    """每次 fetch_text 重置诊断信息；网络异常也计入尝试次数。"""
    recorder = _Recorder()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/ok":
            return httpx.Response(200, text="hello")
        raise httpx.ConnectTimeout("timeout", request=request)

    client = _client(
        handler,
        recorder,
        policy=_policy(max_retries=1),
    )
    try:
        with pytest.raises(CrawlerFetchError) as excinfo:
            client.fetch_text("https://example.test/fail")
        assert "已重试 1 次" in str(excinfo.value)
        assert client.request_attempts == 2
        assert client.last_status is None
        assert client.last_response_bytes == 0
        assert client.last_final_url == ""
        assert "请求超时" in client.last_error

        text = client.fetch_text("https://example.test/ok")
        assert text == "hello"
        assert client.request_attempts == 1
        assert client.last_status == 200
        assert client.last_response_bytes == 5
        assert client.last_final_url == "https://example.test/ok"
        assert client.last_error == ""
    finally:
        client.close()


def test_client_passes_proxy_url_to_httpx(monkeypatch) -> None:
    """提供 proxy_url 时透传给 httpx.Client（仅评论适配器使用代理）。"""
    captured: dict = {}

    class _FakeClient:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)

        def close(self) -> None:
            captured["closed"] = True

    monkeypatch.setattr(compliance_http.httpx, "Client", _FakeClient)
    client = ComplianceHttpClient(
        proxy_url="http://proxy-user:secret-pass@proxy.example.com:18347",
        browser_headers=True,
    )
    client.close()

    assert captured["proxy"] == (
        "http://proxy-user:secret-pass@proxy.example.com:18347"
    )
    assert captured["closed"] is True


def test_client_without_proxy_keeps_default_httpx_client(monkeypatch) -> None:
    """未配置或空白 proxy_url 时不启用代理（proxy 为 None）。"""
    captured: dict = {}

    class _FakeClient:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)

        def close(self) -> None:
            pass

    monkeypatch.setattr(compliance_http.httpx, "Client", _FakeClient)
    for value in (None, "", "   "):
        captured.clear()
        client = ComplianceHttpClient(proxy_url=value)
        client.close()
        assert captured.get("proxy") is None
