"""利润与对账 HTTP 契约：请求只认公开字段，快照金额沿用应用层字符串或空值。"""

from calendar import monthrange
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel

from contexts.profit_recon.application.service import MAX_PAGE_SIZE

AnalysisKind = Literal["profit_bridge", "reconciliation", "sensitivity"]
SensitivityFactor = Literal["advertising", "refund", "cost"]


class EmptyAction(BaseModel):
    """解释和回刷无需参数，也不接受客户端传入操作者。"""

    model_config = ConfigDict(extra="forbid")


class ConfirmRequest(EmptyAction):
    """财务确认接受备注与可选的待确认假设键列表。"""

    note: str = ""
    confirmed_hypothesis_keys: list[str] | None = Field(
        default=None, alias="confirmedHypothesisKeys"
    )


class AnalysisQuery(BaseModel):
    """历史查询使用与 URL 一致的参数名。"""

    model_config = ConfigDict(extra="forbid")
    analysisType: AnalysisKind | None = None
    page: int = Field(default=1, ge=1)
    pageSize: int = Field(default=20, ge=1, le=MAX_PAGE_SIZE)


class AdjustmentRequest(BaseModel):
    """FR-053 单因素变动请求。"""

    model_config = ConfigDict(extra="forbid")
    factor: SensitivityFactor
    delta: Decimal

    @field_validator("delta")
    @classmethod
    def validate_delta(cls, value: Decimal) -> Decimal:
        """拒绝非有限数值。"""
        if not value.is_finite():
            raise ValueError("delta 必须为有限数值")
        return value


class AnalysisRequest(BaseModel):
    """首次分析的日期可成对省略；配置化跨度、SKU 数量由服务统一校验。"""

    model_config = ConfigDict(extra="forbid")
    analysis_type: AnalysisKind = Field(alias="analysisType")
    skus: list[str] = Field(min_length=1)
    start: date | None = None
    end: date | None = None
    adjustments: list[AdjustmentRequest] | None = None
    demo_data: bool | None = Field(default=None, alias="demoData")

    @model_validator(mode="after")
    def validate_period(self) -> Self:
        """检查日期组合与敏感性调整字段。

        Returns:
            合法的分析请求。
        Raises:
            ValueError: 日期不成对、区间倒置或非敏感性请求携带 adjustments。
        """
        if (self.start is None) != (self.end is None):
            raise ValueError("start 和 end 必须同时提供或同时省略")
        if self.start and self.end and self.start > self.end:
            raise ValueError("start 不能晚于 end")
        if self.adjustments is not None and self.analysis_type != "sensitivity":
            raise ValueError("adjustments 仅用于敏感性分析")
        return self

    def period(self, today: date, default_days: int) -> tuple[date, date]:
        """解析闭区间，仅首次分析使用，回刷沿用已保存参数。

        Args:
            today: 服务端当前日期。
            default_days: 配置的利润桥默认天数。
        Returns:
            含首尾两天的业务日期区间。
        """
        if self.start and self.end:
            return self.start, self.end
        if self.analysis_type in ("profit_bridge", "sensitivity"):
            return today - timedelta(days=default_days - 1), today
        last_day = monthrange(today.year, today.month)[1]
        return today.replace(day=1), today.replace(day=last_day)


class AnalysisResponse(BaseModel):
    """从领域快照读取公开字段；覆盖范围仅用于展示，不改写历史 JSON。"""

    model_config = ConfigDict(from_attributes=True, alias_generator=to_camel, populate_by_name=True)
    id: str
    analysis_type: AnalysisKind
    params: dict[str, Any]
    caliber_version: str
    business_date: date
    as_of_date: date
    version_no: int
    parent_id: str | None
    result: dict[str, Any]
    created_by: str
    created_at: datetime

    @model_validator(mode="after")
    def describe_coverage(self) -> Self:
        """标明逐单查应收的边界。

        Returns:
            附展示说明的对账快照，或原利润桥快照。
        """
        if self.analysis_type == "reconciliation":
            self.result["coverageNote"] = (
                "仅按查询所得订单号逐单核对应收，未覆盖订单集合之外的独立应收。"
            )
        return self


class HistoryResponse(BaseModel):
    """历史记录与详情使用相同的快照字段。"""

    model_config = ConfigDict(from_attributes=True, alias_generator=to_camel, populate_by_name=True)
    items: list[AnalysisResponse]
    total: int
    page: int
    page_size: int
