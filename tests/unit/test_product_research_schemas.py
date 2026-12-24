"""选品调研接口层请求校验与响应序列化单元测试（离线）。"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from contexts.product_research.application.dto import ExecutionPath
from contexts.product_research.application.service import (
    ResearchRunRecord,
    ResearchRunSummaryRecord,
    ResearchStepRecord,
)
from contexts.product_research.domain.models import (
    Confidence,
    DataSource,
    Intent,
    IntentResult,
    Marketplace,
    PipelineStep,
    RunStatus,
    StepStatus,
    StopReason,
    TrendDirection,
)
from contexts.product_research.interface.schemas import (
    ResearchRunCreateRequest,
    serialize_intent_result,
    serialize_run_detail,
    serialize_run_page,
    serialize_run_summary,
    serialize_step,
)

NOW = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)


def _intent_result() -> IntentResult:
    return IntentResult(
        query="美国站调研",
        intent=Intent.FULL_PIPELINE,
        keyword="宠物饮水机",
        marketplace=Marketplace.US,
        additional_params={
            "selling_price": Decimal("29.99"),
            "nested_info": {"some_key": [{"deep_key": 1}]},
        },
    )


def _step(*, confidence: Confidence | None = Confidence.HIGH) -> ResearchStepRecord:
    return ResearchStepRecord(
        step=PipelineStep.TREND,
        status=StepStatus.COMPLETED,
        source=DataSource.LIVE,
        confidence=confidence,
        message="趋势上升",
        data={
            "trend_data": [{"date": "2025-01", "value": 10.5}],
            "peak_months": ["2025-06"],
            "price_stats": {"std_dev": Decimal("1.50")},
            "direction": TrendDirection.UP,
        },
        llm_calls=1,
    )


def _run_record() -> ResearchRunRecord:
    return ResearchRunRecord(
        run_id="run-1",
        intent_result=_intent_result(),
        path=ExecutionPath.PIPELINE,
        status=RunStatus.STOPPED,
        stop_reason=StopReason.PROFIT_BELOW_TARGET,
        steps=(_step(),),
        report="# 报告",
        answer="",
        llm_calls=3,
        message="利润率低于目标",
        language="zh-CN",
        created_by="planner",
        created_at=NOW,
        updated_at=NOW,
    )


def test_request_trims_query_and_blank_language() -> None:
    """query 去首尾空白后校验长度，空白 language 归一为 None。"""
    request = ResearchRunCreateRequest(
        query="  宠物饮水机调研  ", marketplace="JP", language="  zh-CN  "
    )
    assert request.query == "宠物饮水机调研"
    assert request.marketplace is Marketplace.JP
    assert request.language == "zh-CN"

    blank_language = ResearchRunCreateRequest(query="q", language="   ")
    assert blank_language.language is None


def test_request_accepts_trimmed_max_length_and_boundary_marketplace() -> None:
    """trim 后长度恰为 1000 可接受；站点枚举按契约值接收。"""
    request = ResearchRunCreateRequest(
        query=" " + "a" * 1000 + " ", marketplace="UK"
    )
    assert request.query == "a" * 1000
    assert request.marketplace is Marketplace.UK


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"query": ""},
        {"query": "   "},
        {"query": "a" * 1001},
        {"query": 123},
        {"query": "q", "marketplace": "FR"},
        {"query": "q", "marketplace": "us"},
        {"query": "q", "language": "x" * 17},
        {"query": "q", "extra_field": 1},
    ],
)
def test_request_rejects_invalid_payload(payload: dict) -> None:
    """缺字段、空白、超长、非法站点/语言与额外字段均校验失败。"""
    with pytest.raises(ValidationError):
        ResearchRunCreateRequest(**payload)


def test_serialize_intent_result_recurses_additional_params() -> None:
    """意图结果的附加参数递归转 camelCase，Decimal 转浮点数。"""
    data = serialize_intent_result(_intent_result())
    assert data == {
        "query": "美国站调研",
        "intent": "full_pipeline",
        "keyword": "宠物饮水机",
        "marketplace": "US",
        "additionalParams": {
            "sellingPrice": 29.99,
            "nestedInfo": {"someKey": [{"deepKey": 1}]},
        },
    }


def test_serialize_step_camelizes_nested_data_and_keeps_enum_values() -> None:
    """步骤 data 的嵌套键递归转 camelCase，枚举值保持小写原值。"""
    data = serialize_step(_step())
    assert set(data) == {
        "step",
        "status",
        "source",
        "confidence",
        "message",
        "llmCalls",
        "data",
    }
    assert data["step"] == "trend"
    assert data["status"] == "completed"
    assert data["source"] == "live"
    assert data["confidence"] == "high"
    assert data["message"] == "趋势上升"
    assert data["llmCalls"] == 1
    assert data["data"] == {
        "trendData": [{"date": "2025-01", "value": 10.5}],
        "peakMonths": ["2025-06"],
        "priceStats": {"stdDev": 1.5},
        "direction": "up",
    }
    assert "trend_data" not in data["data"]
    assert "std_dev" not in data["data"]["priceStats"]


def test_serialize_step_preserves_none_confidence() -> None:
    """步骤置信度为空时序列化为 None。"""
    data = serialize_step(_step(confidence=None))
    assert data["confidence"] is None


def test_serialize_run_summary_fields_and_naive_utc_time() -> None:
    """摘要字段固定，naive 时间按 UTC 输出 ISO 字符串。"""
    summary = ResearchRunSummaryRecord(
        run_id="run-1",
        query="美国站调研",
        keyword="宠物饮水机",
        intent=Intent.FULL_PIPELINE,
        marketplace=Marketplace.US,
        status=RunStatus.STOPPED,
        stop_reason=StopReason.TREND_DOWN,
        path=ExecutionPath.PIPELINE,
        created_by="planner",
        created_at=datetime(2026, 12, 24, 8, 0),
        updated_at=datetime(2026, 12, 24, 9, 30),
    )
    data = serialize_run_summary(summary)
    assert set(data) == {
        "runId",
        "query",
        "keyword",
        "intent",
        "marketplace",
        "status",
        "stopReason",
        "path",
        "createdBy",
        "createdAt",
        "updatedAt",
        "cached",
    }
    assert data["runId"] == "run-1"
    assert data["intent"] == "full_pipeline"
    assert data["marketplace"] == "US"
    assert data["status"] == "stopped"
    assert data["stopReason"] == "trend_down"
    assert data["path"] == "pipeline"
    assert data["createdBy"] == "planner"
    assert data["createdAt"] == "2026-12-24T08:00:00+00:00"
    assert data["updatedAt"] == "2026-12-24T09:30:00+00:00"


def test_serialize_run_detail_has_expected_keys_and_content() -> None:
    """详情包含 18 个顶层字段，含意图结果、步骤、报告、问答、调用次数与 cached。"""
    data = serialize_run_detail(_run_record())
    assert set(data) == {
        "runId",
        "query",
        "keyword",
        "intent",
        "marketplace",
        "status",
        "stopReason",
        "path",
        "createdBy",
        "createdAt",
        "updatedAt",
        "cached",
        "intentResult",
        "steps",
        "report",
        "answer",
        "message",
        "llmCalls",
    }
    assert data["cached"] is False
    assert data["runId"] == "run-1"
    assert data["status"] == "stopped"
    assert data["stopReason"] == "profit_below_target"
    assert data["intentResult"]["additionalParams"]["sellingPrice"] == 29.99
    assert len(data["steps"]) == 1
    assert data["steps"][0]["data"]["trendData"][0]["value"] == 10.5
    assert data["report"] == "# 报告"
    assert data["answer"] == ""
    assert data["message"] == "利润率低于目标"
    assert data["llmCalls"] == 3


def test_serialize_run_page_wraps_items_and_pagination() -> None:
    """分页响应使用 items/total/page/pageSize 四个字段。"""
    summary = ResearchRunSummaryRecord(
        run_id="run-1",
        query="q",
        keyword="k",
        intent=Intent.QNA,
        marketplace=Marketplace.US,
        status=RunStatus.COMPLETED,
        stop_reason=None,
        path=ExecutionPath.QNA,
        created_by="buyer",
        created_at=NOW,
        updated_at=NOW,
    )
    data = serialize_run_page([summary], total=5, page=2, page_size=2)
    assert set(data) == {"items", "total", "page", "pageSize"}
    assert data["total"] == 5
    assert data["page"] == 2
    assert data["pageSize"] == 2
    assert [item["runId"] for item in data["items"]] == ["run-1"]
    assert data["items"][0]["stopReason"] is None


def test_request_accepts_force_refresh_and_rejects_unknown_fields() -> None:
    """请求体支持 forceRefresh（camelCase），默认 False，未知字段仍拒绝。"""
    default = ResearchRunCreateRequest(query="宠物饮水机")
    assert default.force_refresh is False

    forced = ResearchRunCreateRequest.model_validate(
        {"query": "宠物饮水机", "forceRefresh": True}
    )
    assert forced.force_refresh is True

    with pytest.raises(ValidationError):
        ResearchRunCreateRequest.model_validate(
            {"query": "宠物饮水机", "force_refresh": True, "unexpected": 1}
        )


def test_serialize_run_maps_cached_flag_in_summary_and_detail() -> None:
    """cached 标记在列表摘要与详情中均序列化为 camelCase 的 cached 字段。"""
    from dataclasses import replace

    record = replace(_run_record(), cached=True)
    detail = serialize_run_detail(record)
    assert detail["cached"] is True

    summary = ResearchRunSummaryRecord(
        run_id="run-1",
        query="q",
        keyword="k",
        intent=Intent.FULL_PIPELINE,
        marketplace=Marketplace.US,
        status=RunStatus.COMPLETED,
        stop_reason=None,
        path=ExecutionPath.PIPELINE,
        created_by="planner",
        created_at=NOW,
        updated_at=NOW,
        cached=True,
    )
    assert serialize_run_summary(summary)["cached"] is True
