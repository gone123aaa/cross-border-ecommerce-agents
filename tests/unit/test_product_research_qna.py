"""选品调研通用问答单元测试（离线，使用假 LLM）。"""

from contexts.product_research.application.dto import QnaResult
from contexts.product_research.application.prompts import QNA_SYSTEM_PROMPT
from contexts.product_research.application.qna import answer_question
from contexts.product_research.domain.models import (
    Intent,
    IntentResult,
    LLMBudgetExceededError,
    LLMError,
)
from contexts.product_research.domain.rules import build_intent_result
from contexts.product_research.infrastructure.fake_llm_adapter import FakeLLMAdapter


def _intent(query: str = "亚马逊 ASIN 和 SKU 有什么区别") -> IntentResult:
    return build_intent_result(query, Intent.QNA, query)


def test_answer_question_calls_llm_once_with_question_and_language() -> None:
    """通用问答调用 1 次 LLM，提示词包含用户问题与检测到的回复语言。"""
    llm = FakeLLMAdapter(["  ASIN 是商品唯一标识，SKU 是卖家库存编码。  "])
    result = answer_question(llm, _intent())

    assert isinstance(result, QnaResult)
    assert result.answer == "ASIN 是商品唯一标识，SKU 是卖家库存编码。"
    assert result.llm_calls == 1
    assert result.degraded is False
    assert result.message == ""
    assert len(llm.calls) == 1
    system_prompt, user_prompt = llm.calls[0]
    assert system_prompt == QNA_SYSTEM_PROMPT
    assert "选品" in system_prompt
    assert "亚马逊 ASIN 和 SKU 有什么区别" in user_prompt
    assert "回复语言：中文" in user_prompt


def test_answer_question_defaults_to_chinese_with_explicit_override() -> None:
    """默认回复语言为中文（不随输入语言切换）；显式指定 language 时优先使用显式值。"""
    english_llm = FakeLLMAdapter(["ASIN 是商品唯一标识。"])
    english_result = answer_question(
        english_llm, _intent("What is the difference between ASIN and SKU?")
    )
    assert english_result.degraded is False
    assert "回复语言：中文" in english_llm.calls[0][1]

    japanese_llm = FakeLLMAdapter(["回答です。"])
    japanese_result = answer_question(
        japanese_llm, _intent(), language="日本語"
    )
    assert japanese_result.answer == "回答です。"
    assert "回复语言：日本語" in japanese_llm.calls[0][1]


def test_answer_question_degraded_message_defaults_to_chinese() -> None:
    """降级说明默认中文；显式指定英文时返回英文说明。"""
    default_llm = FakeLLMAdapter([LLMError("LLM 服务不可用")])
    default_result = answer_question(
        default_llm, _intent("What is the difference between ASIN and SKU?")
    )
    assert default_result.degraded is True
    assert "无法" in default_result.answer

    english_llm = FakeLLMAdapter([LLMError("LLM unavailable")])
    english_result = answer_question(
        english_llm,
        _intent("What is the difference between ASIN and SKU?"),
        language="英文",
    )
    assert english_result.degraded is True
    assert "temporarily unavailable" in english_result.answer


def test_answer_question_llm_error_degrades_to_explanation() -> None:
    """LLM 调用失败时降级为确定性说明，保留原因且不抛出异常。"""
    llm = FakeLLMAdapter([LLMError("LLM 服务不可用")])
    result = answer_question(llm, _intent())

    assert result.degraded is True
    assert result.llm_calls == 1
    assert "通用问答" in result.message
    assert "LLM 服务不可用" in result.message
    assert result.answer.strip() != ""
    assert "无法" in result.answer


def test_answer_question_invalid_output_degrades() -> None:
    """LLM 返回空白或非字符串时按无法解析降级。"""
    for response in ("   ", b"bytes"):
        llm = FakeLLMAdapter([response])  # type: ignore[list-item]
        result = answer_question(llm, _intent())

        assert result.degraded is True
        assert result.llm_calls == 1
        assert "无法解析" in result.message
        assert result.answer.strip() != ""


def test_answer_question_budget_exceeded_error_degrades_without_raising() -> None:
    """LLM 抛出预算超限异常时降级为说明文本，不向上抛出。"""
    llm = FakeLLMAdapter([LLMBudgetExceededError("LLM 调用预算已用尽")])
    result = answer_question(llm, _intent())

    assert result.degraded is True
    assert result.llm_calls == 1
    assert "预算" in result.message
    assert result.answer.strip() != ""


def test_answer_question_skips_llm_when_remaining_budget_zero() -> None:
    """共享预算剩余为 0 时不调用 LLM，直接降级并计入 0 次调用。"""
    llm = FakeLLMAdapter(["不应被调用"])
    result = answer_question(llm, _intent(), remaining_llm_calls=0)

    assert llm.calls == []
    assert result.degraded is True
    assert result.llm_calls == 0
    assert "预算" in result.message
    assert result.answer.strip() != ""
