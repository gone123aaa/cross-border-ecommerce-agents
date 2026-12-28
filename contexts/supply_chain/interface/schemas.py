"""供应链接口层序列化：把领域对象与落库 JSON 转为 camelCase 响应字典。

所有 Decimal 金额/数量在整数时输出 int、否则输出 float；日期与时间输出 ISO 字符串。
本模块只做字段映射，不包含业务规则。
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from contexts.supply_chain.application.services import (
    ControlPlaneRouteResult,
    DashboardOverview,
    DecisionPreview,
    PolicyVersionsView,
    ReplenishmentCandidateScan,
    ReplenishmentScanScheduleView,
    llm_explanation_payload,
)
from contexts.supply_chain.domain.models import (
    ActionLedgerEntry,
    ActionType,
    Approval,
    AutonomyLevel,
    Draft,
    PolicyDecision,
    PolicyVersion,
    PurchaseOrder,
    ReplenishmentDecision,
    ReplenishmentScan,
    ReplenishmentScanItem,
    Run,
    RunCheckpoint,
    RunLLMExplanation,
)
from contexts.supply_chain.domain.rules import parse_daily_time


class RunCreateRequest(BaseModel):
    """POST /runs 请求体（camelCase 别名，拒绝未知字段）。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    sku: str = Field(min_length=1)
    as_of: date = Field(alias="asOf")
    idempotency_key: str = Field(alias="idempotencyKey", min_length=1)
    autonomy_level: AutonomyLevel | None = Field(default=None, alias="autonomyLevel")


class ResumeRequest(BaseModel):
    """POST /runs/{runId}/resume 请求体（可不传请求体）。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    as_of: date | None = Field(default=None, alias="asOf")


class ReplenishmentScanCreateRequest(BaseModel):
    """POST /replenishment-scans 请求体（camelCase 别名，拒绝未知字段）。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    as_of: date | None = Field(default=None, alias="asOf")
    limit: int | None = Field(default=None, ge=1, le=500)
    skus: list[str] | None = None


class ReplenishmentScanRunRequest(BaseModel):
    """POST /replenishment-scans/{scanId}/runs 请求体（camelCase 别名，拒绝未知字段）。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    sku: str = Field(min_length=1)
    idempotency_key: str = Field(alias="idempotencyKey", min_length=1)


class ReplenishmentScanScheduleUpdateRequest(BaseModel):
    """PUT /replenishment-scan-schedule 请求体（camelCase 别名，拒绝未知字段）。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    enabled: bool
    daily_time: str = Field(alias="dailyTime")
    as_of: date | None = Field(default=None, alias="asOf")

    @field_validator("daily_time")
    @classmethod
    def _validate_daily_time(cls, value: str) -> str:
        """每日执行时间必须是 HH:MM（00:00~23:59）。"""
        text = str(value or "").strip()
        parse_daily_time(text)
        return text


class ControlPlaneRouteRequest(BaseModel):
    """POST /control-plane/route 请求体（camelCase 别名，拒绝未知字段）。"""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    module: str = Field(default="supply_chain", min_length=1, max_length=64)
    action: ActionType
    amount: Decimal = Field(ge=0)
    agent: str = Field(default="procurement_agent", max_length=64)
    target: str = Field(default="", max_length=128)
    autonomy_level: AutonomyLevel | None = Field(default=None, alias="autonomyLevel")

    @field_validator("amount")
    @classmethod
    def _validate_amount(cls, value: Decimal) -> Decimal:
        """金额必须是有限数值。"""
        if not value.is_finite():
            raise ValueError("金额必须是非负有限数值")
        return value

    @field_validator("module")
    @classmethod
    def _validate_module(cls, value: str) -> str:
        """去除空白并拒绝空模块名。"""
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("module 不能为空")
        return cleaned

    @field_validator("agent", "target")
    @classmethod
    def _strip_text(cls, value: str) -> str:
        """去除首尾空白并合并连续空白（target 允许为空）。"""
        return " ".join(value.split())

# 预览响应中扁平展开的决策字段（除 sku/asOf 外的 camelCase 字段）。
_PREVIEW_DECISION_FIELDS = (
    "dailyAvg",
    "leadTimeDays",
    "safetyDays",
    "targetArrivalDate",
    "targetQty",
    "onHand",
    "fba",
    "effectiveInTransit",
    "netGap",
    "moq",
    "cartonQty",
    "suggestedQty",
    "unitCost",
    "cargoValue",
    "currency",
    "approvalRoute",
    "riskLevel",
    "policyVersion",
)


