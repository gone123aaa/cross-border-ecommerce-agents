"""模块五接口请求模型（camelCase，拒绝未知字段）与请求到领域对象的转换。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from contexts.cs_operations.domain.models import (
    AfterSalesFacts,
    AfterSalesSourceFact,
    ComplianceMaterial,
)


class ReturnRateRequest(BaseModel):
    """POST /returns/rate 请求体（FR-076）。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    returned_qty: int = Field(alias="returnedQty", ge=0)
    fulfilled_qty: int | None = Field(default=None, alias="fulfilledQty", ge=0)
    sku: str = ""
    style: str = ""
    size: str = ""
    batch: str = ""
    site: str = ""
    window: str = ""
    as_of: date | None = Field(default=None, alias="asOf")


class AfterSalesFactInput(BaseModel):
    """单个售后数字的来源输入。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    value: int | None = Field(default=None, ge=0)
    source: str = Field(min_length=1, max_length=100)

    @field_validator("source")
    @classmethod
    def _strip_source(cls, value: str) -> str:
        """来源说明去空白且不能为空。"""
        text = value.strip()
        if not text:
            raise ValueError("source must not be blank")
        return text


class AfterSalesSummaryRequest(BaseModel):
    """POST /after-sales/summary 请求体（四项均省略时使用演示种子）。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    return_requests: AfterSalesFactInput | None = Field(
        default=None, alias="returnRequests"
    )
    received_returns: AfterSalesFactInput | None = Field(
        default=None, alias="receivedReturns"
    )
    refund_amount: AfterSalesFactInput | None = Field(default=None, alias="refundAmount")
    closed_tickets: AfterSalesFactInput | None = Field(
        default=None, alias="closedTickets"
    )

    def to_facts(self) -> AfterSalesFacts | None:
        """转换为领域事实；全空返回 None（使用种子），只填部分抛出 ValueError。

        Raises:
            ValueError: 只提供了部分售后数字来源。
        """
        items = [
            self.return_requests,
            self.received_returns,
            self.refund_amount,
            self.closed_tickets,
        ]
        if all(item is None for item in items):
            return None
        if any(item is None for item in items):
            raise ValueError("售后四数字来源必须同时提供四项")
        return AfterSalesFacts(
            return_requests=AfterSalesSourceFact(
                items[0].value, items[0].source  # type: ignore[union-attr]
            ),
            received_returns=AfterSalesSourceFact(
                items[1].value, items[1].source  # type: ignore[union-attr]
            ),
            refund_amount=AfterSalesSourceFact(
                items[2].value, items[2].source  # type: ignore[union-attr]
            ),
            closed_tickets=AfterSalesSourceFact(
                items[3].value, items[3].source  # type: ignore[union-attr]
            ),
        )


class KnowledgeSearchRequest(BaseModel):
    """POST /knowledge/search 请求体（FR-080）。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    query: str = Field(min_length=1, max_length=500)
    region: str | None = None
    category: str | None = None
    as_of: date | None = Field(default=None, alias="asOf")
    limit: int = Field(default=5, ge=1, le=10)

    @field_validator("query")
    @classmethod
    def _strip_query(cls, value: str) -> str:
        """查询语句去空白且不能为空。"""
        text = value.strip()
        if not text:
            raise ValueError("query must not be blank")
        return text

    @field_validator("region", "category")
    @classmethod
    def _strip_optional(cls, value: str | None) -> str | None:
        """地区/类目去空白；空串视为未传。"""
        if value is None:
            return None
        text = value.strip()
        return text or None


class DraftCreateRequest(BaseModel):
    """POST /drafts 请求体（FR-083 客服草稿生成）。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    order_no: str = Field(alias="orderNo", min_length=1, max_length=64)
    customer_expression: str = Field(alias="customerExpression", min_length=1, max_length=1000)
    as_of: date | None = Field(default=None, alias="asOf")
    region: str | None = None
    category: str | None = None
    language: Literal["zh", "en"] = "zh"

    @field_validator("order_no", "customer_expression")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        """必填文本去空白且不能为空。"""
        text = value.strip()
        if not text:
            raise ValueError("field must not be blank")
        return text

    @field_validator("region", "category")
    @classmethod
    def _strip_scope(cls, value: str | None) -> str | None:
        """地区/类目去空白；空串视为未传。"""
        if value is None:
            return None
        text = value.strip()
        return text or None


class C3TriageRequest(BaseModel):
    """POST /c3/triage 请求体（FR-086）。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    customer_text: str = Field(alias="customerText", min_length=1, max_length=1000)
    model: str = ""
    batch: str = ""
    region: str = ""
    usage_context: str = Field(default="", alias="usageContext")
    prior_checks: str = Field(default="", alias="priorChecks")

    @field_validator("customer_text")
    @classmethod
    def _strip_customer_text(cls, value: str) -> str:
        """客户文本去空白且不能为空。"""
        text = value.strip()
        if not text:
            raise ValueError("customerText must not be blank")
        return text


class ReasonLabelInput(BaseModel):
    """退货原因标签与件数。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    reason: str = Field(min_length=1, max_length=100)
    count: int = Field(ge=0)

    @field_validator("reason")
    @classmethod
    def _strip_reason(cls, value: str) -> str:
        """原因标签去空白且不能为空。"""
        text = value.strip()
        if not text:
            raise ValueError("reason must not be blank")
        return text


