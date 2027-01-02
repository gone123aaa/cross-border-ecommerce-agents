"""模块五可选本地 LoRA 草稿模型适配器：调用独立推理服务 HTTP 接口（默认关闭）。

协议：POST {base_url}/generate，请求 JSON `{system, user, maxNewTokens}`，响应 `{text}`。
单次调用不自动重试；超时/非 2xx/非法响应/空文本统一抛 CsModelError，由服务层降级。
"""

from __future__ import annotations

import httpx

from contexts.cs_operations.domain.models import CsModelError

_DEFAULT_MAX_NEW_TOKENS = 256


class LocalDraftModelAdapter:
    """独立推理服务 HTTP 客户端（平台后端不加载 torch/transformers/peft）。"""

    def __init__(
        self,
        base_url: str,
        model_name: str = "",
        timeout: float = 90.0,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model_name = model_name
        self._timeout = timeout
        self._transport = transport

    def generate(self, *, system_prompt: str, user_prompt: str) -> str:
        """调用独立推理服务生成草稿文本（单次请求，不重试）。

        Args:
            system_prompt: 系统约束提示词。
            user_prompt: 上下文（订单事实 + 适用规则 + 脱敏客户表达）。

        Returns:
            模型返回的草稿文本。

        Raises:
            CsModelError: 请求超时/连接失败、非 200 状态、非法 JSON 或空文本。
        """
        payload: dict[str, object] = {
            "system": system_prompt,
            "user": user_prompt,
            "maxNewTokens": _DEFAULT_MAX_NEW_TOKENS,
        }
        if self._model_name:
            payload["model"] = self._model_name
        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                response = client.post(f"{self._base_url}/generate", json=payload)
        except httpx.HTTPError as exc:
            raise CsModelError("本地推理服务请求失败或超时") from exc
        if response.status_code != 200:
            raise CsModelError(f"本地推理服务返回状态码 {response.status_code}")
        try:
            data = response.json()
        except ValueError as exc:
            raise CsModelError("本地推理服务响应不是合法 JSON") from exc
        text = ""
        if isinstance(data, dict):
            raw = data.get("text") or data.get("answer") or ""
            text = str(raw).strip()
        if not text:
            raise CsModelError("本地推理服务返回空文本")
        return text

    def chat(self, *, messages: list[dict[str, str]], mode: str = "lora") -> str:
        """按 chat 消息列表调用独立推理服务生成回答（模型测试台使用）。

        Args:
            messages: system/user/assistant 消息列表。
            mode: 推理模式（lora 微调 / base 基座）。

        Returns:
            模型回答文本。

        Raises:
            CsModelError: 请求超时/连接失败、非 200 状态、非法 JSON 或空文本。
        """
        payload: dict[str, object] = {
            "messages": messages,
            "mode": mode,
            "maxNewTokens": _DEFAULT_MAX_NEW_TOKENS,
        }
        if self._model_name:
            payload["model"] = self._model_name
        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                response = client.post(f"{self._base_url}/generate", json=payload)
        except httpx.HTTPError as exc:
            raise CsModelError("本地推理服务请求失败或超时") from exc
        if response.status_code != 200:
            raise CsModelError(f"本地推理服务返回状态码 {response.status_code}")
        try:
            data = response.json()
        except ValueError as exc:
            raise CsModelError("本地推理服务响应不是合法 JSON") from exc
        text = ""
        if isinstance(data, dict):
            raw = data.get("text") or data.get("answer") or ""
            text = str(raw).strip()
        if not text:
            raise CsModelError("本地推理服务返回空文本")
        return text