def _number(value: Any) -> int | float | None:
    """把 Decimal/数字字符串转为 int（整数时）或 float；None 原样返回。"""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return value if isinstance(value, (int, float)) else None
    if dec == dec.to_integral_value():
        return int(dec)
    return float(dec)


def _iso(value: date | datetime | None) -> str | None:
    """把日期或时间序列化为 ISO 字符串；None 原样返回。"""
    if value is None:
        return None
    return value.isoformat()


def _json_loads(raw: Any) -> Any:
    """解析 JSON 字符串；None、空串或非法内容返回 None。"""
    if raw is None:
        return None
    if not isinstance(raw, str):
        return raw
    if not raw.strip():
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None


def serialize_decision(decision: ReplenishmentDecision) -> dict[str, Any]:
    """把领域补货决策转为 camelCase 字典。"""
    return {
        "sku": decision.sku,
        "asOf": _iso(decision.as_of),
        "dailyAvg": _number(decision.daily_avg),
        "leadTimeDays": decision.lead_time_days,
        "safetyDays": decision.safety_days,
        "targetArrivalDate": _iso(decision.target_arrival_date),
        "targetQty": _number(decision.target_qty),
        "onHand": decision.on_hand,
        "fba": decision.fba,
        "effectiveInTransit": _number(decision.effective_in_transit),
        "netGap": _number(decision.net_gap),
        "moq": decision.moq,
        "cartonQty": decision.carton_qty,
        "suggestedQty": decision.suggested_qty,
        "unitCost": _number(decision.unit_cost),
        "cargoValue": _number(decision.cargo_value),
        "currency": decision.currency,
        "approvalRoute": (
            decision.approval_route.value if decision.approval_route is not None else None
        ),
        "riskLevel": decision.risk_level.value,
        "policyVersion": decision.policy_version,
    }


def serialize_decision_json(raw: str | None) -> dict[str, Any] | None:
    """把落库的 snake_case 决策 JSON 转为 camelCase 字典；缺失返回 None。"""
    data = _json_loads(raw)
    if not isinstance(data, dict):
        return None
    return {
        "sku": data.get("sku"),
        "asOf": data.get("as_of"),
        "dailyAvg": _number(data.get("daily_avg")),
        "leadTimeDays": data.get("lead_time_days"),
        "safetyDays": data.get("safety_days"),
        "targetArrivalDate": data.get("target_arrival_date"),
        "targetQty": _number(data.get("target_qty")),
        "onHand": data.get("on_hand"),
        "fba": data.get("fba"),
        "effectiveInTransit": _number(data.get("effective_in_transit")),
        "netGap": _number(data.get("net_gap")),
        "moq": data.get("moq"),
        "cartonQty": data.get("carton_qty"),
        "suggestedQty": data.get("suggested_qty"),
        "unitCost": _number(data.get("unit_cost")),
        "cargoValue": _number(data.get("cargo_value")),
        "currency": data.get("currency"),
        "approvalRoute": data.get("approval_route"),
        "riskLevel": data.get("risk_level"),
        "policyVersion": data.get("policy_version"),
    }


def _serialize_quote(quote: dict[str, Any]) -> dict[str, Any]:
    """把落库的供应商报价字典转为 camelCase。"""
    return {
        "supplierId": quote.get("supplier_id"),
        "compliance": quote.get("compliance"),
        "unitPrice": _number(quote.get("unit_price")),
        "leadTimeDays": quote.get("lead_time_days"),
        "qualityNote": quote.get("quality_note"),
        "moq": quote.get("moq"),
    }


def serialize_supplier_json(raw: str | None) -> dict[str, Any] | None:
    """把落库的 snake_case 供应商推荐 JSON 转为 camelCase；缺失返回 None。"""
    data = _json_loads(raw)
    if not isinstance(data, dict):
        return None
    ranked: list[dict[str, Any]] = []
    for item in data.get("ranked") or []:
        if not isinstance(item, dict):
            continue
        quote = item.get("quote") if isinstance(item.get("quote"), dict) else {}
        ranked.append(
            {
                "supplierId": item.get("supplier_id"),
                "quote": _serialize_quote(quote),
                "priceScore": _number(item.get("price_score")),
                "leadTimeScore": _number(item.get("lead_time_score")),
                "qualityScore": _number(item.get("quality_score")),
                "moqScore": _number(item.get("moq_score")),
                "totalScore": _number(item.get("total_score")),
            }
        )
    return {
        "recommended": data.get("recommended"),
        "reason": data.get("reason"),
        "ranked": ranked,
    }