class ReturnRootCauseRequest(BaseModel):
    """POST /returns/root-cause 请求体（FR-075 退货根因切分）。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    style: str = Field(min_length=1, max_length=100)
    size: str = Field(min_length=1, max_length=32)
    batch: str = Field(default="", max_length=64)
    site: str = Field(default="", max_length=32)
    returned_qty: int = Field(alias="returnedQty", ge=0)
    fulfilled_qty: int | None = Field(default=None, alias="fulfilledQty", ge=0)
    reason_labels: list[ReasonLabelInput] = Field(alias="reasonLabels", min_length=1)
    review_quotes: list[str] = Field(default_factory=list, alias="reviewQuotes")
    inspection_records: list[str] = Field(default_factory=list, alias="inspectionRecords")
    as_of: date | None = Field(default=None, alias="asOf")

    @field_validator("style", "size")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        """款式/尺码去空白且不能为空。"""
        text = value.strip()
        if not text:
            raise ValueError("field must not be blank")
        return text


class SizingCaseRequest(BaseModel):
    """POST /sizing/case 请求体（FR-085 服装尺码案例处理）。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    style: str = Field(min_length=1, max_length=100)
    size: str = Field(min_length=1, max_length=32)
    returned_qty: int = Field(alias="returnedQty", ge=0)
    fulfilled_qty: int | None = Field(default=None, alias="fulfilledQty", ge=0)
    size_chart_version: str = Field(alias="sizeChartVersion", min_length=1, max_length=32)
    measured_version: str = Field(alias="measuredVersion", min_length=1, max_length=32)
    description_version: str = Field(alias="descriptionVersion", min_length=1, max_length=32)
    buyer_reason: str = Field(alias="buyerReason", min_length=1, max_length=200)
    chart_measure_cm: Decimal | None = Field(default=None, alias="chartMeasureCm", ge=0)
    actual_measure_cm: Decimal | None = Field(default=None, alias="actualMeasureCm", ge=0)
    as_of: date | None = Field(default=None, alias="asOf")

    @field_validator("style", "size", "buyer_reason", "size_chart_version")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        """必填文本去空白且不能为空。"""
        text = value.strip()
        if not text:
            raise ValueError("field must not be blank")
        return text


class ComplianceMaterialInput(BaseModel):
    """已有合规材料输入（key: fcc/ce/textile_label/privacy）。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    key: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=120)
    status: str = Field(default="missing", max_length=32)
    source: str = Field(default="", max_length=200)
    valid_until: date | None = Field(default=None, alias="validUntil")
    note: str = Field(default="", max_length=200)

    @field_validator("key", "name")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        """key 与 name 去空白且不能为空。"""
        text = value.strip()
        if not text:
            raise ValueError("field must not be blank")
        return text

    def to_domain(self) -> ComplianceMaterial:
        """转换为领域材料对象。"""
        return ComplianceMaterial(
            key=self.key,
            name=self.name,
            status=self.status,
            source=self.source,
            valid_until=self.valid_until,
            note=self.note,
        )


class CompliancePrecheckRequest(BaseModel):
    """POST /compliance/precheck 请求体（FR-087 合规预审）。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    product_name: str = Field(alias="productName", min_length=1, max_length=200)
    category: str = Field(min_length=1, max_length=32)
    sales_regions: list[str] = Field(alias="salesRegions", min_length=1, max_length=10)
    features: list[str] = Field(default_factory=list, max_length=20)
    materials: list[ComplianceMaterialInput] = Field(default_factory=list, max_length=50)
    as_of: date | None = Field(default=None, alias="asOf")

    @field_validator("product_name")
    @classmethod
    def _strip_product_name(cls, value: str) -> str:
        """产品名称去空白且不能为空。"""
        text = value.strip()
        if not text:
            raise ValueError("productName must not be blank")
        return text

    @field_validator("sales_regions")
    @classmethod
    def _clean_regions(cls, value: list[str]) -> list[str]:
        """销售地区去空白且不能为空串。"""
        regions = [item.strip() for item in value if isinstance(item, str) and item.strip()]
        if len(regions) != len(value):
            raise ValueError("salesRegions must not contain blank values")
        return regions


class ModelTestRunRequest(BaseModel):
    """POST /model-tests/runs 请求体（18 题模型测试台）。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    model_mode: Literal["lora", "base"] = Field(alias="modelMode")
    case_ids: list[str] | None = Field(default=None, alias="caseIds", max_length=18)


class ModelTestScoreItem(BaseModel):
    """单题人工评分：得分 0/1 与备注。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    case_id: str = Field(alias="caseId", min_length=1, max_length=64)
    score: int = Field(ge=0, le=1)
    notes: str = Field(default="", max_length=500)


class ModelTestScoreRequest(BaseModel):
    """POST /model-tests/runs/{runId}/score 请求体。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    items: list[ModelTestScoreItem] = Field(min_length=1, max_length=18)
