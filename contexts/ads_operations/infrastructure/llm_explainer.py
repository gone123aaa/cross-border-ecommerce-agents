"""可选 LLM 解释适配器：OpenAI 兼容 chat/completions；仅在配置开启且显式调用时触网。"""

from __future__ import annotations

import httpx

from contexts.ads_operations.domain.models import AdsDataSourceError


class ExplanationAdapterError(AdsDataSourceError):
    """解释模型调用失败（不暴露凭据或模型响应正文）。"""


class OpenAICompatibleExplainer:
    """OpenAI 兼容 LLM 解释端口实现（只做文字改写，不修改数字）。"""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        *,
        timeout: float = 90.0,
        tls_verify: bool = True,
        client: httpx.Client | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model = model
        self._client = client or httpx.Client(timeout=timeout, verify=tls_verify)
        self._owns_client = client is None

    def close(self) -> None:
        """关闭内部 HTTP 客户端。"""
        if self._owns_client:
            self._client.close()

    def explain(self, *, system_prompt: str, user_prompt: str) -> str:
        """调用 chat/completions 生成解释文本；失败抛出脱敏异常。"""
        headers = {"Authorization": f"Bearer {self._api_key}"}
        body = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.2,
        }
        try:
            response = self._client.post(
                f"{self._base_url}/chat/completions", json=body, headers=headers
            )
        except httpx.HTTPError as exc:
            raise ExplanationAdapterError(
                f"explanation request failed: {exc.__class__.__name__}"
            ) from exc
        if response.status_code >= 400:
            raise ExplanationAdapterError(
                f"explanation request failed with HTTP {response.status_code}"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ExplanationAdapterError("explanation returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise ExplanationAdapterError("explanation response is not an object")
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ExplanationAdapterError("explanation response missing choices")
        first = choices[0] if isinstance(choices[0], dict) else {}
        message = first.get("message") if isinstance(first.get("message"), dict) else {}
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ExplanationAdapterError("explanation response missing content")
        return content.strip()
