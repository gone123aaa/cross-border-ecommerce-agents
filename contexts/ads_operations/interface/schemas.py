"""广告与经营接口请求模型与响应序列化（camelCase，请求拒绝未知字段）。"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from contexts.ads_operations.domain.models import (
    AdDimension,
    AdTrafficQuery,
    AnalysisRun,
    ExperimentOrder,
    ExplanationResult,
    OperatingMode,
)


class AnalysisCreateRequest(BaseModel):
    """POST /analyses 请求体。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    dimension: AdDimension = AdDimension.KEYWORDS
    date_from: date | None = Field(default=None, alias="dateFrom")
    date_to: date | None = Field(default=None, alias="dateTo")
    store_id: str | None = Field(default=None, alias="storeId")
    campaign_id: str | None = Field(default=None, alias="campaignId")
    sku: str | None = None
    currency: str | None = None
    attribution_window_days: int | None = Field(
        default=None, alias="attributionWindowDays", ge=1, le=365
    )
    demo_data: bool | None = Field(default=None, alias="demoData")

    @field_validator("store_id", "campaign_id", "sku", "currency")
    @classmethod
    def _strip_optional(cls, value: str | None) -> str | None:
        """去除首尾空白；空串视为未传。"""
        if value is None:
            return None
        text = value.strip()
        return text or None

    def to_query(self) -> AdTrafficQuery:
        """转换为领域查询对象（日期成对与顺序校验由领域对象负责）。"""
        return AdTrafficQuery(
            dimension=self.dimension,
            date_from=self.date_from,
            date_to=self.date_to,
            store_id=self.store_id,
            campaign_id=self.campaign_id,
            sku=self.sku,
            currency=self.currency,
            attribution_window_days=self.attribution_window_days,
        )


def serialize_analysis_run(run: AnalysisRun) -> dict[str, Any]:
    """把分析运行快照转为 camelCase 响应字典（含结果与可选解释）。"""
    try:
        result = json.loads(run.result_json)
    except (TypeError, ValueError):
        result = {}
    if not isinstance(result, dict):
        result = {}
    payload: dict[str, Any] = {
        "analysisId": run.analysis_id,
        "kind": run.kind.value,
        "parentId": run.parent_id,
        **result,
    }
    payload["analysisId"] = run.analysis_id
    payload["kind"] = run.kind.value
    payload["parentId"] = run.parent_id
    payload["createdBy"] = run.created_by
    if run.created_at is not None:
        payload.setdefault("createdAt", run.created_at.isoformat())
    explanation: Any = None
    if run.explanation_json:
        try:
            explanation = json.loads(run.explanation_json)
        except (TypeError, ValueError):
            explanation = None
    payload["explanation"] = explanation
    return payload


class DrilldownRequest(BaseModel):
    """POST /analyses/{analysisId}/drilldown 请求体。"""

    model_config = ConfigDict(extra="forbid")

    dimension: AdDimension


class DecisionRequest(BaseModel):
    """POST /analyses/{analysisId}/decision 请求体（所有输入可选）。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    operating_mode: OperatingMode | None = Field(default=None, alias="operatingMode")
    pre_ad_contribution_rate: Decimal | None = Field(
        default=None, alias="preAdContributionRate", ge=0, le=1
    )
    available_stock: int | None = Field(default=None, alias="availableStock", ge=0)
    daily_sales: Decimal | None = Field(default=None, alias="dailySales", ge=0)
    available_days: Decimal | None = Field(default=None, alias="availableDays", ge=0)
    replenish_eta: date | None = Field(default=None, alias="replenishEta")
    as_of: date | None = Field(default=None, alias="asOf")
    brand_terms: list[str] | None = Field(default=None, alias="brandTerms")
    search_terms: list[str] | None = Field(default=None, alias="searchTerms")
    competitor_terms: list[str] | None = Field(default=None, alias="competitorTerms")
    restricted_terms: list[str] | None = Field(default=None, alias="restrictedTerms")
    product_fit_notes: list[str] | None = Field(default=None, alias="productFitNotes")
    owner: str | None = None


class ExperimentCreateRequest(BaseModel):
    """POST /experiments 请求体（单变量实验单）。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    object_type: str = Field(alias="objectType", min_length=1, max_length=32)
    object_key: str = Field(alias="objectKey", min_length=1, max_length=256)
    campaign_id: str | None = Field(default=None, alias="campaignId", max_length=64)
    current_state: str = Field(alias="currentState", min_length=1, max_length=500)
    change_factor: str = Field(alias="changeFactor", min_length=1, max_length=64)
    primary_change: str = Field(alias="primaryChange", min_length=1, max_length=500)
    primary_metric: str = Field(alias="primaryMetric", min_length=1, max_length=128)
    guardrail_metrics: list[str] = Field(alias="guardrailMetrics", min_length=1)
    budget_cap_cents: int = Field(alias="budgetCapCents", ge=0)
    stop_line: str = Field(alias="stopLine", min_length=1, max_length=500)
    owner: str = Field(min_length=1, max_length=64)
    rollback_action: str = Field(alias="rollbackAction", min_length=1, max_length=500)
    reason: str = Field(min_length=1, max_length=500)
    observation_window: str = Field(alias="observationWindow", min_length=1, max_length=500)
    interference_notes: list[str] | None = Field(default=None, alias="interferenceNotes")
    observation_limits: list[str] | None = Field(default=None, alias="observationLimits")


class ExperimentDecisionRequest(BaseModel):
    """POST /experiments/{experimentId}/approve|reject 请求体（可选）。"""

    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=1000)


def serialize_explanation(analysis_id: str, result: ExplanationResult) -> dict[str, Any]:
    """把解释结果转为 camelCase 响应字典。"""
    return {
        "analysisId": analysis_id,
        "mode": result.mode,
        "text": result.text,
        "guarded": result.guarded,
        "replacedClaims": list(result.replaced_claims),
        "degraded": result.degraded,
        "message": result.message,
    }


def serialize_experiment(experiment: ExperimentOrder) -> dict[str, Any]:
    """把实验单转为 camelCase 响应字典。"""
    return {
        "experimentId": experiment.experiment_id,
        "objectType": experiment.object_type,
        "objectKey": experiment.object_key,
        "campaignId": experiment.campaign_id,
        "currentState": experiment.current_state,
        "changeFactor": experiment.change_factor,
        "primaryChange": experiment.primary_change,
        "primaryMetric": experiment.primary_metric,
        "guardrailMetrics": list(experiment.guardrail_metrics),
        "budgetCapCents": experiment.budget_cap_cents,
        "stopLine": experiment.stop_line,
        "owner": experiment.owner,
        "rollbackAction": experiment.rollback_action,
        "reason": experiment.reason,
        "observationWindow": experiment.observation_window,
        "interferenceNotes": list(experiment.interference_notes),
        "observationLimits": list(experiment.observation_limits),
        "status": experiment.status.value,
        "createdBy": experiment.created_by,
        "createdAt": experiment.created_at.isoformat() if experiment.created_at else None,
        "decidedBy": experiment.decided_by,
        "decidedAt": experiment.decided_at.isoformat() if experiment.decided_at else None,
        "decisionNote": experiment.decision_note,
        "updatedAt": experiment.updated_at.isoformat() if experiment.updated_at else None,
    }
