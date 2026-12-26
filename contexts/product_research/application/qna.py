"""选品调研通用问答服务。

调用 1 次 LLM 回答通用选品咨询问题，回复语言默认中文（可通过 language 显式指定）；
LLM 失败、输出无法解析或预算不足时降级为确定性说明文本。
"""

from __future__ import annotations

from contexts.product_research.application.dto import QnaResult
from contexts.product_research.application.prompts import QNA_SYSTEM_PROMPT
from contexts.product_research.application.report import resolve_report_language
from contexts.product_research.domain.models import (
    IntentResult,
    LLMBudgetExceededError,
    LLMError,
)
from contexts.product_research.domain.ports import LLMPort

# 视为「英文输出」的显式语言取值（其余取值按中文降级说明处理）
_ENGLISH_LANGUAGE_VALUES = {"英文", "english", "en", "en-us", "en-gb"}


def answer_question(
    llm: LLMPort,
    intent_result: IntentResult,
    *,
    language: str | None = None,
    remaining_llm_calls: int | None = None,
) -> QnaResult:
    """回答通用选品咨询问题。

    Args:
        llm: LLM 端口实现。
        intent_result: 意图识别结果（提供用户问题与原始输入）。
        language: 回复语言；未提供时默认中文。
        remaining_llm_calls: 共享预算剩余调用次数；为 0 时跳过 LLM 直接降级。

    Returns:
        QnaResult，包含回答文本、调用次数、是否降级与降级说明。
    """
    resolved_language = resolve_report_language(intent_result, language)
    if remaining_llm_calls is not None and remaining_llm_calls <= 0:
        reason = "LLM 调用预算已用尽，无法调用 LLM 回答该问题"
        return _degraded_result(
            intent_result, reason, llm_calls=0, language=resolved_language
        )

    user_prompt = (
        f"用户问题：{intent_result.query}\n"
        f"回复语言：{resolved_language}\n"
        "请直接回答问题。"
    )
    try:
        raw_answer = llm.chat(QNA_SYSTEM_PROMPT, user_prompt)
    except LLMBudgetExceededError as exc:
        reason = f"LLM 调用预算已用尽，通用问答已降级：{exc}"
        return _degraded_result(
            intent_result, reason, llm_calls=1, language=resolved_language
        )
    except LLMError as exc:
        reason = f"通用问答调用失败，已降级为说明文本：{exc}"
        return _degraded_result(
            intent_result, reason, llm_calls=1, language=resolved_language
        )

    if not isinstance(raw_answer, str) or not raw_answer.strip():
        reason = "通用问答结果无法解析（响应为空），已降级为说明文本"
        return _degraded_result(
            intent_result, reason, llm_calls=1, language=resolved_language
        )

    return QnaResult(
        intent_result=intent_result,
        answer=raw_answer.strip(),
        llm_calls=1,
        degraded=False,
        message="",
    )


def _degraded_result(
    intent_result: IntentResult,
    reason: str,
    *,
    llm_calls: int,
    language: str,
) -> QnaResult:
    """构造问答降级结果：按输出语言给出确定性说明而非编造回答。"""
    answer = (
        f"当前无法通过 LLM 完成通用问答（{reason}）。"
        "请稍后重试，或改为发起明确品类的完整选品调研。"
    )
    if language.strip().lower() in _ENGLISH_LANGUAGE_VALUES:
        answer = (
            "The general Q&A service is temporarily unavailable. "
            "Please try again later or start a full product research for a specific keyword."
        )
    return QnaResult(
        intent_result=intent_result,
        answer=answer,
        llm_calls=llm_calls,
        degraded=True,
        message=reason,
    )
