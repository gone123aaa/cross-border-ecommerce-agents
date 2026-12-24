"""选品调研 LLM 测试替身。

按顺序返回预置响应或抛出预置异常，并记录每次调用的提示词；
只用于离线测试，不发起任何网络请求。
"""

from __future__ import annotations

from collections.abc import Sequence

from contexts.product_research.infrastructure.llm_adapter import LLMError


class FakeLLMAdapter:
    """内存假 LLM：结构上满足 LLMPort。"""

    def __init__(
        self,
        responses: Sequence[str | Exception] = (),
        *,
        default_response: str | None = None,
    ) -> None:
        """初始化假 LLM。

        Args:
            responses: 依次返回的文本或抛出的异常（元素为 Exception 时抛出）。
            default_response: 队列耗尽后的默认响应；为 None 时抛 LLMError。
        """
        self._responses = list(responses)
        self._default_response = default_response
        self.calls: list[tuple[str, str]] = []

    def chat(self, system_prompt: str, user_prompt: str) -> str:
        """记录调用并返回下一个预置响应或抛出预置异常。"""
        self.calls.append((system_prompt, user_prompt))
        if self._responses:
            item = self._responses.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        if self._default_response is not None:
            return self._default_response
        raise LLMError("假 LLM 响应队列已耗尽")
