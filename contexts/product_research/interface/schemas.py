"""选品调研接口层请求校验与响应序列化。

请求体使用 camelCase 兼容（当前字段均为单词或小写，额外字段禁止）；
响应把步骤 data 等嵌套键递归转换为 camelCase，枚举值保持小写原值。
"""

from __future__ import annotations

import math
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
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
    # 显式工具参数（可选）：白名单键 + 类型/范围校验，覆盖 LLM 推断的附加参数。
    additional_params: dict[str, Any] | None = Field(default=None, alias="additionalParams")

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

    @field_validator("additional_params", mode="before")
    @classmethod
    def _validate_additional_params(cls, value: object) -> object:
        """校验并规范化显式工具参数，未知键或非法值抛 ValueError（转 400）。"""
        return _normalize_additional_params(value)


_ADDITIONAL_PARAM_KEYS = frozenset(
    {
        "timeframe",
        "selling_price",
        "cost_price",
        "weight_lb",
        "storage_fee",
        "shipping_cost",
        "duty_rate",
        "commission_rate",
        "target_margin",
        "size_tier",
        "currency",
        "product_count",
        "keyword_count",
        "max_reviews",
        "asins",
        "category_name",
        "depth",
        "platform",
        "min_price",
        "max_price",
        "min_order_quantity",
        "supplier_count",
    }
)
_ADDITIONAL_NONNEGATIVE_DECIMALS = frozenset(
    {
        "selling_price",
        "cost_price",
        "weight_lb",
        "storage_fee",
        "shipping_cost",
        "min_price",
        "max_price",
    }
)
_ADDITIONAL_RATE_DECIMALS = frozenset({"duty_rate", "commission_rate", "target_margin"})
_ADDITIONAL_POSITIVE_INTS = frozenset(
    {
        "product_count",
        "keyword_count",
        "max_reviews",
        "depth",
        "min_order_quantity",
        "supplier_count",
    }
)
_SIZE_TIERS = frozenset({"small_standard", "large_standard", "oversize"})
_SUPPLIER_PLATFORMS = frozenset({"1688", "alibaba"})


def _normalize_additional_params(value: object) -> dict[str, Any] | None:
    """校验显式工具参数并返回规范化字典；None 原样返回。

    Args:
        value: 请求体 additionalParams 原始值。

    Returns:
        规范化后的参数字典（Decimal 保持精度、字符串去空白、枚举小写）。

    Raises:
        ValueError: 非对象、未知键、空值或类型/范围不合法。
    """
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("additionalParams 必须是对象")
    normalized: dict[str, Any] = {}
    for raw_key, raw_value in value.items():
        if not isinstance(raw_key, str) or raw_key not in _ADDITIONAL_PARAM_KEYS:
            raise ValueError(f"不支持的附加参数: {raw_key}")
        if raw_value is None:
            raise ValueError(f"参数 {raw_key} 不能为空")
        normalized[raw_key] = _normalize_additional_value(raw_key, raw_value)
    return normalized


def _normalize_additional_value(key: str, raw: object) -> Any:
    """按白名单规则校验并规范化单个附加参数值。"""
    if key == "timeframe":
        return _parse_required_str(key, raw, max_length=16)
    if key in _ADDITIONAL_NONNEGATIVE_DECIMALS:
        number = _parse_decimal(key, raw)
        if number < 0:
            raise ValueError(f"参数 {key} 不能为负数")
        return _decimal_to_float(key, number)
    if key in _ADDITIONAL_RATE_DECIMALS:
        number = _parse_decimal(key, raw)
        if number < 0 or number > 1:
            raise ValueError(f"参数 {key} 必须在 0 到 1 之间")
        return _decimal_to_float(key, number)
    if key in _ADDITIONAL_POSITIVE_INTS:
        return _parse_positive_int(key, raw)
    if key == "size_tier":
        text = _parse_required_str(key, raw, max_length=32).lower()
        if text not in _SIZE_TIERS:
            raise ValueError(f"参数 size_tier 非法: {raw}")
        return text
    if key == "currency":
        text = _parse_required_str(key, raw, max_length=8)
        return text.upper()
    if key == "asins":
        return _parse_asins(raw)
    if key == "category_name":
        return _parse_optional_str(key, raw, max_length=100)
    if key == "platform":
        text = _parse_required_str(key, raw, max_length=16).lower()
        if text not in _SUPPLIER_PLATFORMS:
            raise ValueError(f"参数 platform 非法: {raw}")
        return text
    raise ValueError(f"不支持的附加参数: {key}")


def _parse_required_str(key: str, raw: object, *, max_length: int) -> str:
    """校验非空字符串参数并返回去空白后的值。"""
    if not isinstance(raw, str):
        raise ValueError(f"参数 {key} 必须是字符串")
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError(f"参数 {key} 不能为空")
    if len(cleaned) > max_length:
        raise ValueError(f"参数 {key} 长度不能超过 {max_length}")
    return cleaned


def _parse_optional_str(key: str, raw: object, *, max_length: int) -> str:
    """校验允许空字符串的字符串参数。"""
    if not isinstance(raw, str):
        raise ValueError(f"参数 {key} 必须是字符串")
    cleaned = raw.strip()
    if len(cleaned) > max_length:
        raise ValueError(f"参数 {key} 长度不能超过 {max_length}")
    return cleaned


def _parse_decimal(key: str, raw: object) -> Decimal:
    """解析有限 Decimal；拒绝布尔值、非数值与非有限值。"""
    if isinstance(raw, bool) or raw is None:
        raise ValueError(f"参数 {key} 必须是数值")
    if isinstance(raw, float) and not math.isfinite(raw):
        raise ValueError(f"参数 {key} 必须是有限数值")
    if isinstance(raw, (int, float, Decimal)):
        text = str(raw)
    elif isinstance(raw, str):
        text = raw.strip()
    else:
        raise ValueError(f"参数 {key} 必须是数值")
    if not text:
        raise ValueError(f"参数 {key} 必须是数值")
    try:
        number = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"参数 {key} 必须是数值") from exc
    if not number.is_finite():
        raise ValueError(f"参数 {key} 必须是有限数值")
    return number


def _decimal_to_float(key: str, number: Decimal) -> float:
    """把已校验 Decimal 转为可 JSON 持久化的有限 float。"""
    converted = float(number)
    if not math.isfinite(converted):
        raise ValueError(f"参数 {key} 超出可表示范围")
    return converted


def _parse_positive_int(key: str, raw: object) -> int:
    """解析正整数；拒绝布尔、非整数与非正数。"""
    if isinstance(raw, bool):
        raise ValueError(f"参数 {key} 必须是正整数")
    if isinstance(raw, int):
        value = raw
    else:
        number = _parse_decimal(key, raw)
        if number != number.to_integral_value():
            raise ValueError(f"参数 {key} 必须是正整数")
        value = int(number)
    if value <= 0:
        raise ValueError(f"参数 {key} 必须是正整数")
    return value


def _parse_asins(raw: object) -> list[str]:
    """解析 ASIN 列表：非空字符串列表且 1~10 项。"""
    if not isinstance(raw, list):
        raise ValueError("参数 asins 必须是字符串列表")
    if not raw or len(raw) > 10:
        raise ValueError("参数 asins 需要 1 到 10 项")
    cleaned: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("参数 asins 每项必须是非空字符串")
        cleaned.append(item.strip())
    return cleaned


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
