"""选品调研意图识别服务。

调用 1 次 LLM 识别意图并解析 JSON，交给领域规则归一化；
无法解析、站点不支持或 LLM 异常时降级为通用问答，预算超限异常向上抛出。
"""

from __future__ import annotations

import json
from typing import Any

from contexts.product_research.application.dto import IntentRecognition
from contexts.product_research.application.prompts import INTENT_SYSTEM_PROMPT
from contexts.product_research.domain.models import (
    DomainError,
    Intent,
    LLMBudgetExceededError,
    LLMError,
    Marketplace,
)
from contexts.product_research.domain.ports import LLMPort
from contexts.product_research.domain.rules import build_intent_result


def recognize_intent(
    llm: LLMPort,
    query: str,
    *,
    marketplace: str | Marketplace | None = None,
) -> IntentRecognition:
    """识别用户查询的调研意图。

    Args:
        llm: LLM 端口实现。
        query: 用户原始输入，不能为空。
        marketplace: 调用方显式指定的站点；提供时优先于 LLM 输出。

    Returns:
        IntentRecognition，包含意图结果、调用次数与降级信息。

    Raises:
        DomainError: 输入为空或显式指定的站点不受支持（不调用 LLM）。
        LLMBudgetExceededError: LLM 调用预算已用尽，交由编排层终止流程。
    """
    # 先校验输入与显式站点，避免无效请求消耗 LLM 调用
    validated = build_intent_result(query, Intent.QNA, query, marketplace)
    cleaned_query = validated.query
    resolved_explicit = validated.marketplace if marketplace is not None else None

    user_prompt = f"用户输入：{cleaned_query}"
    if resolved_explicit is not None:
        user_prompt += f"\n已指定站点：{resolved_explicit.value}"

    try:
        raw_response = llm.chat(INTENT_SYSTEM_PROMPT, user_prompt)
    except LLMBudgetExceededError:
        raise
    except LLMError as exc:
        result = build_intent_result(cleaned_query, Intent.QNA, cleaned_query, resolved_explicit)
        return IntentRecognition(
            intent_result=result,
            llm_calls=1,
            degraded=True,
            message=f"意图识别调用失败，已降级为通用问答：{exc}",
        )

    payload = _extract_json_object(raw_response)
    if payload is None:
        result = build_intent_result(cleaned_query, Intent.QNA, cleaned_query, resolved_explicit)
        return IntentRecognition(
            intent_result=result,
            llm_calls=1,
            degraded=True,
            message="意图识别结果无法解析，已降级为通用问答",
        )

    intent_raw = payload.get("intent") if isinstance(payload.get("intent"), str) else ""
    keyword_raw = payload.get("keyword") if isinstance(payload.get("keyword"), str) else ""
    params_raw = payload.get("additional_params")
    params = params_raw if isinstance(params_raw, dict) else {}

    if resolved_explicit is not None:
        result = build_intent_result(
            cleaned_query, intent_raw, keyword_raw, resolved_explicit, params
        )
        return IntentRecognition(intent_result=result, llm_calls=1)

    llm_marketplace = payload.get("marketplace")
    try:
        result = build_intent_result(
            cleaned_query, intent_raw, keyword_raw, llm_marketplace, params
        )
        return IntentRecognition(intent_result=result, llm_calls=1)
    except DomainError:
        # LLM 返回了不支持的站点：忽略该字段回退默认站点，其余结果保留
        result = build_intent_result(cleaned_query, intent_raw, keyword_raw, None, params)
        return IntentRecognition(
            intent_result=result,
            llm_calls=1,
            degraded=True,
            message=f"站点 {llm_marketplace} 暂不支持，已回退默认站点 US",
        )


def _extract_json_object(raw_response: str) -> dict[str, Any] | None:
    """从 LLM 响应中提取 JSON 对象，兼容代码块包裹与前后说明文字。"""
    if not isinstance(raw_response, str):
        return None
    text = raw_response.strip()
    if not text:
        return None
    candidates = [text]
    # 去掉 ```json ... ``` 代码块围栏后的内容
    if text.startswith("```"):
        lines = [line for line in text.splitlines() if not line.strip().startswith("```")]
        candidates.append("\n".join(lines).strip())
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except (ValueError, TypeError):
            continue
        if isinstance(parsed, dict):
            return parsed
    return None
