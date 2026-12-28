"""OpenAI 兼容 Chat Completions LLM 适配器。

只通过 httpx 调用 {base_url}/chat/completions；凭据由调用方从配置注入，
错误信息不包含请求头、响应正文或 API Key。内置每次运行的调用预算与最多 1 次重试。
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import httpx

from contexts.product_research.domain.models import (
    DEFAULT_LLM_MAX_CALLS_PER_RUN,
    LLMBudgetExceededError,
    LLMError,
)

DEFAULT_LLM_TIMEOUT_SECONDS = 90.0
DEFAULT_LLM_TEMPERATURE = 0.2
DEFAULT_LLM_MAX_RETRIES = 1
DEFAULT_LLM_RETRY_BACKOFF_SECONDS = 1.0
DEFAULT_LLM_MAX_CALLS = DEFAULT_LLM_MAX_CALLS_PER_RUN


class LLMConfigurationError(LLMError):
    """LLM 配置缺失或非法（不会发出请求）。"""


class LLMRequestError(LLMError):
    """LLM 请求失败（网络异常、超时或非 2xx 状态码）。"""


class LLMResponseError(LLMError):
    """LLM 响应内容不符合 Chat Completions 结构。"""


class LLMCallBudget:
    """一次运行内的 LLM 调用次数预算（线程内共享，可重置）。"""

    def __init__(self, limit: int = DEFAULT_LLM_MAX_CALLS) -> None:
        if limit < 0:
            raise ValueError("LLM 调用预算上限不能为负数")
        self._limit = limit
        self._used = 0

    @property
    def limit(self) -> int:
        """预算上限（本参数可配置，默认 12）。"""
        return self._limit

    @property
    def used(self) -> int:
        """已消耗的调用次数（每次 HTTP 尝试计 1 次，含重试）。"""
        return self._used

    @property
    def remaining(self) -> int:
        """剩余可用次数。"""
        return max(self._limit - self._used, 0)

    def consume(self) -> None:
        """消耗 1 次预算；已用尽时抛出 LLMBudgetExceededError。"""
        if self._used >= self._limit:
            raise LLMBudgetExceededError(
                f"LLM 调用预算已用尽（上限 {self._limit} 次），已停止继续调用"
            )
        self._used += 1

    def reset(self) -> None:
        """重置已用次数（供新一次运行使用）。"""
        self._used = 0


class OpenAICompatibleLLMAdapter:
    """OpenAI 兼容 Chat Completions 适配器。

    参数:
        base_url: 兼容服务地址（如 https://api.openai.com/v1）。
        api_key: 服务密钥（仅保存在内存，不写入日志或异常文本）。
        model: 模型名称。
        budget: 可选的共享调用预算；与 max_calls 二选一，提供 budget 时忽略 max_calls。
        max_calls: 未提供 budget 时创建的预算上限，默认 12。
        timeout_seconds: 单次 HTTP 请求超时（秒），必须大于 0。
        max_retries: 瞬态错误最大重试次数，默认 1，不能为负。
        transport: 可注入的 httpx 传输层（测试用 MockTransport）。
        client: 可注入的共享 httpx 客户端（运行级适配器复用同一客户端）。
        sleep: 重试等待函数（测试可注入假睡眠）。
        retry_backoff_seconds: 重试前等待秒数，默认 1.0。
        temperature: 采样温度，默认 0.2。
    """

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        *,
        budget: LLMCallBudget | None = None,
        max_calls: int = DEFAULT_LLM_MAX_CALLS,
        timeout_seconds: float = DEFAULT_LLM_TIMEOUT_SECONDS,
        max_retries: int = DEFAULT_LLM_MAX_RETRIES,
        transport: httpx.BaseTransport | None = None,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        retry_backoff_seconds: float = DEFAULT_LLM_RETRY_BACKOFF_SECONDS,
        temperature: float = DEFAULT_LLM_TEMPERATURE,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("LLM 请求超时必须大于 0")
        if max_retries < 0:
            raise ValueError("LLM 最大重试次数不能为负数")
        if retry_backoff_seconds < 0:
            raise ValueError("LLM 重试等待时间不能为负数")
        self._base_url = base_url.strip().rstrip("/")
        self._api_key = api_key.strip()
        self._model = model.strip()
        self._budget = budget if budget is not None else LLMCallBudget(max_calls)
        self._max_retries = max_retries
        self._timeout_seconds = timeout_seconds
        self._sleep = sleep
        self._retry_backoff_seconds = retry_backoff_seconds
        self._temperature = temperature
        if client is not None:
            self._client = client
            self._owns_client = False
        else:
            self._client = httpx.Client(timeout=timeout_seconds, transport=transport)
            self._owns_client = True

    @property
    def budget(self) -> LLMCallBudget:
        """当前使用的调用预算对象。"""
        return self._budget

    @property
    def calls_used(self) -> int:
        """本适配器已发起的 LLM 调用尝试次数。"""
        return self._budget.used

    @property
    def remaining_calls(self) -> int:
        """当前预算剩余可用次数。"""
        return self._budget.remaining

    def close(self) -> None:
        """关闭底层 HTTP 客户端；共享客户端（运行级适配器）不重复关闭。"""
        if self._owns_client:
            self._client.close()

    def new_run_adapter(self) -> OpenAICompatibleLLMAdapter:
        """创建共享 HTTP 客户端但拥有独立调用预算的运行级适配器实例。"""
        return OpenAICompatibleLLMAdapter(
            self._base_url,
            self._api_key,
            self._model,
            max_calls=self._budget.limit,
            timeout_seconds=self._timeout_seconds,
            max_retries=self._max_retries,
            sleep=self._sleep,
            retry_backoff_seconds=self._retry_backoff_seconds,
            temperature=self._temperature,
            client=self._client,
        )

    def chat(self, system_prompt: str, user_prompt: str) -> str:
        """调用一次 Chat Completions 并返回文本内容。

        Args:
            system_prompt: 系统提示词。
            user_prompt: 用户提示词。

        Returns:
            模型返回的文本内容（去除首尾空白）。

        Raises:
            LLMConfigurationError: base_url/api_key/model 配置缺失。
            LLMBudgetExceededError: 预算用尽（含重试需要但预算不足）。
            LLMRequestError: 请求超时、网络异常或非 2xx 状态码。
            LLMResponseError: 响应非 JSON、缺少 choices 或内容为空。
        """
        self._validate_configuration()
        url = f"{self._base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": self._temperature,
        }
        total_attempts = 1 + self._max_retries
        for attempt in range(total_attempts):
            # 每次 HTTP 尝试（含重试）都消耗预算
            self._budget.consume()
            error: LLMError | None = None
            try:
                response = self._client.post(url, json=payload, headers=headers)
            except httpx.TimeoutException as exc:
                error = LLMRequestError(f"LLM 请求超时（{type(exc).__name__}）")
            except httpx.RequestError as exc:
                error = LLMRequestError(f"LLM 网络请求失败（{type(exc).__name__}）")
            else:
                status = response.status_code
                if 200 <= status < 300:
                    try:
                        return self._extract_content(response)
                    except LLMResponseError as exc:
                        error = exc
                elif status in (408, 429) or status >= 500:
                    error = LLMRequestError(f"LLM 服务返回 HTTP {status}")
                else:
                    # 非瞬态 4xx（如 400/401/403/404）不重试
                    raise LLMRequestError(f"LLM 服务返回 HTTP {status}")

            if attempt + 1 >= total_attempts:
                raise error
            if self._budget.remaining <= 0:
                raise LLMBudgetExceededError(
                    f"LLM 调用预算已用尽（上限 {self._budget.limit} 次），无法重试"
                )
            self._sleep(self._retry_backoff_seconds)
        raise LLMRequestError("LLM 调用失败")  # pragma: no cover

    def _validate_configuration(self) -> None:
        """检查必要配置；缺失时抛出不含凭据值的配置错误。"""
        missing: list[str] = []
        if not self._base_url:
            missing.append("base_url")
        if not self._api_key:
            missing.append("api_key")
        if not self._model:
            missing.append("model")
        if missing:
            names = ", ".join(missing)
            raise LLMConfigurationError(
                f"LLM 配置缺失：{names}（请通过 LLM_BASE_URL/LLM_API_KEY/LLM_MODEL 配置）"
            )

    @staticmethod
    def _extract_content(response: httpx.Response) -> str:
        """从 Chat Completions 响应中提取 assistant 文本内容。"""
        try:
            data = response.json()
        except ValueError as exc:
            raise LLMResponseError("LLM 响应不是合法 JSON") from exc
        if not isinstance(data, dict):
            raise LLMResponseError("LLM 响应结构异常")
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise LLMResponseError("LLM 响应缺少 choices")
        first = choices[0]
        message = first.get("message") if isinstance(first, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise LLMResponseError("LLM 响应内容为空")
        return content.strip()
