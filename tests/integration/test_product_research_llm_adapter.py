"""阶段 2：OpenAI 兼容 LLM 适配器离线测试（httpx.MockTransport，不触网、不读 .env）。"""

from __future__ import annotations

import json

import httpx
import pytest

from contexts.product_research.domain.models import DEFAULT_LLM_MAX_CALLS_PER_RUN
from contexts.product_research.infrastructure.llm_adapter import (
    DEFAULT_LLM_TEMPERATURE,
    DEFAULT_LLM_TIMEOUT_SECONDS,
    LLMBudgetExceededError,
    LLMCallBudget,
    LLMConfigurationError,
    LLMRequestError,
    LLMResponseError,
    OpenAICompatibleLLMAdapter,
)

BASE_URL = "https://llm.example.local/v1"
API_KEY = "sk-test-secret-key"
MODEL = "test-model"


def _ok(content: str = "hello") -> httpx.Response:
    """构造 OpenAI 兼容的成功响应。"""
    return httpx.Response(
        200,
        json={"choices": [{"message": {"role": "assistant", "content": content}}]},
    )


def _adapter(handler, **kwargs) -> OpenAICompatibleLLMAdapter:
    """构造注入 MockTransport 与假 sleep 的适配器。"""
    defaults = {
        "base_url": BASE_URL,
        "api_key": API_KEY,
        "model": MODEL,
        "transport": httpx.MockTransport(handler),
        "sleep": lambda _: None,
    }
    defaults.update(kwargs)
    return OpenAICompatibleLLMAdapter(**defaults)


def test_chat_posts_openai_compatible_request_and_returns_content():
    """按 OpenAI 兼容 Chat Completions 协议发送请求并去除响应首尾空白。"""
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["content_type"] = request.headers.get("content-type")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return _ok("  hello  ")

    adapter = _adapter(handler, base_url=f"{BASE_URL}/")

    assert adapter.chat("sys prompt", "user prompt") == "hello"
    assert captured["method"] == "POST"
    assert captured["url"] == f"{BASE_URL}/chat/completions"
    assert captured["auth"] == f"Bearer {API_KEY}"
    assert captured["content_type"].startswith("application/json")
    assert captured["body"] == {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": "sys prompt"},
            {"role": "user", "content": "user prompt"},
        ],
        "temperature": DEFAULT_LLM_TEMPERATURE,
    }
    assert adapter.budget.used == 1
    assert adapter.budget.limit == DEFAULT_LLM_MAX_CALLS_PER_RUN


def test_default_timeout_is_ninety_seconds_for_report_generation():
    """LLM 请求默认超时为 90 秒（真实报告生成长请求验证后由 30 秒调整）。"""
    assert DEFAULT_LLM_TIMEOUT_SECONDS == 90.0
    adapter = _adapter(lambda request: _ok())
    assert adapter._client.timeout.read == 90.0
    assert adapter._client.timeout.connect == 90.0


def test_container_wires_configured_llm_timeout():
    """容器构造真实 LLM 适配器时透传配置的 llm_timeout_seconds（默认 90 秒）。"""
    from contexts.product_research.infrastructure.fake_data_adapters import (
        FakeAmazonProductAdapter,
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

    settings = Settings(
        _env_file=None,
        database_url="sqlite:///:memory:",
        jwt_secret="unit-test-jwt-secret-0123456789abcdef",
        llm_base_url="https://llm.example.local/v1",
        llm_api_key="sk-test-secret-key",
        llm_model="test-model",
        llm_timeout_seconds=75.0,
    )
    container = build_product_research_container(
        settings,
        None,  # type: ignore[arg-type]
        amazon=FakeAmazonProductAdapter(),
        trend=FakeTrendAdapter(),
        category=FakeCategoryAdapter(),
        review=FakeReviewAdapter(),
        keyword=FakeKeywordAdapter(),
        supplier=FakeSupplierAdapter(),
    )

    llm, *_ = container._resolve_adapters()
    assert llm._client.timeout.read == 75.0
    assert llm._client.timeout.connect == 75.0


def test_chat_supports_custom_temperature():
    """温度参数可在构造时配置并进入请求体。"""
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content.decode("utf-8")))
        return _ok()

    adapter = _adapter(handler, temperature=0.0)
    assert adapter.chat("sys", "user") == "hello"
    assert bodies[0]["temperature"] == 0.0


@pytest.mark.parametrize(
    ("field", "value"),
    [("base_url", ""), ("api_key", ""), ("model", ""), ("model", "   ")],
)
def test_missing_configuration_raises_without_any_request(field: str, value: str):
    """配置缺失时直接报配置错误，不发请求、不消耗预算、不回显密钥。"""
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return _ok()

    kwargs = {"base_url": BASE_URL, "api_key": API_KEY, "model": MODEL}
    kwargs[field] = value
    adapter = OpenAICompatibleLLMAdapter(
        transport=httpx.MockTransport(handler), sleep=lambda _: None, **kwargs
    )

    with pytest.raises(LLMConfigurationError) as excinfo:
        adapter.chat("sys", "user")

    assert requests == []
    assert adapter.budget.used == 0
    assert field in str(excinfo.value)
    assert API_KEY not in str(excinfo.value)


def test_transient_status_retries_once_then_succeeds():
    """503 瞬态错误最多重试 1 次，重试成功返回内容；每次尝试消耗预算。"""
    calls: list[int] = []
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(503, text="busy")
        return _ok("recovered")

    adapter = _adapter(handler, sleep=sleeps.append)

    assert adapter.chat("sys", "user") == "recovered"
    assert len(calls) == 2
    assert adapter.budget.used == 2
    assert adapter.remaining_calls == DEFAULT_LLM_MAX_CALLS_PER_RUN - 2
    assert len(sleeps) == 1 and sleeps[0] > 0