def serialize_preview(preview: DecisionPreview) -> dict[str, Any]:
    """把只读决策预览转为扁平 camelCase 字典（所有决策字段始终存在）。"""
    decision = serialize_decision(preview.decision) if preview.decision is not None else {}
    if preview.stop_reason is not None:
        # 停止时策略判定尚未发生，审批路由未确定。
        decision["approvalRoute"] = None
    payload: dict[str, Any] = {
        "sku": preview.sku,
        "asOf": _iso(preview.as_of),
        "idempotencyKey": preview.idempotency_key,
    }
    for key in _PREVIEW_DECISION_FIELDS:
        if key == "policyVersion":
            payload[key] = decision.get(key) or preview.policy_version
        else:
            payload[key] = decision.get(key)
    payload["policyDecision"] = (
        preview.policy_decision.value if preview.policy_decision is not None else None
    )
    payload["autonomyLevel"] = (
        preview.autonomy_level.value if preview.autonomy_level is not None else None
    )
    payload["stopCondition"] = (
        preview.stop_reason.value if preview.stop_reason is not None else None
    )
    payload["recommendedSupplier"] = (
        preview.supplier.recommended.supplier_id if preview.supplier is not None else None
    )
    payload["supplierReason"] = preview.supplier.reason if preview.supplier is not None else None
    payload["explanation"] = preview.explanation
    return payload


def serialize_replenishment_scan(scan: ReplenishmentScan) -> dict[str, Any]:
    """把补货扫描批次转为 camelCase 摘要字典。"""
    return {
        "scanId": scan.scan_id,
        "asOf": _iso(scan.as_of),
        "status": scan.status.value,
        "trigger": scan.trigger.value,
        "triggeredBy": scan.triggered_by,
        "scannedCount": scan.scanned_count,
        "suggestedCount": scan.suggested_count,
        "noReplenishmentCount": scan.no_replenishment_count,
        "stoppedCount": scan.stopped_count,
        "failedCount": scan.failed_count,
        "errorMessage": scan.error_message,
        "startedAt": _iso(scan.started_at),
        "finishedAt": _iso(scan.finished_at),
    }


def serialize_replenishment_candidates(
    scan: ReplenishmentCandidateScan,
) -> dict[str, Any]:
    """把待补货 SKU 推荐结果转为 camelCase 响应字典（含批次摘要、分页与决策明细）。"""
    return {
        "scan": serialize_replenishment_scan(scan.scan) if scan.scan is not None else None,
        "total": scan.total,
        "page": scan.page,
        "pageSize": scan.page_size,
        "items": [serialize_replenishment_scan_item(item) for item in scan.items],
    }


def serialize_replenishment_scan_item(item: ReplenishmentScanItem) -> dict[str, Any]:
    """把扫描明细转为 camelCase 字典（状态、停止/失败原因与建议指标）。"""
    decision = serialize_decision_json(item.decision_json) or {}
    if item.policy_decision is PolicyDecision.DENY:
        approval_route_value: Any = "deny"
    elif item.approval_route is not None:
        approval_route_value = item.approval_route.value
    else:
        approval_route_value = decision.get("approvalRoute")
    return {
        "sku": item.sku,
        "status": item.status.value,
        "stopReason": item.stop_reason.value if item.stop_reason else None,
        "errorMessage": item.error_message,
        "suggestedQty": item.suggested_qty,
        "dailyAvg": decision.get("dailyAvg"),
        "netGap": decision.get("netGap"),
        "cargoValue": decision.get("cargoValue"),
        "currency": decision.get("currency"),
        "riskLevel": (
            item.risk_level.value
            if item.risk_level is not None
            else decision.get("riskLevel")
        ),
        "approvalRoute": approval_route_value,
        "recommendedSupplier": item.recommended_supplier,
        "urgency": item.urgency,
        "statusText": item.status_text,
        "suggestedPurchaseDate": _iso(item.suggested_purchase_date),
    }


def serialize_replenishment_scan_schedule(
    view: ReplenishmentScanScheduleView,
) -> dict[str, Any]:
    """把定时扫描配置视图转为 camelCase 响应字典。"""
    schedule = view.schedule
    return {
        "enabled": bool(schedule.enabled),
        "dailyTime": schedule.daily_time,
        "asOf": _iso(schedule.as_of),
        "updatedBy": schedule.updated_by,
        "updatedAt": _iso(schedule.updated_at),
        "nextRunAt": _iso(view.next_run_at),
    }


