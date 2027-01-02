"""客服、退货与合规知识 HTTP 路由（P0）。

覆盖 FR-076 退货率、FR-074 售后四数字、FR-073 RMA、FR-080 知识检索、
FR-083/081/082/084/086/088 客服草稿与 3C 分流、以及分析快照历史。
"""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query

from contexts.cs_operations.domain.models import CsPermission, CsRole
from contexts.cs_operations.interface.dependencies import (
    CsOperationsContainer,
    get_container,
    require_permission,
    translate_domain_errors,
)
from contexts.cs_operations.interface.schemas import (
    AfterSalesSummaryRequest,
    C3TriageRequest,
    CompliancePrecheckRequest,
    DraftCreateRequest,
    KnowledgeSearchRequest,
    ModelTestRunRequest,
    ModelTestScoreRequest,
    ReturnRateRequest,
    ReturnRootCauseRequest,
    SizingCaseRequest,
)
from shared.common.exception.base import NotFoundError
from shared.infrastructure.web.response import ok

router = APIRouter(prefix="/api/v1/cs-operations", tags=["cs-operations"])

_READ = Depends(require_permission(CsPermission.READ))
_RUN = Depends(require_permission(CsPermission.RUN))
_DELETE = Depends(require_permission(CsPermission.DELETE_ANALYSIS))


