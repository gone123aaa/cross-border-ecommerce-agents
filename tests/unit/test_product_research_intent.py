"""选品调研意图识别与路由单元测试（离线，使用假 LLM）。"""

from collections.abc import Sequence

import pytest

from contexts.product_research.application.dto import ExecutionPath
from contexts.product_research.application.intent import recognize_intent
from contexts.product_research.application.orchestrator import execution_path_for
from contexts.product_research.domain.models import (
    DomainError,
    Intent,
    LLMBudgetExceededError,
    LLMError,
    Marketplace,
)
from contexts.product_research.infrastructure.fake_llm_adapter import FakeLLMAdapter

FULL_JSON = (
    '{"intent": "full_pipeline", "keyword": "宠物饮水机", '
    '"marketplace": "US", "additional_params": {}}'
)


def test_recognize_intent_parses_llm_json_and_records_single_call() -> None:
    """意图识别调用 1 次 LLM，解析 JSON 得到意图、关键词、站点与附加参数。"""
    llm = FakeLLMAdapter(
        [
            '{"intent": "profit", "keyword": "宠物饮水机", "marketplace": "uk", '
            '"additional_params": {"selling_price": "39.99", "cost_price": "10"}}'
        ]
    )
    result = recognize_intent(llm, "英国站宠物饮水机卖 39.99 成本 10 利润多少")

    assert result.intent_result.intent is Intent.PROFIT
    assert result.intent_result.keyword == "宠物饮水机"
    assert result.intent_result.marketplace is Marketplace.UK
    assert result.intent_result.additional_params == {
        "selling_price": "39.99",
        "cost_price": "10",
    }
    assert result.llm_calls == 1
    assert result.degraded is False
    assert result.message == ""
    assert len(llm.calls) == 1
    system_prompt, user_prompt = llm.calls[0]
    assert "JSON" in system_prompt
    assert "英国站宠物饮水机卖 39.99 成本 10 利润多少" in user_prompt


def test_recognize_intent_accepts_markdown_code_fence() -> None:
    """LLM 用 ```json 代码块包裹 JSON 时仍可解析。"""
    llm = FakeLLMAdapter([f"```json\n{FULL_JSON}\n```"])
    result = recognize_intent(llm, "美国站宠物饮水机完整调研")

    assert result.intent_result.intent is Intent.FULL_PIPELINE
    assert result.intent_result.keyword == "宠物饮水机"
    assert result.degraded is False


def test_recognize_intent_unknown_intent_defaults_qna_and_keyword_fallback() -> None:
    """未知意图归一化为 qna；未提取到关键词时回退用户原文。"""
    llm = FakeLLMAdapter(['{"intent": "something_else", "keyword": "", "marketplace": ""}'])
    result = recognize_intent(llm, "随便聊聊选品")

    assert result.intent_result.intent is Intent.QNA
    assert result.intent_result.keyword == "随便聊聊选品"
    assert result.intent_result.marketplace is Marketplace.US
    assert result.degraded is False


def test_recognize_intent_invalid_json_degrades_to_qna() -> None:
    """LLM 返回非 JSON 时降级为 qna，保留原文关键词与 US 站点并说明原因。"""
    llm = FakeLLMAdapter(["这不是 JSON"])
    result = recognize_intent(llm, "亚马逊 ASIN 和 SKU 有什么区别")

    assert result.intent_result.intent is Intent.QNA
    assert result.intent_result.keyword == "亚马逊 ASIN 和 SKU 有什么区别"
    assert result.intent_result.marketplace is Marketplace.US
    assert result.llm_calls == 1
    assert result.degraded is True
    assert "意图识别" in result.message


def test_recognize_intent_llm_error_degrades_to_qna() -> None:
    """LLM 调用失败时降级为 qna，不抛出异常，说明中不泄露敏感信息。"""
    llm = FakeLLMAdapter([LLMError("LLM 服务暂时不可用")])
    result = recognize_intent(llm, "宠物饮水机趋势如何")

    assert result.intent_result.intent is Intent.QNA
    assert result.intent_result.keyword == "宠物饮水机趋势如何"
    assert result.degraded is True
    assert "LLM 服务暂时不可用" in result.message
    assert result.llm_calls == 1


def test_recognize_intent_budget_exceeded_propagates() -> None:
    """预算用尽异常不在意图识别内吞掉，交由编排层终止并标注原因。"""
    llm = FakeLLMAdapter([LLMBudgetExceededError("LLM 调用预算已用尽")])
    with pytest.raises(LLMBudgetExceededError):
        recognize_intent(llm, "宠物饮水机")


def test_recognize_intent_invalid_marketplace_falls_back_us_with_note() -> None:
    """LLM 返回不支持站点时回退 US 并给出说明，其余字段仍生效。"""
    llm = FakeLLMAdapter(
        ['{"intent": "trend", "keyword": "宠物饮水机", "marketplace": "FR"}']
    )
    result = recognize_intent(llm, "法国站宠物饮水机趋势")

    assert result.intent_result.intent is Intent.TREND
    assert result.intent_result.marketplace is Marketplace.US
    assert result.degraded is True
    assert "FR" in result.message


def test_recognize_intent_explicit_marketplace_overrides_llm() -> None:
    """调用方显式指定的站点优先于 LLM 输出。"""
    llm = FakeLLMAdapter([FULL_JSON])
    result = recognize_intent(llm, "宠物饮水机完整调研", marketplace="de")

    assert result.intent_result.marketplace is Marketplace.DE


def test_recognize_intent_explicit_marketplace_validated() -> None:
    """调用方传入非法站点时抛 DomainError。"""
    llm = FakeLLMAdapter([FULL_JSON])
    with pytest.raises(DomainError):
        recognize_intent(llm, "宠物饮水机", marketplace="XX")
    assert llm.calls == []


def test_recognize_intent_rejects_empty_query_without_llm_call() -> None:
    """空输入直接抛 DomainError，不消耗 LLM 调用。"""
    llm = FakeLLMAdapter([FULL_JSON])
    with pytest.raises(DomainError):
        recognize_intent(llm, "   ")
    assert llm.calls == []


def test_recognize_intent_non_dict_json_degrades() -> None:
    """JSON 是数组等非对象时按无效响应降级为 qna。"""
    llm = FakeLLMAdapter(["[1, 2, 3]"])
    result = recognize_intent(llm, "宠物饮水机")
    assert result.intent_result.intent is Intent.QNA
    assert result.degraded is True


def test_execution_path_for_all_intents() -> None:
    """路由映射：完整调研→Pipeline，qna→问答，其余单工具意图→单步。"""
    assert execution_path_for(Intent.FULL_PIPELINE) is ExecutionPath.PIPELINE
    assert execution_path_for(Intent.QNA) is ExecutionPath.QNA
    single_intents: Sequence[Intent] = (
        Intent.MARKET_OVERVIEW,
        Intent.TREND,
        Intent.CATEGORY,
        Intent.COMPETITOR,
        Intent.REVIEW,
        Intent.KEYWORD,
        Intent.PROFIT,
        Intent.SUPPLIER,
        Intent.SCORE,
    )
    for intent in single_intents:
        assert execution_path_for(intent) is ExecutionPath.SINGLE_STEP