def serialize_run_summary(run: Run) -> dict[str, Any]:
    """把运行记录转为列表/概览摘要字典（不含决策、供应商与检查点）。"""
    return {
        "runId": run.run_id,
        "sku": run.sku,
        "asOf": _iso(run.as_of),
        "idempotencyKey": run.idempotency_key,
        "status": run.status.value,
        "stopReason": run.stop_reason.value if run.stop_reason is not None else None,
        "approvalRoute": (
            run.approval_route.value if run.approval_route is not None else None
        ),
        "explanation": run.explanation,
        "createdBy": run.created_by,
        "createdAt": _iso(run.created_at),
        "updatedAt": _iso(run.updated_at),
    }


def serialize_checkpoint(checkpoint: RunCheckpoint | None) -> dict[str, Any] | None:
    """把运行检查点转为字典；缺失返回 None（载荷 JSON 保持原键名）。"""
    if checkpoint is None:
        return None
    return {
        "checkpointId": checkpoint.checkpoint_id,
        "runId": checkpoint.run_id,
        "step": checkpoint.step,
        "payload": _json_loads(checkpoint.payload_json),
        "createdAt": _iso(checkpoint.created_at),
    }


def serialize_llm_explanation(explanation: RunLLMExplanation) -> dict[str, Any]:
    """把运行级 LLM 解释结果转为 camelCase 响应字典。"""
    return llm_explanation_payload(explanation)


def serialize_run_detail(
    run: Run,
    checkpoint: RunCheckpoint | None,
    *,
    llm_explanation_enabled: bool = False,
) -> dict[str, Any]:
    """把运行记录转为详情字典：摘要 + 决策 + 供应商推荐 + 检查点 + 可选 LLM 解释。"""
    payload = serialize_run_summary(run)
    payload["decision"] = serialize_decision_json(run.decision_json)
    payload["supplier"] = serialize_supplier_json(run.supplier_json)
    payload["checkpoint"] = serialize_checkpoint(checkpoint)
    saved_explanation = _json_loads(run.llm_explanation_json)
    payload["llmExplanation"] = (
        saved_explanation if isinstance(saved_explanation, dict) else None
    )
    payload["llmExplanationEnabled"] = bool(llm_explanation_enabled)
    return payload


def serialize_draft(draft: Draft) -> dict[str, Any]:
    """把补货草稿转为列表字典。"""
    return {
        "draftId": draft.draft_id,
        "sku": draft.sku,
        "supplierId": draft.supplier_id,
        "quantity": draft.quantity,
        "unitCost": _number(draft.unit_cost),
        "cargoValue": _number(draft.cargo_value),
        "currency": draft.currency,
        "status": draft.status.value,
        "idempotencyKey": draft.idempotency_key,
        "createdBy": draft.created_by,
        "runId": draft.run_id,
        "createdAt": _iso(draft.created_at),
    }


def serialize_draft_detail(draft: Draft, run: Run | None) -> dict[str, Any]:
    """把补货草稿转为详情字典：列表字段 + 关联运行的决策、供应商与解释。"""
    payload = serialize_draft(draft)
    payload["decision"] = serialize_decision_json(run.decision_json) if run is not None else None
    payload["supplier"] = serialize_supplier_json(run.supplier_json) if run is not None else None
    payload["explanation"] = run.explanation if run is not None else ""
    return payload


def serialize_approval(
    approval: Approval, *, run_id: str | None = None
) -> dict[str, Any]:
    """把审批单转为 camelCase 字典（可附带关联运行 ID 供前端续跑）。"""
    return {
        "approvalId": approval.approval_id,
        "poId": approval.po_id,
        "runId": run_id,
        "route": approval.route.value,
        "policyVersion": approval.policy_version,
        "status": approval.status.value,
        "requiredApprovers": list(approval.required_approvers),
        "decidedBy": approval.decided_by,
        "decidedAt": _iso(approval.decided_at),
        "createdAt": _iso(approval.created_at),
    }


def _serialize_receipts(raw: str | None) -> dict[str, Any] | None:
    """解析 ERP 阶段回执 JSON 并转为 camelCase；无回执返回 None。"""
    data = _json_loads(raw)
    if not isinstance(data, dict) or not data:
        return None
    receipts: dict[str, Any] = {}
    for stage, receipt in data.items():
        if isinstance(receipt, dict):
            receipts[stage] = {
                "poNo": receipt.get("po_no"),
                "status": receipt.get("status"),
                "message": receipt.get("message"),
            }
        else:
            receipts[stage] = receipt
    return receipts


