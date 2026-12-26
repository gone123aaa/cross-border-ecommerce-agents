"""选品调研接口层请求校验与响应序列化。

请求体使用 camelCase 兼容（当前字段均为单词或小写，额外字段禁止）；
响应把步骤 data 等嵌套键递归转换为 camelCase，枚举值保持小写原值。
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from contexts.product_research.domain.models import (
    IntentResult,
    Marketplace,
    ResearchCacheStats,
    ResearchRunRecord,
    ResearchRunSummaryRecord,
    ResearchStepRecord,
)


class ResearchRunCreateRequest(BaseModel):
    """发起选品调研请求体。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    query: str = Field(min_length=1, max_length=1000)
    marketplace: Marketplace | None = None
    language: str | None = Field(default=None, max_length=16)
    # 强制刷新跳过缓存并覆盖写入；仅 planner 可用，由路由层校验 manage_cache 权限。
    force_refresh: bool = Field(default=False, alias="forceRefresh")
    # 数据源选择（缺省用服务端配置，默认 scraper 保持既有行为）。
    data_source: Literal["auto", "okdata", "scraper"] | None = Field(
        default=None, alias="dataSource"
    )
    # 可选分析维度子集；缺省执行全部核心步骤（利润/评分/报告始终执行）。
    steps: (
        list[
            Literal[
                "market_overview",
                "trend",
                "category",
                "competitor",
                "review",
                "keyword",
                "supplier",
            ]
        ]
        | None
    ) = None
    # 海外补充数据源（仅在选择 market_overview 时生效）。
    overseas_sources: list[Literal["walmart", "ebay", "tiktok_shop"]] | None = Field(
        default=None, alias="overseasSources"
    )

    @field_validator("query", mode="before")
    @classmethod
    def _strip_query(cls, value: object) -> object:
        """先去除 query 首尾空白，再执行长度校验。"""
        if isinstance(value, str):
            return value.strip()
        return value

    @field_validator("language", mode="before")
    @classmethod
    def _normalize_language(cls, value: object) -> object:
        """去除 language 首尾空白，空白字符串归一为 None。"""
        if isinstance(value, str):
            stripped = value.strip()
            return stripped or None
        return value


def _camel_key(key: str) -> str:
    """把 snake_case 键名转换为 camelCase；无下划线时原样返回。"""
    if "_" not in key:
        return key
    parts = key.split("_")
    return parts[0] + "".join(
        part[:1].upper() + part[1:] for part in parts[1:] if part
    )


def _camelize(value: Any) -> Any:
    """递归转换 dict/list 中的键名为 camelCase，并转换枚举/Decimal/日期值。"""
    if isinstance(value, dict):
        return {_camel_key(str(key)): _camelize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_camelize(item) for item in value]
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def _iso(value: datetime | None) -> str | None:
    """把时间转为 UTC ISO 字符串；naive 时间按 UTC 解释。"""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat()


def serialize_intent_result(intent_result: IntentResult) -> dict[str, Any]:
    """序列化意图识别结果。

    Args:
        intent_result: 领域意图结果。

    Returns:
        含 query/intent/keyword/marketplace/additionalParams 的字典。
    """
    return {
        "query": intent_result.query,
        "intent": intent_result.intent.value,
        "keyword": intent_result.keyword,
        "marketplace": intent_result.marketplace.value,
        "additionalParams": _camelize(dict(intent_result.additional_params)),
    }


def serialize_step(step: ResearchStepRecord) -> dict[str, Any]:
    """序列化单个步骤快照，嵌套 data 递归转 camelCase。

    Args:
        step: 步骤记录。

    Returns:
        含 step/status/source/confidence/message/llmCalls/data 的字典。
    """
    return {
        "step": step.step.value,
        "status": step.status.value,
        "source": step.source.value,
        "confidence": step.confidence.value if step.confidence is not None else None,
        "message": step.message,
        "llmCalls": step.llm_calls,
        "data": _camelize(step.data),
    }


def serialize_run_summary(record: ResearchRunSummaryRecord) -> dict[str, Any]:
    """序列化运行列表摘要。

    Args:
        record: 运行摘要记录。

    Returns:
        列表项字典。
    """
    return {
        "runId": record.run_id,
        "query": record.query,
        "keyword": record.keyword,
        "intent": record.intent.value,
        "marketplace": record.marketplace.value,
        "status": record.status.value,
        "stopReason": record.stop_reason.value if record.stop_reason is not None else None,
        "path": record.path.value,
        "createdBy": record.created_by,
        "createdAt": _iso(record.created_at),
        "updatedAt": _iso(record.updated_at),
        "cached": record.cached,
    }


def serialize_run_detail(record: ResearchRunRecord) -> dict[str, Any]:
    """序列化运行详情，包含摘要字段、意图结果、步骤、报告与问答。

    Args:
        record: 完整运行记录。

    Returns:
        详情字典。
    """
    summary = {
        "runId": record.run_id,
        "query": record.intent_result.query,
        "keyword": record.intent_result.keyword,
        "intent": record.intent_result.intent.value,
        "marketplace": record.intent_result.marketplace.value,
        "status": record.status.value,
        "stopReason": record.stop_reason.value if record.stop_reason is not None else None,
        "path": record.path.value,
        "createdBy": record.created_by,
        "createdAt": _iso(record.created_at),
        "updatedAt": _iso(record.updated_at),
        "cached": record.cached,
    }
    return {
        **summary,
        "intentResult": serialize_intent_result(record.intent_result),
        "steps": [serialize_step(step) for step in record.steps],
        "report": record.report,
        "answer": record.answer,
        "message": record.message,
        "llmCalls": record.llm_calls,
    }


def serialize_run_page(
    items: list[ResearchRunSummaryRecord],
    *,
    total: int,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    """序列化分页响应体。

    Args:
        items: 当前页摘要记录。
        total: 总条数。
        page: 当前页码。
        page_size: 每页数量。

    Returns:
        {items, total, page, pageSize} 字典。
    """
    return {
        "items": [serialize_run_summary(item) for item in items],
        "total": total,
        "page": page,
        "pageSize": page_size,
    }


def serialize_cache_stats(stats: ResearchCacheStats) -> dict[str, Any]:
    """序列化内存缓存统计为 camelCase 响应。

    Args:
        stats: 缓存统计视图。

    Returns:
        含 entries/hits/misses/ttlHours 的字典。
    """
    return {
        "entries": stats.entries,
        "hits": stats.hits,
        "misses": stats.misses,
        "ttlHours": stats.ttl_hours,
    }
