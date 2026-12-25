"""利润与对账 LLM 解释适配器离线测试。"""

from __future__ import annotations

import json

import httpx
import pytest

from contexts.profit_recon.infrastructure.explanation_adapter import (
    ProfitExplanationAdapter,
    ProfitExplanationConfigurationError,
    ProfitExplanationError,
)


def test_chat_posts_openai_compatible_request_and_strips_content() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        assert request.url.path.endswith("/chat/completions")
        assert request.headers["Authorization"] == "Bearer test-key"
        body = json.loads(request.content)
        assert body["model"] == "demo-model"
        assert [m["role"] for m in body["messages"]] == ["system", "user"]
        return httpx.Response(200, json={"choices": [{"message": {"content": "  解释文本  "}}]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = ProfitExplanationAdapter(
        "https://llm.example/v1/", "test-key", "demo-model", client=client
    )
    try:
        assert adapter.chat("sys", "user") == "解释文本"
    finally:
        adapter.close()
        client.close()
    assert len(calls) == 1


def test_configuration_missing_fails_without_request() -> None:
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    adapter = ProfitExplanationAdapter("", "test-key", "demo-model", client=client)
    try:
        with pytest.raises(ProfitExplanationConfigurationError):
            adapter.chat("sys", "user")
    finally:
        client.close()


@pytest.mark.parametrize(
    ("status", "body"),
    [
        (500, None),
        (200, "not-json"),
        (200, {"choices": []}),
        (200, {"choices": [{"message": {"content": "   "}}]}),
    ],
)
def test_errors_are_redacted_and_raise(status: int, body) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if body is None:
            return httpx.Response(500, text="server-secret-body")
        if body == "not-json":
            return httpx.Response(200, text="not-json")
        return httpx.Response(200, json=body)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = ProfitExplanationAdapter(
        "https://llm.example/v1", "super-secret-key", "demo-model", client=client
    )
    try:
        with pytest.raises(ProfitExplanationError) as exc_info:
            adapter.chat("sys", "user")
        message = str(exc_info.value)
        assert "super-secret-key" not in message and "server-secret-body" not in message
    finally:
        client.close()