def serialize_purchase_order(order: PurchaseOrder) -> dict[str, Any]:
    """把采购订单转为 camelCase 字典（含 ERP 回执、PO 号与到货跟踪）。"""
    return {
        "poId": order.po_id,
        "sku": order.sku,
        "supplierId": order.supplier_id,
        "quantity": order.quantity,
        "unitCost": _number(order.unit_cost),
        "cargoValue": _number(order.cargo_value),
        "currency": order.currency,
        "approvalRoute": order.approval_route.value,
        "policyVersion": order.policy_version,
        "idempotencyKey": order.idempotency_key,
        "orderDate": _iso(order.order_date),
        "status": order.status.value,
        "poNo": order.po_no,
        "reversible": order.reversible,
        "draftId": order.draft_id,
        "erpReceipts": _serialize_receipts(order.erp_receipt_json),
        "eta": _iso(order.eta),
        "arrivalStatus": (
            order.arrival_status.value if order.arrival_status is not None else None
        ),
        "createdAt": _iso(order.created_at),
        "updatedAt": _iso(order.updated_at),
    }


def serialize_ledger_entry(entry: ActionLedgerEntry) -> dict[str, Any]:
    """把动作账本记录转为 camelCase 字典。"""
    return {
        "recordId": entry.record_id,
        "actionType": entry.action_type.value,
        "objectType": entry.object_type,
        "objectId": entry.object_id,
        "result": entry.result,
        "riskLevel": entry.risk_level.value if entry.risk_level is not None else None,
        "approvalId": entry.approval_id,
        "idempotencyKey": entry.idempotency_key,
        "policyVersion": entry.policy_version,
        "detail": _json_loads(entry.detail_json),
        "createdAt": _iso(entry.created_at),
    }


def serialize_policy_version(version: PolicyVersion, *, active: bool) -> dict[str, Any]:
    """把策略版本转为 camelCase 字典。"""
    return {
        "version": version.version,
        "active": active,
        "thresholds": {
            "autoLimit": _number(version.thresholds.auto_limit),
            "approvalLimit": _number(version.thresholds.approval_limit),
        },
        "autonomyLevel": version.autonomy_level.value,
    }


def serialize_control_plane_route(result: ControlPlaneRouteResult) -> dict[str, Any]:
    """把控制面路由判定结果转为 camelCase 字典。"""
    return {
        "module": result.module,
        "action": result.action.value,
        "amount": _number(result.amount),
        "agent": result.agent,
        "target": result.target,
        "riskLevel": result.risk_level.value,
        "decision": result.decision.value,
        "approvalRequired": result.approval_required,
        "requiredApprovers": list(result.required_approvers),
        "policyVersion": result.policy_version,
        "autonomyLevel": result.autonomy_level.value,
        "policyAutonomyLevel": result.policy_autonomy_level.value,
        "autonomyOverridden": result.autonomy_overridden,
        "thresholds": {
            "autoLimit": _number(result.thresholds.auto_limit),
            "approvalLimit": _number(result.thresholds.approval_limit),
        },
        "ledgerRecordId": result.ledger_record_id,
        "ledgerObjectId": result.ledger_object_id,
        "explanation": result.explanation,
    }


def serialize_policy_versions(view: PolicyVersionsView) -> dict[str, Any]:
    """把策略版本视图转为字典：当前生效版本号与带 active 标记的列表。"""
    active_version = view.active.version if view.active is not None else None
    return {
        "activeVersion": active_version,
        "items": [
            serialize_policy_version(item, active=item.version == active_version)
            for item in view.versions
        ],
    }


def serialize_dashboard(overview: DashboardOverview) -> dict[str, Any]:
    """把仪表盘概览转为 camelCase 字典。"""
    return {
        "draftCount": overview.draft_count,
        "approvalRouteDistribution": dict(overview.approval_route_distribution),
        "pendingApprovalCount": overview.pending_approval_count,
        "recentRuns": [serialize_run_summary(run) for run in overview.recent_runs],
    }


def paginate(items: Sequence[Any], *, page: int, page_size: int) -> dict[str, Any]:
    """按页码与页大小对已排序列表做切片分页。

    Args:
        items: 已排序的全部条目。
        page: 页码（从 1 开始）。
        page_size: 每页条数。

    Returns:
        {items, total, page, pageSize} 分页字典；超出范围时 items 为空。
    """
    total = len(items)
    start = (page - 1) * page_size
    return {
        "items": list(items[start : start + page_size]),
        "total": total,
        "page": page,
        "pageSize": page_size,
    }