@router.post("/returns/rate")
def compute_return_rate(
    body: ReturnRateRequest,
    role: CsRole = _RUN,
    container: CsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """计算数量退货率并保存快照（FR-076；分母缺失标未知，低样本保护）。"""
    with translate_domain_errors():
        with container.session_factory() as session:
            service = container.service(session)
            data = service.compute_return_rate(
                returned_qty=body.returned_qty,
                fulfilled_qty=body.fulfilled_qty,
                role=role,
                sku=body.sku,
                style=body.style,
                size=body.size,
                batch=body.batch,
                site=body.site,
                window=body.window,
                as_of=body.as_of,
            )
        return ok(data)


@router.post("/after-sales/summary")
def summarize_after_sales(
    body: AfterSalesSummaryRequest | None = None,
    role: CsRole = _RUN,
    container: CsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """售后四数字汇总并保存快照（FR-074；未传来源事实时使用演示种子）。"""
    request_body = body or AfterSalesSummaryRequest()
    with translate_domain_errors():
        facts = request_body.to_facts()
        with container.session_factory() as session:
            service = container.service(session)
            data = service.summarize_after_sales(facts=facts, role=role)
        return ok(data)


@router.get("/rma")
def list_rma(
    role: CsRole = _READ,
    container: CsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """列出 RMA 退货记录（含阶段校验结论与脱敏订单号）。"""
    with translate_domain_errors():
        with container.session_factory() as session:
            service = container.service(session)
            data = service.list_rma(role=role)
        return ok(data)


@router.get("/rma/{rmaId}")
def get_rma(
    rmaId: str,
    role: CsRole = _READ,
    container: CsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """查询单条 RMA 退货记录与阶段校验结论。"""
    with translate_domain_errors():
        with container.session_factory() as session:
            service = container.service(session)
            data = service.get_rma(rmaId, role=role)
        return ok(data)


@router.post("/knowledge/search")
def search_knowledge(
    body: KnowledgeSearchRequest,
    role: CsRole = _READ,
    container: CsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """本地确定性知识检索（FR-080/FR-079：返回命中、校验结论与规则冲突）。"""
    with translate_domain_errors():
        with container.session_factory() as session:
            service = container.service(session)
            data = service.search_knowledge(
                query=body.query,
                role=role,
                region=body.region,
                category=body.category,
                as_of=body.as_of,
                limit=body.limit,
            )
        return ok(data)


@router.get("/knowledge/status")
def knowledge_status(
    asOf: date | None = Query(default=None, alias="asOf"),
    role: CsRole = _READ,
    container: CsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """返回本地知识库状态（来源数、切片数、状态分布与角色可检索切片）。"""
    with translate_domain_errors():
        with container.session_factory() as session:
            service = container.service(session)
            data = service.knowledge_status(role=role, as_of=asOf)
        return ok(data)


@router.post("/drafts")
def create_draft(
    body: DraftCreateRequest,
    role: CsRole = _RUN,
    container: CsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """生成带来源客服草稿并做引用支持性/承诺边界/注入防护/脱敏核验（FR-081~084/088）。"""
    with translate_domain_errors():
        with container.session_factory() as session:
            service = container.service(session)
            data = service.generate_draft(
                order_no=body.order_no,
                customer_expression=body.customer_expression,
                role=role,
                as_of=body.as_of,
                region=body.region,
                category=body.category,
                language=body.language,
            )
        return ok(data)


@router.post("/c3/triage")
def c3_triage(
    body: C3TriageRequest,
    role: CsRole = _RUN,
    container: CsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """3C 客诉按兼容/故障/安全分流并保存快照（FR-086）。"""
    with translate_domain_errors():
        with container.session_factory() as session:
            service = container.service(session)
            data = service.triage_c3(
                customer_text=body.customer_text,
                role=role,
                model=body.model,
                batch=body.batch,
                region=body.region,
                usage_context=body.usage_context,
                prior_checks=body.prior_checks,
            )
        return ok(data)


@router.post("/returns/root-cause")
def analyze_return_root_cause(
    body: ReturnRootCauseRequest,
    role: CsRole = _RUN,
    container: CsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """退货根因切分：按款式/尺码/批次/站点切分并生成评论与检验证据链（FR-075）。"""
    with translate_domain_errors():
        with container.session_factory() as session:
            service = container.service(session)
            data = service.analyze_return_root_cause(
                style=body.style,
                size=body.size,
                batch=body.batch,
                site=body.site,
                returned_qty=body.returned_qty,
                fulfilled_qty=body.fulfilled_qty,
                reason_labels=[(item.reason, item.count) for item in body.reason_labels],
                role=role,
                review_quotes=body.review_quotes,
                inspection_records=body.inspection_records,
                as_of=body.as_of,
            )
        return ok(data)


@router.post("/sizing/case")
def analyze_sizing_case(
    body: SizingCaseRequest,
    role: CsRole = _RUN,
    container: CsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """服装尺码案例处理：版本一致性核对、纺织取证卡与答复草稿（FR-085）。"""
    with translate_domain_errors():
        with container.session_factory() as session:
            service = container.service(session)
            data = service.analyze_sizing_case(
                style=body.style,
                size=body.size,
                returned_qty=body.returned_qty,
                fulfilled_qty=body.fulfilled_qty,
                size_chart_version=body.size_chart_version,
                measured_version=body.measured_version,
                description_version=body.description_version,
                buyer_reason=body.buyer_reason,
                role=role,
                chart_measure_cm=body.chart_measure_cm,
                actual_measure_cm=body.actual_measure_cm,
                as_of=body.as_of,
            )
        return ok(data)


@router.post("/compliance/precheck")
def precheck_compliance(
    body: CompliancePrecheckRequest,
    role: CsRole = _RUN,
    container: CsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """合规预审：按产品特征与销售地区列出材料清单、缺失/冲突/过期并交人工确认（FR-087）。"""
    with translate_domain_errors():
        with container.session_factory() as session:
            service = container.service(session)
            data = service.precheck_compliance(
                product_name=body.product_name,
                category=body.category,
                sales_regions=body.sales_regions,
                features=body.features,
                materials=[item.to_domain() for item in body.materials],
                role=role,
                as_of=body.as_of,
            )
        return ok(data)


@router.get("/analyses")
def list_analyses(
    kind: str | None = Query(default=None, max_length=32),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100, alias="pageSize"),
    role: CsRole = _READ,
    container: CsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """分页查询模块五分析快照历史（按创建时间倒序）。"""
    with translate_domain_errors():
        with container.session_factory() as session:
            service = container.service(session)
            data = service.list_analyses(
                role=role, kind=kind, page=page, page_size=page_size
            )
        return ok(data)


@router.get("/analyses/{analysisId}")
def get_analysis(
    analysisId: str,
    role: CsRole = _READ,
    container: CsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """查询模块五分析快照详情（含脱敏输入与结果 JSON）。"""
    with translate_domain_errors():
        with container.session_factory() as session:
            service = container.service(session)
            data = service.get_analysis(analysisId, role=role)
        if data is None:
            raise NotFoundError("分析记录不存在")
        return ok(data)


@router.delete("/analyses/{analysisId}")
def delete_analysis(
    analysisId: str,
    role: CsRole = _DELETE,
    container: CsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """删除模块五分析快照（仅 planner）。"""
    with translate_domain_errors():
        with container.session_factory() as session:
            service = container.service(session)
            deleted = service.delete_analysis(analysisId, role=role)
        if deleted is None:
            raise NotFoundError("分析记录不存在")
        return ok({"deleted": deleted})

@router.get("/metrics")
def effect_metrics(
    role: CsRole = _READ,
    container: CsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """效果度量（FR-091）：引用通过率、转人工率、越权承诺拦截与敏感泄露复扫统计。"""
    with translate_domain_errors():
        with container.session_factory() as session:
            service = container.service(session)
            data = service.effect_metrics(role=role)
        return ok(data)


@router.get("/model-tests/cases")
def list_model_test_cases(
    role: CsRole = _READ,
    container: CsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """返回内置 18 题模型测试台题库（只读，不调用模型）。"""
    with translate_domain_errors():
        with container.session_factory() as session:
            service = container.service(session)
            data = service.list_model_test_cases(role=role)
        return ok(data)


@router.post("/model-tests/runs")
def create_model_test_run(
    body: ModelTestRunRequest,
    role: CsRole = _RUN,
    container: CsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """运行模型测试台（lora/base，每题独立会话；未启用本地模型服务返回 409）。"""
    with translate_domain_errors():
        with container.session_factory() as session:
            service = container.service(session)
            data = service.run_model_test(
                model_mode=body.model_mode, role=role, case_ids=body.case_ids
            )
        return ok(data)


@router.get("/model-tests/runs")
def list_model_test_runs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100, alias="pageSize"),
    role: CsRole = _READ,
    container: CsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """分页查询模型测试台运行历史（按创建时间倒序）。"""
    with translate_domain_errors():
        with container.session_factory() as session:
            service = container.service(session)
            data = service.list_model_test_runs(role=role, page=page, page_size=page_size)
        return ok(data)


@router.get("/model-tests/runs/{runId}")
def get_model_test_run(
    runId: str,
    role: CsRole = _READ,
    container: CsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """查询单次测试台运行详情（逐题回答、参考回答、考察点与评分）。"""
    with translate_domain_errors():
        with container.session_factory() as session:
            service = container.service(session)
            data = service.get_model_test_run(runId, role=role)
        if data is None:
            raise NotFoundError("测试台运行记录不存在")
        return ok(data)


@router.post("/model-tests/runs/{runId}/score")
def score_model_test_run(
    runId: str,
    body: ModelTestScoreRequest,
    role: CsRole = _RUN,
    container: CsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """逐题人工录入测试台得分（0/1）与备注并重算汇总。"""
    with translate_domain_errors():
        with container.session_factory() as session:
            service = container.service(session)
            data = service.score_model_test_run(
                runId,
                scores=[(item.case_id, item.score, item.notes) for item in body.items],
                role=role,
            )
        if data is None:
            raise NotFoundError("测试台运行记录不存在")
        return ok(data)
