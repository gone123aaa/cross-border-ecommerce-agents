"""利润与对账证据化解释的 OpenAI 兼容适配器（默认由服务降级确定性解释）。"""

from __future__ import annotations

import httpx

_CHAT_PATH = "/chat/completions"


class ProfitExplanationError(RuntimeError):
    """解释 LLM 调用异常（消息不含 API Key 与响应体）。"""


class ProfitExplanationConfigurationError(ProfitExplanationError):
    """LLM base_url/api_key/model 缺失。"""


class ProfitExplanationAdapter:
    """最简 Chat Completions 调用；单次尝试、无自动重试。"""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        *,
        timeout_seconds: float = 90.0,
        client: httpx.Client | None = None,
    ) -> None:
        self._base_url = base_url.strip().rstrip("/")
        self._api_key = api_key.strip()
        self._model = model.strip()
        self._client = client or httpx.Client(timeout=timeout_seconds)
        self._owns_client = client is None

    def close(self) -> None:
        """关闭内部创建的 HTTP 客户端。"""
        if self._owns_client:
            self._client.close()

    def chat(self, system_prompt: str, user_prompt: str) -> str:
        """调用 OpenAI 兼容 Chat Completions 并返回去空白文本。"""
        if not self._base_url or not self._api_key or not self._model:
            raise ProfitExplanationConfigurationError("LLM base_url/api_key/model 未配置")
        try:
            response = self._client.post(
                f"{self._base_url}{_CHAT_PATH}",
                json={
                    "model": self._model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                },
            )
        except httpx.HTTPError as exc:
            raise ProfitExplanationError(f"LLM 请求失败: {exc.__class__.__name__}") from exc
        if response.status_code >= 400:
            raise ProfitExplanationError(f"LLM 请求失败: HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProfitExplanationError("LLM 响应不是合法 JSON") from exc
        try:
            content = payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProfitExplanationError("LLM 响应缺少 choices[0].message.content") from exc
        if not isinstance(content, str) or not content.strip():
            raise ProfitExplanationError("LLM 返回空解释")
        return content.strip()