def test_persistent_transient_error_retries_at_most_once():
    """持续 500 只重试 1 次（共 2 次尝试）后抛出请求错误。"""
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(500, text="server error")

    adapter = _adapter(handler)

    with pytest.raises(LLMRequestError, match="HTTP 500"):
        adapter.chat("sys", "user")
    assert len(calls) == 2
    assert adapter.budget.used == 2


def test_non_retryable_client_error_does_not_retry():
    """401 等非瞬态 4xx 不重试，只发 1 次请求。"""
    calls: list[int] = []
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(401, text=f"invalid key {API_KEY}")

    adapter = _adapter(handler, sleep=sleeps.append)

    with pytest.raises(LLMRequestError, match="HTTP 401"):
        adapter.chat("sys", "user")
    assert len(calls) == 1
    assert adapter.budget.used == 1
    assert sleeps == []


def test_network_timeout_retries_once_then_succeeds():
    """网络超时属于瞬态错误，重试 1 次可恢复。"""
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("timed out", request=request)
        return _ok("after timeout")

    adapter = _adapter(handler)

    assert adapter.chat("sys", "user") == "after timeout"
    assert len(calls) == 2
    assert adapter.budget.used == 2


def test_network_error_persistent_raises_request_error_without_leaking_key():
    """持续网络异常抛出请求错误，异常文本不包含密钥。"""
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        raise httpx.ConnectError(f"connect failed {API_KEY}", request=request)

    adapter = _adapter(handler)

    with pytest.raises(LLMRequestError) as excinfo:
        adapter.chat("sys", "user")
    assert len(calls) == 2
    assert API_KEY not in str(excinfo.value)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="not-json"),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json={"choices": [{"message": {"content": ""}}]}),
        httpx.Response(200, json={"choices": [{"message": {"content": "   "}}]}),
        httpx.Response(200, json={"choices": [{"message": {"content": 123}}]}),
    ],
)
def test_invalid_response_body_is_response_error_after_one_retry(response: httpx.Response):
    """响应格式异常（非 JSON/缺 choices/内容为空）重试 1 次后抛出响应错误。"""
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return response

    adapter = _adapter(handler)

    with pytest.raises(LLMResponseError):
        adapter.chat("sys", "user")
    assert len(calls) == 2


def test_invalid_response_body_can_recover_on_retry():
    """首次响应格式异常，重试后格式正常则返回内容。"""
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(200, text="<html>bad gateway</html>")
        return _ok("fixed")

    adapter = _adapter(handler)

    assert adapter.chat("sys", "user") == "fixed"
    assert len(calls) == 2


def test_budget_exhausted_blocks_next_call_without_http_request():
    """调用预算用尽后，下一次 chat 直接抛预算超限，不再发请求。"""
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return _ok()

    adapter = _adapter(handler, max_calls=1)

    assert adapter.chat("sys", "user") == "hello"
    with pytest.raises(LLMBudgetExceededError, match="预算"):
        adapter.chat("sys", "user")
    assert len(calls) == 1
    assert adapter.budget.used == 1


def test_budget_exhausted_blocks_retry():
    """首次失败且预算已用尽时，不再重试，直接抛预算超限。"""
    calls: list[int] = []
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(500, text="server error")

    adapter = _adapter(handler, max_calls=1, sleep=sleeps.append)

    with pytest.raises(LLMBudgetExceededError):
        adapter.chat("sys", "user")
    assert len(calls) == 1
    assert sleeps == []
    assert adapter.budget.used == 1


def test_shared_budget_can_be_reset_between_runs():
    """共享预算对象可被多个适配器复用，reset 后重新计数。"""
    budget = LLMCallBudget(2)
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return _ok()

    first = _adapter(handler, budget=budget)
    second = _adapter(handler, budget=budget)

    assert first.budget is budget
    assert first.chat("a", "b") == "hello"
    assert second.chat("a", "b") == "hello"
    with pytest.raises(LLMBudgetExceededError):
        first.chat("a", "b")
    assert len(calls) == 2

    budget.reset()
    assert budget.used == 0
    assert first.chat("a", "b") == "hello"
    assert len(calls) == 3


def test_zero_budget_raises_without_request():
    """预算上限为 0 时任何调用都直接拒绝。"""
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return _ok()

    adapter = _adapter(handler, max_calls=0)
    with pytest.raises(LLMBudgetExceededError):
        adapter.chat("sys", "user")
    assert calls == []


@pytest.mark.parametrize("limit", [-1, -5])
def test_budget_rejects_negative_limit(limit: int):
    """预算上限不能为负数。"""
    with pytest.raises(ValueError):
        LLMCallBudget(limit)


@pytest.mark.parametrize(
    ("field", "value"),
    [("max_retries", -1), ("timeout_seconds", 0.0), ("timeout_seconds", -1.0), ("max_calls", -1)],
)
def test_adapter_rejects_invalid_constructor_options(field: str, value):
    """最大重试次数不能为负；超时时间必须为正；预算不能为负。"""
    def handler(request: httpx.Request) -> httpx.Response:
        return _ok()

    with pytest.raises(ValueError):
        _adapter(handler, **{field: value})


def test_error_does_not_leak_api_key_on_server_error():
    """服务端错误响应正文即使回显密钥，也不进入异常文本。"""
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text=f"forbidden {API_KEY}")

    adapter = _adapter(handler)

    with pytest.raises(LLMRequestError) as excinfo:
        adapter.chat("sys", "user")
    assert API_KEY not in str(excinfo.value)
    assert "HTTP 403" in str(excinfo.value)
