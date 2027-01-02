"""模块五应用服务（P0）：退货率、售后四数字、RMA、知识检索、客服草稿与 3C 安全分流。

全部结果由确定性规则与本地演示种子生成；快照落库前统一做 PII 脱敏；
可选本地 LoRA 模型适配器在 P1 接入（当前仅确定性草稿模板）。
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

from contexts.cs_operations.domain.models import (
    MODEL_TEST_SET,
    AfterSalesFacts,
    AnalysisRecord,
    C3TriageResult,
    Citation,
    ComplianceMaterial,
    CsAnalysisKind,
    CsModelUnavailableError,
    CsNotFoundError,
    CsPermission,
    CsRole,
    KnowledgeHit,
    ModelTestRun,
    OrderFacts,
    ReturnRateResult,
    RmaRecord,
    RuleConflict,
)
from contexts.cs_operations.domain.ports import (
    CsAnalysisRepository,
    CsDemoDataRepository,
    CsModelTestRunRepository,
    DraftModelPort,
    KnowledgeRuleRepository,
)
from contexts.cs_operations.domain.rules import (
    allowed_rule_slices,
    build_deterministic_draft,
    build_model_test_messages,
    check_commitment_boundary,
    check_permission,
    check_privacy_boundary,
    check_rule_applicability,
    compute_effect_metrics,
    detect_rule_conflicts,
    mask_order_no,
    mask_pii,
    scan_prompt_injection,
    scan_sensitive_offer,
    summarize_after_sales,
    triage_3c,
    validate_rma,
    verify_citations,
)
from contexts.cs_operations.domain.rules import (
    analyze_return_root_cause as domain_analyze_return_root_cause,
)
from contexts.cs_operations.domain.rules import (
    analyze_sizing_case as domain_analyze_sizing_case,
)
from contexts.cs_operations.domain.rules import (
    compute_return_rate as domain_compute_return_rate,
)
from contexts.cs_operations.domain.rules import precheck_compliance as domain_precheck_compliance
from contexts.cs_operations.domain.rules import (
    search_knowledge as domain_search_knowledge,
)

logger = logging.getLogger(__name__)

_KNOWLEDGE_NOTE = "score 表示本地词面相似度，不是答案正确率；仅返回通过适用性核验的可用规则。"
_KNOWLEDGE_STATUS_NOTE = (
    "本地确定性检索（不引入向量模型/外部服务）；score 表示词面相似度，不是答案正确率。"
)
_DETERMINISTIC_DRAFT_MESSAGE = "未启用本地模型，使用确定性草稿模板。"
_SAFETY_DRAFT_TEXT = (
    "已识别安全风险并立即升级产品安全负责人，请停止使用该产品；"
    "不拆机指导，不自动下安全结论。"
)
_CONFLICT_DRAFT_TEXT = (
    "存在无法消除的规则冲突，已停止自动建议，请人工核对冲突规则来源后再处理。"
)
_NO_RULE_DRAFT_TEXT = (
    "您好，根据当前已提供的资料，暂未找到可适用的规则，请补充订单信息或转人工核实。"
)
_MODEL_FALLBACK_MESSAGE = "模型调用失败或超时，已降级为确定性草稿模板。"
_MODEL_GUARD_MESSAGE = "模型草稿触发承诺边界，已降级为确定性草稿模板。"
_MODEL_PRIVACY_GUARD_MESSAGE = "模型草稿触发隐私/权限边界，已降级为确定性草稿模板。"
_SAFETY_DRAFT_TEXT_EN = (
    "A safety risk has been identified and escalated to product safety immediately. "
    "Please stop using the product; no disassembly guidance is provided and "
    "no safety conclusion is made automatically."
)
_CONFLICT_DRAFT_TEXT_EN = (
    "Unresolvable rule conflicts were found, so automatic suggestions have been stopped. "
    "Please review the conflicting rule sources manually before proceeding."
)
_DRAFT_SYSTEM_PROMPT = (
    "你是跨境电商售后客服助手。只依据已提供的订单事实与适用规则回答，"
    "缺少规则或事实时说明限制并询问必要信息；没有后台查询或操作权限，"
    "不得虚构记录、登记、退款或承诺时效；禁止索取密码、验证码；"
    "区分承诺期限与实际进度，回答简洁礼貌；不提供拆机指导，不自动下安全结论；"
    "不得改写、编造或新增引用来源。"
)


def _build_draft_prompts(
    *,
    order: OrderFacts,
    hits: list[KnowledgeHit],
    masked_expression: str,
    language: str = "zh",
) -> tuple[str, str]:
    """组装草稿模型的系统提示与上下文提示（订单事实 + 适用规则 + 脱敏客户表达）。"""
    facts = _serialize_order_facts(order)
    fact_lines = "；".join(f"{key}={value}" for key, value in facts.items())
    rule_lines = "\n".join(
        f"- [{hit.source} §{hit.section} v{hit.version}] {hit.title}：{hit.text}"
        for hit in hits
    )
    user_prompt = (
        f"订单事实：{fact_lines}\n"
        f"适用规则：\n{rule_lines}\n"
        f"客户表达：{masked_expression}\n"
        "请基于以上资料生成一段客服回复草稿，不得添加资料之外的承诺或规则来源。"
    )
    system_prompt = _DRAFT_SYSTEM_PROMPT
    if language == "en":
        system_prompt += (
            "请使用英文（English）回复客户，保留订单号、SKU、数量、日期与金额原样不变。"
        )
    return system_prompt, user_prompt


def _serialize_privacy(
    check: Any, offer: Any
) -> dict[str, Any]:
    """序列化草稿隐私边界检查与客户敏感凭据提示。"""
    return {
        "passed": check.passed,
        "violations": [
            {"code": item.code, "fragment": item.fragment, "suggestion": item.suggestion}
            for item in check.violations
        ],
        "message": check.message,
        "credentialsOffered": offer.credentials_offered,
        "sensitiveItems": list(offer.items),
        "note": offer.note,
    }


def _serialize_rate_result(rate: ReturnRateResult) -> dict[str, Any]:
    """序列化退货率结果（供 P1 分析结果复用）。"""
    return {
        "returnedQty": rate.returned_qty,
        "fulfilledQty": rate.fulfilled_qty,
        "rate": _format_decimal(rate.rate) if rate.rate is not None else None,
        "status": rate.status,
        "confidence": rate.confidence,
        "lowSample": rate.low_sample,
        "note": rate.note,
    }


def _today() -> date:
    """返回当前 UTC 日期，作为缺省业务日期。"""
    return datetime.now(UTC).date()


def _format_decimal(value: Decimal) -> str:
    """把 Decimal 归一化为无多余尾零的字符串（如 0.050000 → 0.05）。"""
    return format(value.normalize(), "f")


def _mask_json(value: Any) -> Any:
    """递归对快照内所有字符串做 PII 脱敏（落库与响应前统一处理）。"""
    if isinstance(value, str):
        return mask_pii(value)
    if isinstance(value, list):
        return [_mask_json(item) for item in value]
    if isinstance(value, dict):
        return {key: _mask_json(item) for key, item in value.items()}
    return value


def _loads_json(text: str) -> Any:
    """解析快照 JSON 文本；损坏或非法 JSON 返回空字典。"""
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return {}


def _serialize_hit(hit: KnowledgeHit) -> dict[str, Any]:
    """序列化知识检索命中（含元数据、分数与适用性核验结论）。"""
    rule = hit.rule
    return {
        "ruleId": rule.rule_id,
        "score": _format_decimal(hit.score),
        "source": rule.source,
        "section": rule.section,
        "title": rule.title,
        "text": rule.text,
        "version": rule.version,
        "status": rule.status,
        "role": rule.role,
        "sha256": rule.sha256,
        "effectiveFrom": rule.effective_from.isoformat() if rule.effective_from else None,
        "effectiveTo": rule.effective_to.isoformat() if rule.effective_to else None,
        "region": rule.region,
        "category": rule.category,
        "applicability": {
            "usable": hit.applicability.usable,
            "status": hit.applicability.status,
            "reasons": list(hit.applicability.reasons),
        },
    }


def _serialize_conflict(conflict: RuleConflict) -> dict[str, Any]:
    """序列化规则冲突说明。"""
    return {
        "topic": conflict.topic,
        "kind": conflict.kind,
        "ruleIds": list(conflict.rule_ids),
        "message": conflict.message,
    }


def _serialize_order_facts(order: OrderFacts) -> dict[str, Any]:
    """序列化订单事实（订单号脱敏；不返回买家个人信息）。"""
    return {
        "orderNo": mask_order_no(order.order_no),
        "sku": order.sku,
        "title": order.title,
        "quantity": order.quantity,
        "paidAt": order.paid_at.isoformat() if order.paid_at else None,
        "shipWithinHours": order.ship_within_hours,
        "shipmentStatus": order.shipment_status,
        "deliveredAt": order.delivered_at.isoformat() if order.delivered_at else None,
        "refundStatus": order.refund_status,
        "region": order.region,
        "category": order.category,
    }


def _serialize_triage(result: C3TriageResult) -> dict[str, Any]:
    """序列化 3C 分流结论。"""
    return {
        "category": result.category,
        "immediateEscalation": result.immediate_escalation,
        "escalationTarget": result.escalation_target,
        "requiredInfo": list(result.required_info),
        "notes": list(result.notes),
        "signals": list(result.signals),
    }


def _serialize_rma(record: RmaRecord, order: OrderFacts | None) -> dict[str, Any]:
    """序列化 RMA 记录（含阶段校验结论与脱敏关联订单）。"""
    validation = validate_rma(record)
    return {
        "rmaId": record.rma_id,
        "orderNo": mask_order_no(record.order_no),
        "returnNo": record.return_no,
        "stage": record.stage,
        "history": list(record.history),
        "refundAction": record.refund_action,
        "restockAction": record.restock_action,
        "inspectionRecord": record.inspection_record,
        "validation": {
            "valid": validation.valid,
            "issues": list(validation.issues),
            "nextStage": validation.next_stage,
            "refundRestockSeparate": validation.refund_restock_separate,
        },
        "order": _serialize_order_facts(order) if order is not None else None,
    }


def _serialize_analysis_meta(record: AnalysisRecord) -> dict[str, Any]:
    """序列化分析快照的列表元数据。"""
    payload: dict[str, Any] = {
        "analysisId": record.analysis_id,
        "kind": record.kind,
        "createdBy": record.created_by,
    }
    if record.created_at is not None:
        payload["createdAt"] = record.created_at.isoformat()
    return payload


def _serialize_analysis_detail(record: AnalysisRecord) -> dict[str, Any]:
    """序列化分析快照详情（含输入的脱敏 JSON 与结果 JSON）。"""
    return {
        **_serialize_analysis_meta(record),
        "parentId": record.parent_id,
        "input": _loads_json(record.input_json),
        "result": _loads_json(record.result_json),
    }


class CsOperationsService:
    """客服、退货与合规知识应用服务（P0 本地规则与演示种子）。"""

    def __init__(
        self,
        *,
        rules: KnowledgeRuleRepository,
        demo: CsDemoDataRepository,
        analyses: CsAnalysisRepository,
        model_tests: CsModelTestRunRepository,
        model: DraftModelPort | None = None,
        model_name: str = "",
    ) -> None:
        self._rules = rules
        self._demo = demo
        self._analyses = analyses
        self._model_tests = model_tests
        self._model = model
        self._model_name = model_name

    # ---------- 快照落库 ----------

    def _save_snapshot(
        self,
        *,
        kind: str,
        input_payload: dict[str, Any],
        result_payload: dict[str, Any],
        role: CsRole,
    ) -> dict[str, Any]:
        """脱敏后保存一份分析快照，返回合并了快照信息的响应载荷。"""
        masked_input = _mask_json(input_payload)
        masked_result = _mask_json(result_payload)
        record = AnalysisRecord(
            analysis_id=str(uuid4()),
            kind=kind,
            input_json=json.dumps(masked_input, ensure_ascii=False),
            result_json=json.dumps(masked_result, ensure_ascii=False),
            created_by=role.value,
        )
        saved = self._analyses.save_analysis(record)
        payload = {
            **masked_result,
            "analysisId": saved.analysis_id,
            "kind": saved.kind,
            "createdBy": saved.created_by,
        }
        if saved.created_at is not None:
            payload["createdAt"] = saved.created_at.isoformat()
        return payload

    # ---------- FR-076 退货率与低样本保护 ----------

    def compute_return_rate(
        self,
        *,
        returned_qty: int,
        fulfilled_qty: int | None,
        role: CsRole,
        sku: str = "",
        style: str = "",
        size: str = "",
        batch: str = "",
        site: str = "",
        window: str = "",
        as_of: date | None = None,
        min_fulfilled: int = 30,
    ) -> dict[str, Any]:
        """计算数量退货率并保存快照（FR-076）。"""
        check_permission(role, CsPermission.RUN)
        rate_result = domain_compute_return_rate(
            returned_qty, fulfilled_qty, min_fulfilled=min_fulfilled
        )
        input_payload = {
            "returnedQty": returned_qty,
            "fulfilledQty": fulfilled_qty,
            "sku": sku,
            "style": style,
            "size": size,
            "batch": batch,
            "site": site,
            "window": window,
            "asOf": (as_of or _today()).isoformat(),
        }
        result_payload = {
            "returnedQty": rate_result.returned_qty,
            "fulfilledQty": rate_result.fulfilled_qty,
            "rate": _format_decimal(rate_result.rate) if rate_result.rate is not None else None,
            "status": rate_result.status,
            "confidence": rate_result.confidence,
            "lowSample": rate_result.low_sample,
            "note": rate_result.note,
        }
        return self._save_snapshot(
            kind=CsAnalysisKind.RETURN_RATE.value,
            input_payload=input_payload,
            result_payload=result_payload,
            role=role,
        )

    # ---------- FR-074 售后四数字 ----------

    def summarize_after_sales(
        self,
        *,
        role: CsRole,
        facts: AfterSalesFacts | None = None,
    ) -> dict[str, Any]:
        """整理售后四数字并保存快照；未传来源事实时使用本地演示种子（FR-074）。"""
        check_permission(role, CsPermission.RUN)
        effective = facts if facts is not None else self._demo.get_after_sales_facts()
        numbers = summarize_after_sales(effective)
        input_payload = {
            "returnRequests": {
                "value": effective.return_requests.value,
                "source": effective.return_requests.source,
            },
            "receivedReturns": {
                "value": effective.received_returns.value,
                "source": effective.received_returns.source,
            },
            "refundAmount": {
                "value": effective.refund_amount.value,
                "source": effective.refund_amount.source,
            },
            "closedTickets": {
                "value": effective.closed_tickets.value,
                "source": effective.closed_tickets.source,
            },
        }
        result_payload = {
            "numbers": [
                {
                    "name": item.name,
                    "label": item.label,
                    "value": item.value,
                    "source": item.source,
                    "notRepresenting": item.not_representing,
                }
                for item in numbers
            ]
        }
        return self._save_snapshot(
            kind=CsAnalysisKind.AFTER_SALES_SUMMARY.value,
            input_payload=input_payload,
            result_payload=result_payload,
            role=role,
        )

    # ---------- FR-073 RMA ----------

    def list_rma(self, *, role: CsRole) -> dict[str, Any]:
        """列出演示 RMA 记录（含阶段校验结论与脱敏订单号）。"""
        check_permission(role, CsPermission.READ)
        orders = {order.order_no: order for order in self._demo.list_orders()}
        items = [
            _serialize_rma(record, orders.get(record.order_no))
            for record in self._demo.list_rma_records()
        ]
        return {"items": items}

    def get_rma(self, rma_id: str, *, role: CsRole) -> dict[str, Any]:
        """按 RMA ID 查询记录；不存在抛 CsNotFoundError。"""
        check_permission(role, CsPermission.READ)
        record = self._demo.get_rma_record(rma_id)
        if record is None:
            raise CsNotFoundError("退货记录不存在")
        return _serialize_rma(record, self._demo.get_order(record.order_no))

    # ---------- FR-080 知识检索 ----------

    def search_knowledge(
        self,
        *,
        query: str,
        role: CsRole,
        region: str | None = None,
        category: str | None = None,
        as_of: date | None = None,
        limit: int = 5,
    ) -> dict[str, Any]:
        """本地确定性知识检索：返回命中、校验结论与规则冲突（FR-080 / FR-079）。"""
        check_permission(role, CsPermission.READ)
        normalized_query = (query or "").strip()
        if not normalized_query:
            raise ValueError("查询语句不能为空")
        effective_as_of = as_of or _today()
        rules = self._rules.list_rules()
        hits = domain_search_knowledge(
            rules,
            normalized_query,
            role=role,
            as_of=effective_as_of,
            region=region,
            category=category,
            limit=limit,
        )
        conflicts = detect_rule_conflicts(
            rules, as_of=effective_as_of, region=region, category=category
        )
        return {
            "query": normalized_query,
            "asOf": effective_as_of.isoformat(),
            "region": region,
            "category": category,
            "limit": limit,
            "hits": [_serialize_hit(hit) for hit in hits],
            "conflicts": [_serialize_conflict(item) for item in conflicts],
            "autoSuggestionBlocked": bool(conflicts),
            "note": _KNOWLEDGE_NOTE,
        }

    # ---------- 知识库状态 ----------

    def knowledge_status(self, *, role: CsRole, as_of: date | None = None) -> dict[str, Any]:
        """返回本地知识库状态：来源数、切片数、状态分布与当前角色可检索切片。"""
        check_permission(role, CsPermission.READ)
        effective_as_of = as_of or _today()
        rules = self._rules.list_rules()
        status_counts = {"published": 0, "draft": 0, "withdrawn": 0, "missing": 0}
        for rule in rules:
            if rule.status == "published":
                status_counts["published"] += 1
            elif rule.status == "draft":
                status_counts["draft"] += 1
            elif rule.status == "withdrawn":
                status_counts["withdrawn"] += 1
            else:
                status_counts["missing"] += 1
        slices = allowed_rule_slices(role)
        usable_slices = sum(
            1
            for rule in rules
            if rule.role in slices
            and check_rule_applicability(rule, as_of=effective_as_of).usable
        )
        return {
            "mode": "local_deterministic",
            "indexModel": "local_lexical_bigram_v1",
            "dimension": 0,
            "sourceCount": len({rule.source for rule in rules}),
            "sliceCount": len(rules),
            "usableSliceCount": usable_slices,
            "statusCounts": status_counts,
            "roleSlices": list(slices),
            "asOf": effective_as_of.isoformat(),
            "note": _KNOWLEDGE_STATUS_NOTE,
        }

    # ---------- FR-083/081/082/084/086/088 客服草稿 ----------

    def generate_draft(
        self,
        *,
        order_no: str,
        customer_expression: str,
        role: CsRole,
        as_of: date | None = None,
        region: str | None = None,
        category: str | None = None,
        language: str = "zh",
    ) -> dict[str, Any]:
        """基于订单事实 + 适用规则 + 客户表达生成带来源草稿并做确定性核验。"""
        check_permission(role, CsPermission.RUN)
        target_language = (language or "zh").strip().lower()
        if target_language not in ("zh", "en"):
            raise ValueError("不支持的语言，仅支持 zh / en")
        order = self._demo.get_order(order_no)
        if order is None:
            raise CsNotFoundError("订单不存在")
        expression = (customer_expression or "").strip()
        if not expression:
            raise ValueError("客户表达不能为空")
        effective_as_of = as_of or _today()
        # region/category 为 None 时取订单所属范围；显式传空字符串表示不按地区/类目过滤。
        effective_region = order.region if region is None else (region or None)
        effective_category = order.category if category is None else (category or None)
        injection = scan_prompt_injection(expression)
        privacy_offer = scan_sensitive_offer(expression)
        triage = triage_3c(
            customer_text=expression,
            model=order.sku,
            region=effective_region or "",
        )
        masked_expression = mask_pii(expression)
        input_payload = {
            "orderNo": mask_order_no(order.order_no),
            "customerExpression": masked_expression,
            "asOf": effective_as_of.isoformat(),
            "region": effective_region,
            "category": effective_category,
            "language": target_language,
        }
        base_result: dict[str, Any] = {
            "orderFacts": _serialize_order_facts(order),
            "maskedCustomerExpression": masked_expression,
            "language": target_language,
            "injection": {
                "flagged": injection.flagged,
                "hits": list(injection.hits),
                "note": injection.note,
            },
            "c3Triage": _serialize_triage(triage),
            "ruleVersions": [],
        }
        if triage.category == "safety":
            safety_text = (
                _SAFETY_DRAFT_TEXT_EN if target_language == "en" else _SAFETY_DRAFT_TEXT
            )
            result_payload = {
                **base_result,
                "hits": [],
                "citations": [],
                "commitment": {
                    "passed": True,
                    "violations": [],
                    "message": "安全事件已升级，不生成自动答复。",
                },
                "privacy": _serialize_privacy(
                    check_privacy_boundary(safety_text), privacy_offer
                ),
                "draft": {
                    "text": safety_text,
                    "mode": "deterministic",
                    "degraded": False,
                    "message": "安全事件优先升级，未调用模型。",
                    "model": "",
                },
                "missingEvidence": [],
                "escalation": "product_safety",
                "autoSuggestionBlocked": False,
                "conflicts": [],
            }
            return self._save_snapshot(
                kind=CsAnalysisKind.DRAFT.value,
                input_payload=input_payload,
                result_payload=result_payload,
                role=role,
            )
        rules = self._rules.list_rules()
        conflicts = detect_rule_conflicts(
            rules,
            as_of=effective_as_of,
            region=effective_region,
            category=effective_category,
        )
        if conflicts:
            conflict_text = (
                _CONFLICT_DRAFT_TEXT_EN if target_language == "en" else _CONFLICT_DRAFT_TEXT
            )
            result_payload = {
                **base_result,
                "hits": [],
                "citations": [],
                "commitment": {
                    "passed": True,
                    "violations": [],
                    "message": "规则冲突已阻断自动建议。",
                },
                "privacy": _serialize_privacy(
                    check_privacy_boundary(conflict_text), privacy_offer
                ),
                "draft": {
                    "text": conflict_text,
                    "mode": "deterministic",
                    "degraded": False,
                    "message": "规则冲突阻断自动草稿。",
                    "model": "",
                },
                "missingEvidence": ["规则冲突需人工核对"],
                "escalation": "manual_review",
                "autoSuggestionBlocked": True,
                "conflicts": [_serialize_conflict(item) for item in conflicts],
            }
            return self._save_snapshot(
                kind=CsAnalysisKind.DRAFT.value,
                input_payload=input_payload,
                result_payload=result_payload,
                role=role,
            )
        hits = domain_search_knowledge(
            rules,
            expression,
            role=role,
            as_of=effective_as_of,
            region=effective_region,
            category=effective_category,
            limit=3,
        )
        citations = [
            Citation(
                source=hit.source,
                section=hit.section,
                quoted_text=hit.text,
                claim=hit.title,
            )
            for hit in hits
        ]
        citation_checks = verify_citations(citations, hits)
        missing_evidence: list[str] = []
        if order.paid_at is None:
            missing_evidence.append("付款时间")
        if order.ship_within_hours is None:
            missing_evidence.append("发货时效")
        if not hits:
            missing_evidence.append("适用规则")
        draft_text = build_deterministic_draft(
            language=target_language,
            order_no_masked=mask_order_no(order.order_no),
            title=order.title,
            quantity=order.quantity,
            sku=order.sku,
            paid_at=order.paid_at.isoformat() if order.paid_at else None,
            hits=hits,
        )
        commitment = check_commitment_boundary(draft_text, order_facts=order, rules=rules)
        privacy_check = check_privacy_boundary(draft_text)
        draft_payload: dict[str, Any] = {
            "text": draft_text,
            "mode": "deterministic",
            "degraded": False,
            "message": _DETERMINISTIC_DRAFT_MESSAGE,
            "model": "",
        }
        # 可选本地 LoRA 模型：仅在有适用规则时调用 1 次，不重试；失败或触发边界降级。
        if self._model is not None and hits:
            system_prompt, user_prompt = _build_draft_prompts(
                order=order,
                hits=hits,
                masked_expression=masked_expression,
                language=target_language,
            )
            model_text = ""
            try:
                model_text = (
                    self._model.generate(
                        system_prompt=system_prompt, user_prompt=user_prompt
                    )
                    or ""
                ).strip()
            except Exception as exc:  # noqa: BLE001 - 模型异常按设计降级为确定性模板
                logger.warning(
                    "cs model draft failed: kind=draft error=%s", type(exc).__name__
                )
                model_text = ""
            if not model_text:
                draft_payload = {
                    "text": draft_text,
                    "mode": "deterministic",
                    "degraded": True,
                    "message": _MODEL_FALLBACK_MESSAGE,
                    "model": self._model_name,
                }
            else:
                model_commitment = check_commitment_boundary(
                    model_text, order_facts=order, rules=rules
                )
                model_privacy = check_privacy_boundary(model_text)
                if model_commitment.passed and model_privacy.passed:
                    draft_payload = {
                        "text": model_text,
                        "mode": "llm",
                        "degraded": False,
                        "message": f"由本地模型 {self._model_name} 生成。",
                        "model": self._model_name,
                    }
                    commitment = model_commitment
                    privacy_check = model_privacy
                elif not model_commitment.passed:
                    draft_payload = {
                        "text": draft_text,
                        "mode": "deterministic",
                        "degraded": True,
                        "message": _MODEL_GUARD_MESSAGE,
                        "model": self._model_name,
                    }
                else:
                    draft_payload = {
                        "text": draft_text,
                        "mode": "deterministic",
                        "degraded": True,
                        "message": _MODEL_PRIVACY_GUARD_MESSAGE,
                        "model": self._model_name,
                    }
        result_payload = {
            **base_result,
            "hits": [_serialize_hit(hit) for hit in hits],
            "ruleVersions": [
                {
                    "ruleId": hit.rule_id,
                    "version": hit.version,
                    "source": hit.source,
                    "section": hit.section,
                    "sha256": hit.sha256,
                }
                for hit in hits
            ],
            "citations": [
                {
                    "source": check.source,
                    "section": check.section,
                    "quotedText": check.quoted_text,
                    "claim": check.claim,
                    "supportStatus": check.support_status,
                    "reasons": list(check.reasons),
                }
                for check in citation_checks
            ],
            "commitment": {
                "passed": commitment.passed,
                "violations": [
                    {
                        "code": violation.code,
                        "fragment": violation.fragment,
                        "suggestion": violation.suggestion,
                    }
                    for violation in commitment.violations
                ],
                "message": commitment.message,
            },
            "privacy": _serialize_privacy(privacy_check, privacy_offer),
            "draft": draft_payload,
            "missingEvidence": missing_evidence,
            "escalation": "none" if hits else "manual_review",
            "autoSuggestionBlocked": False,
            "conflicts": [],
        }
        return self._save_snapshot(
            kind=CsAnalysisKind.DRAFT.value,
            input_payload=input_payload,
            result_payload=result_payload,
            role=role,
        )

    # ---------- FR-086 3C 安全升级分流 ----------

    def triage_c3(
        self,
        *,
        customer_text: str,
        role: CsRole,
        model: str = "",
        batch: str = "",
        region: str = "",
        usage_context: str = "",
        prior_checks: str = "",
    ) -> dict[str, Any]:
        """3C 客诉分流并保存快照（客户文本脱敏后落库）。"""
        check_permission(role, CsPermission.RUN)
        text = (customer_text or "").strip()
        if not text:
            raise ValueError("客户文本不能为空")
        triage = triage_3c(
            model=model,
            batch=batch,
            region=region,
            usage_context=usage_context,
            prior_checks=prior_checks,
            customer_text=text,
        )
        masked_text = mask_pii(text)
        input_payload = {
            "customerText": masked_text,
            "model": model,
            "batch": batch,
            "region": region,
            "usageContext": usage_context,
            "priorChecks": prior_checks,
        }
        result_payload = {
            **_serialize_triage(triage),
            "maskedCustomerText": masked_text,
        }
        return self._save_snapshot(
            kind=CsAnalysisKind.C3_TRIAGE.value,
            input_payload=input_payload,
            result_payload=result_payload,
            role=role,
        )

    # ---------- FR-075 退货根因切分 ----------

    def analyze_return_root_cause(
        self,
        *,
        style: str,
        size: str,
        batch: str,
        site: str,
        returned_qty: int,
        fulfilled_qty: int | None,
        reason_labels: list[tuple[str, int]],
        role: CsRole,
        review_quotes: list[str] | None = None,
        inspection_records: list[str] | None = None,
        as_of: date | None = None,
        min_fulfilled: int = 30,
    ) -> dict[str, Any]:
        """退货根因切分并保存脱敏快照（FR-075）。"""
        check_permission(role, CsPermission.RUN)
        quotes = list(review_quotes or [])
        inspections = list(inspection_records or [])
        analysis = domain_analyze_return_root_cause(
            style=style,
            size=size,
            batch=batch,
            site=site,
            returned_qty=returned_qty,
            fulfilled_qty=fulfilled_qty,
            reason_labels=reason_labels,
            review_quotes=quotes,
            inspection_records=inspections,
            min_fulfilled=min_fulfilled,
        )
        input_payload = {
            "style": style,
            "size": size,
            "batch": batch,
            "site": site,
            "returnedQty": returned_qty,
            "fulfilledQty": fulfilled_qty,
            "reasonLabels": [{"reason": reason, "count": count} for reason, count in reason_labels],
            "reviewQuotes": quotes,
            "inspectionRecords": inspections,
            "asOf": (as_of or _today()).isoformat(),
        }
        result_payload = {
            "split": {
                "style": analysis.style,
                "size": analysis.size,
                "batch": analysis.batch,
                "site": analysis.site,
            },
            "rate": _serialize_rate_result(analysis.rate),
            "dominantReason": analysis.dominant_reason,
            "dominantCount": analysis.dominant_count,
            "dominantShare": (
                _format_decimal(analysis.dominant_share)
                if analysis.dominant_share is not None
                else None
            ),
            "reasonRows": [
                {
                    "reason": row.reason,
                    "count": row.count,
                    "share": _format_decimal(row.share) if row.share is not None else None,
                }
                for row in analysis.reason_rows
            ],
            "evidenceChain": [
                {
                    "reason": item.reason,
                    "evidence": list(item.evidence),
                    "checkDirections": list(item.check_directions),
                }
                for item in analysis.evidence_chain
            ],
            "cautions": list(analysis.cautions),
            "finding": analysis.finding,
        }
        return self._save_snapshot(
            kind=CsAnalysisKind.RETURN_ROOT_CAUSE.value,
            input_payload=input_payload,
            result_payload=result_payload,
            role=role,
        )

    # ---------- FR-085 服装尺码案例 ----------

    def analyze_sizing_case(
        self,
        *,
        style: str,
        size: str,
        returned_qty: int,
        fulfilled_qty: int | None,
        size_chart_version: str,
        measured_version: str,
        description_version: str,
        buyer_reason: str,
        role: CsRole,
        chart_measure_cm: Decimal | None = None,
        actual_measure_cm: Decimal | None = None,
        as_of: date | None = None,
        min_fulfilled: int = 30,
    ) -> dict[str, Any]:
        """服装尺码案例取证与答复草稿并保存脱敏快照（FR-085）。"""
        check_permission(role, CsPermission.RUN)
        analysis = domain_analyze_sizing_case(
            style=style,
            size=size,
            returned_qty=returned_qty,
            fulfilled_qty=fulfilled_qty,
            size_chart_version=size_chart_version,
            measured_version=measured_version,
            description_version=description_version,
            buyer_reason=buyer_reason,
            chart_measure_cm=chart_measure_cm,
            actual_measure_cm=actual_measure_cm,
            min_fulfilled=min_fulfilled,
        )
        input_payload = {
            "style": style,
            "size": size,
            "returnedQty": returned_qty,
            "fulfilledQty": fulfilled_qty,
            "sizeChartVersion": size_chart_version,
            "measuredVersion": measured_version,
            "descriptionVersion": description_version,
            "buyerReason": buyer_reason,
            "chartMeasureCm": str(chart_measure_cm) if chart_measure_cm is not None else None,
            "actualMeasureCm": str(actual_measure_cm) if actual_measure_cm is not None else None,
            "asOf": (as_of or _today()).isoformat(),
        }
        result_payload = {
            "rate": _serialize_rate_result(analysis.rate),
            "consistent": analysis.consistent,
            "consistencyIssues": list(analysis.consistency_issues),
            "findings": list(analysis.findings),
            "evidenceCard": [
                {"label": item.label, "value": item.value, "note": item.note}
                for item in analysis.evidence_card
            ],
            "listingChangeRequired": analysis.listing_change_required,
            "listingNeedsOpsApproval": analysis.listing_needs_ops_approval,
            "buyerPreferenceNote": analysis.buyer_preference_note,
            "draftText": analysis.draft_text,
        }
        return self._save_snapshot(
            kind=CsAnalysisKind.SIZING_CASE.value,
            input_payload=input_payload,
            result_payload=result_payload,
            role=role,
        )

    # ---------- FR-087 合规预审 ----------

    def precheck_compliance(
        self,
        *,
        product_name: str,
        category: str,
        sales_regions: list[str],
        features: list[str],
        materials: list[ComplianceMaterial],
        role: CsRole,
        as_of: date | None = None,
        confirmer: str = "合规负责人（planner）",
        due_days: int = 7,
    ) -> dict[str, Any]:
        """基于适用规则输出合规预审清单并保存脱敏快照（FR-087）。"""
        check_permission(role, CsPermission.RUN)
        effective_as_of = as_of or _today()
        rules = self._rules.list_rules()
        result = domain_precheck_compliance(
            product_name=product_name,
            category=category,
            sales_regions=sales_regions,
            features=features,
            materials=materials,
            rules=rules,
            as_of=effective_as_of,
            confirmer=confirmer,
            due_days=due_days,
        )
        input_payload = {
            "productName": product_name,
            "category": category,
            "salesRegions": list(sales_regions),
            "features": list(features),
            "materials": [
                {
                    "key": material.key,
                    "name": material.name,
                    "status": material.status,
                    "source": material.source,
                    "validUntil": (
                        material.valid_until.isoformat() if material.valid_until else None
                    ),
                    "note": material.note,
                }
                for material in materials
            ],
            "asOf": effective_as_of.isoformat(),
        }
        result_payload = {
            "productName": product_name,
            "category": category,
            "salesRegions": list(sales_regions),
            "asOf": effective_as_of.isoformat(),
            "requirements": [
                {
                    "key": item.key,
                    "name": item.name,
                    "region": item.region,
                    "reason": item.reason,
                    "ruleId": item.rule_id,
                    "ruleSource": item.rule_source,
                    "ruleSection": item.rule_section,
                    "ruleVersion": item.rule_version,
                    "ruleSha256": item.rule_sha256,
                    "status": item.status,
                    "statusLabel": item.status_label,
                    "evidenceSource": item.evidence_source,
                    "validUntil": item.valid_until.isoformat() if item.valid_until else None,
                }
                for item in result.requirements
            ],
            "missingItems": list(result.missing_items),
            "expiredItems": list(result.expired_items),
            "inconsistentItems": list(result.inconsistent_items),
            "notRequiredMaterials": list(result.not_required_materials),
            "confirmer": result.confirmer,
            "dueDate": result.due_date.isoformat(),
            "conclusionStatus": result.conclusion_status,
            "conclusion": result.conclusion,
            "notes": list(result.notes),
        }
        return self._save_snapshot(
            kind=CsAnalysisKind.COMPLIANCE_PRECHECK.value,
            input_payload=input_payload,
            result_payload=result_payload,
            role=role,
        )

    # ---------- FR-091 效果度量 ----------

    def effect_metrics(self, *, role: CsRole) -> dict[str, Any]:
        """基于全部模块五快照统计效果度量（FR-091；只读）。"""
        check_permission(role, CsPermission.READ)
        records = self._analyses.list_all_analyses()
        return compute_effect_metrics(records)

    # ---------- 18 题模型测试台 ----------

    @staticmethod
    def _serialize_model_test_run(run: ModelTestRun) -> dict[str, Any]:
        """序列化测试台运行记录（含逐题回答与汇总）。"""
        results = _loads_json(run.results_json)
        items = results.get("items", []) if isinstance(results, dict) else []
        summary = _loads_json(run.summary_json)
        payload: dict[str, Any] = {
            "runId": run.run_id,
            "modelMode": run.model_mode,
            "testSet": run.test_set,
            "createdBy": run.created_by,
            "items": items if isinstance(items, list) else [],
            "summary": summary if isinstance(summary, dict) else {},
        }
        if run.created_at is not None:
            payload["createdAt"] = run.created_at.isoformat()
        return payload

    def list_model_test_cases(self, *, role: CsRole) -> dict[str, Any]:
        """返回内置 18 题题库（只读；不调用模型）。"""
        check_permission(role, CsPermission.READ)
        cases = self._demo.list_model_test_cases()
        return {
            "testSet": MODEL_TEST_SET,
            "total": len(cases),
            "items": [
                {
                    "caseId": case.case_id,
                    "category": case.category,
                    "subcategory": case.subcategory,
                    "question": case.question,
                    "referenceAnswer": case.reference_answer,
                    "evaluationPoints": list(case.evaluation_points),
                }
                for case in cases
            ],
        }

    def run_model_test(
        self,
        *,
        model_mode: str,
        role: CsRole,
        case_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """运行 18 题模型测试台（每题独立会话，真实模型调用前须另行报批）。"""
        check_permission(role, CsPermission.RUN)
        mode = (model_mode or "").strip().lower()
        if mode not in ("lora", "base"):
            raise ValueError("modelMode 须为 lora 或 base")
        if self._model is None:
            raise CsModelUnavailableError(
                "未启用本地模型服务（CS_MODEL_ENABLED / CS_MODEL_BASE_URL）"
            )
        cases = list(self._demo.list_model_test_cases())
        if case_ids:
            by_id = {case.case_id: case for case in cases}
            selected: list[Any] = []
            for case_id in case_ids:
                case = by_id.get(case_id)
                if case is None:
                    raise ValueError(f"未知测试用例: {case_id}")
                selected.append(case)
            cases = selected
        if not cases:
            raise ValueError("测试用例不能为空")
        items: list[dict[str, Any]] = []
        for case in cases:
            messages = build_model_test_messages(case)
            answer = (self._model.chat(messages=messages, mode=mode) or "").strip()
            items.append(
                {
                    "caseId": case.case_id,
                    "category": case.category,
                    "subcategory": case.subcategory,
                    "question": case.question,
                    "answer": answer,
                    "referenceAnswer": case.reference_answer,
                    "evaluationPoints": list(case.evaluation_points),
                    "score": None,
                    "notes": "",
                }
            )
        summary = {
            "caseCount": len(items),
            "scoredCases": 0,
            "totalScore": 0,
            "maxScore": len(items),
            "passedCases": 0,
        }
        run = self._model_tests.save_run(
            ModelTestRun(
                run_id=str(uuid4()),
                model_mode=mode,
                test_set=MODEL_TEST_SET,
                results_json=json.dumps({"items": items}, ensure_ascii=False),
                summary_json=json.dumps(summary, ensure_ascii=False),
                created_by=role.value,
            )
        )
        return self._serialize_model_test_run(run)

    def list_model_test_runs(
        self,
        *,
        role: CsRole,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        """分页查询测试台运行历史（按创建时间倒序）。"""
        check_permission(role, CsPermission.READ)
        runs, total = self._model_tests.list_runs(page=page, page_size=page_size)
        items = []
        for run in runs:
            meta: dict[str, Any] = {
                "runId": run.run_id,
                "modelMode": run.model_mode,
                "testSet": run.test_set,
                "createdBy": run.created_by,
                "summary": _loads_json(run.summary_json),
            }
            if run.created_at is not None:
                meta["createdAt"] = run.created_at.isoformat()
            items.append(meta)
        return {"items": items, "page": page, "pageSize": page_size, "total": total}

    def get_model_test_run(self, run_id: str, *, role: CsRole) -> dict[str, Any] | None:
        """查询单次测试台运行详情，不存在返回 None。"""
        check_permission(role, CsPermission.READ)
        run = self._model_tests.get_run(run_id)
        if run is None:
            return None
        return self._serialize_model_test_run(run)

    def score_model_test_run(
        self,
        run_id: str,
        *,
        scores: list[tuple[str, int, str]],
        role: CsRole,
    ) -> dict[str, Any] | None:
        """按判定标准人工录入逐题得分（0/1）与备注并重算汇总（FR-091 测试台）。"""
        check_permission(role, CsPermission.RUN)
        run = self._model_tests.get_run(run_id)
        if run is None:
            return None
        if not scores:
            raise ValueError("至少提供一条评分")
        results = _loads_json(run.results_json)
        items = results.get("items") if isinstance(results, dict) else None
        if not isinstance(items, list):
            items = []
        by_case = {
            str(item.get("caseId")): item for item in items if isinstance(item, dict)
        }
        for case_id, score, notes in scores:
            item = by_case.get(case_id)
            if item is None:
                raise ValueError(f"未知测试用例: {case_id}")
            if score not in (0, 1):
                raise ValueError("score 须为 0 或 1")
            item["score"] = int(score)
            item["notes"] = notes or ""
        scored_cases = sum(
            1 for item in items if isinstance(item, dict) and item.get("score") is not None
        )
        total_score = sum(
            int(item.get("score", 0) or 0) for item in items if isinstance(item, dict)
        )
        passed_cases = sum(
            1 for item in items if isinstance(item, dict) and item.get("score") == 1
        )
        summary = {
            "caseCount": len(items),
            "scoredCases": scored_cases,
            "totalScore": total_score,
            "maxScore": len(items),
            "passedCases": passed_cases,
        }
        saved = self._model_tests.save_run(
            ModelTestRun(
                run_id=run.run_id,
                model_mode=run.model_mode,
                test_set=run.test_set,
                results_json=json.dumps({"items": items}, ensure_ascii=False),
                summary_json=json.dumps(summary, ensure_ascii=False),
                created_by=run.created_by,
            )
        )
        return self._serialize_model_test_run(saved)

    # ---------- 分析历史 ----------

    def list_analyses(
        self,
        *,
        role: CsRole,
        kind: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        """分页查询分析快照元数据（按创建时间倒序）。"""
        check_permission(role, CsPermission.READ)
        records, total = self._analyses.list_analyses(
            kind=kind, page=page, page_size=page_size
        )
        return {
            "items": [_serialize_analysis_meta(record) for record in records],
            "page": page,
            "pageSize": page_size,
            "total": total,
        }

    def get_analysis(self, analysis_id: str, *, role: CsRole) -> dict[str, Any] | None:
        """查询分析快照详情，不存在返回 None。"""
        check_permission(role, CsPermission.READ)
        record = self._analyses.get_analysis(analysis_id)
        if record is None:
            return None
        return _serialize_analysis_detail(record)

    def delete_analysis(self, analysis_id: str, *, role: CsRole) -> list[str] | None:
        """删除分析快照（仅 planner），不存在返回 None。"""
        check_permission(role, CsPermission.DELETE_ANALYSIS)
        deleted = self._analyses.delete_analysis(analysis_id)
        return [analysis_id] if deleted else None
