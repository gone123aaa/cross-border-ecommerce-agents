"""广告与经营 HTTP 路由（P0）：广告分析创建、历史列表与详情。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from contexts.ads_operations.application.service import AdsOperationsService
from contexts.ads_operations.domain.models import AdsPermission, AdsRole
from contexts.ads_operations.interface.dependencies import (
    AdsOperationsContainer,
    get_container,
    get_service,
    require_permission,
    translate_domain_errors,
)
from contexts.ads_operations.interface.schemas import (
    AnalysisCreateRequest,
    DecisionRequest,
    DrilldownRequest,
    ExperimentCreateRequest,
    ExperimentDecisionRequest,
    serialize_analysis_run,
    serialize_experiment,
    serialize_explanation,
)
from shared.common.exception.base import NotFoundError
from shared.infrastructure.web.response import ok

router = APIRouter(prefix="/api/v1/ads-operations", tags=["ads-operations"])

_READ = Depends(require_permission(AdsPermission.READ))
_RUN = Depends(require_permission(AdsPermission.RUN))
_APPROVE = Depends(require_permission(AdsPermission.APPROVE))
_DELETE = Depends(require_permission(AdsPermission.DELETE_ANALYSIS))


@router.post("/analyses")
def create_analysis(
    body: AnalysisCreateRequest | None = None,
    role: AdsRole = _RUN,
    container: AdsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """执行一次广告分析并保存快照（实时读取 ERP ad-traffic / ad-report）。"""
    request_body = body or AnalysisCreateRequest()
    with translate_domain_errors():
        with container.session_factory() as session:
            service = container.service(
                session, demo_simulation=request_body.demo_data
            )
            run = service.analyze(request_body.to_query(), role=role)
        return ok(serialize_analysis_run(run))


@router.get("/overview")
def get_overview(
    demoData: bool | None = Query(default=None, alias="demoData"),
    role: AdsRole = _READ,
    container: AdsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """广告经营总览：ERP 全局汇总（曝光/点击/CTR 与来源记录数）。"""
    with translate_domain_errors():
        with container.session_factory() as session:
            service = container.service(session, demo_simulation=demoData)
            data = service.get_overview(role=role)
        return ok(data)


@router.get("/campaigns")
def list_campaigns(
    limit: int = Query(default=100, ge=1, le=100),
    demoData: bool | None = Query(default=None, alias="demoData"),
    role: AdsRole = _READ,
    container: AdsOperationsContainer = Depends(get_container),
) -> dict[str, Any]:
    """ERP 广告活动列表（ad-traffic 第一页按活动 ID 去重）。"""
    with translate_domain_errors():
        with container.session_factory() as session:
            service = container.service(session, demo_simulation=demoData)
            data = service.list_campaigns(role=role, limit=limit)
        return ok(data)


@router.get("/analyses")
def list_analyses(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100, alias="pageSize"),
    role: AdsRole = _READ,
    service: AdsOperationsService = Depends(get_service),
) -> dict[str, Any]:
    """分页查询广告分析历史（按创建时间倒序）。"""
    with translate_domain_errors():
        result = service.list_analyses(role=role, page=page, page_size=page_size)
        return ok(result)


@router.get("/analyses/{analysisId}")
def get_analysis(
    analysisId: str,
    role: AdsRole = _READ,
    service: AdsOperationsService = Depends(get_service),
) -> dict[str, Any]:
    """查询广告分析/决策快照详情。"""
    with translate_domain_errors():
        run = service.get_analysis(analysisId, role=role)
    if run is None:
        raise NotFoundError("分析记录不存在")
    return ok(serialize_analysis_run(run))


@router.delete("/analyses/{analysisId}")
def delete_analysis(
    analysisId: str,
    role: AdsRole = _DELETE,
    service: AdsOperationsService = Depends(get_service),
) -> dict[str, Any]:
    """删除广告分析历史记录及其下钻/决策子记录（仅 planner）。"""
    with translate_domain_errors():
        deleted_ids = service.delete_analysis(analysisId, role=role)
    if deleted_ids is None:
        raise NotFoundError("分析记录不存在")
    return ok(
        {
            "analysisId": analysisId,
            "deleted": True,
            "deletedIds": deleted_ids,
            "deletedCount": len(deleted_ids),
        }
    )


@router.post("/analyses/{analysisId}/drilldown")
def drilldown_analysis(
    analysisId: str,
    body: DrilldownRequest,
    role: AdsRole = _RUN,
    service: AdsOperationsService = Depends(get_service),
) -> dict[str, Any]:
    """保持原筛选条件切换到目标维度下钻，并保存新的下钻快照。"""
    with translate_domain_errors():
        run = service.drilldown(analysisId, dimension=body.dimension, role=role)
        return ok(serialize_analysis_run(run))


@router.post("/analyses/{analysisId}/decision")
def create_decision(
    analysisId: str,
    body: DecisionRequest | None = None,
    role: AdsRole = _RUN,
    service: AdsOperationsService = Depends(get_service),
) -> dict[str, Any]:
    """基于分析快照生成诊断方向与经营模式决策并保存决策快照。"""
    request_body = body or DecisionRequest()
    with translate_domain_errors():
        run = service.build_decision(
            analysisId,
            role=role,
            operating_mode=request_body.operating_mode,
            pre_ad_contribution_rate=request_body.pre_ad_contribution_rate,
            available_stock=request_body.available_stock,
            daily_sales=request_body.daily_sales,
            available_days=request_body.available_days,
            replenish_eta=request_body.replenish_eta,
            as_of=request_body.as_of,
            brand_terms=request_body.brand_terms,
            search_terms=request_body.search_terms,
            competitor_terms=request_body.competitor_terms,
            restricted_terms=request_body.restricted_terms,
            product_fit_notes=request_body.product_fit_notes,
            owner=request_body.owner,
        )
        return ok(serialize_analysis_run(run))


@router.post("/analyses/{analysisId}/explain")
def explain_analysis(
    analysisId: str,
    role: AdsRole = _RUN,
    service: AdsOperationsService = Depends(get_service),
) -> dict[str, Any]:
    """生成并保存解释：默认确定性模板；启用 LLM 时仅润色，不修改数字。"""
    with translate_domain_errors():
        explanation = service.explain_analysis(analysisId, role=role)
        return ok(serialize_explanation(analysisId, explanation))


@router.post("/experiments")
def create_experiment(
    body: ExperimentCreateRequest,
    role: AdsRole = _RUN,
    service: AdsOperationsService = Depends(get_service),
) -> dict[str, Any]:
    """创建单变量广告实验单（pending_approval；不执行真实广告修改）。"""
    with translate_domain_errors():
        experiment = service.create_experiment(
            role=role,
            object_type=body.object_type,
            object_key=body.object_key,
            campaign_id=body.campaign_id,
            current_state=body.current_state,
            change_factor=body.change_factor,
            primary_change=body.primary_change,
            primary_metric=body.primary_metric,
            guardrail_metrics=body.guardrail_metrics,
            budget_cap_cents=body.budget_cap_cents,
            stop_line=body.stop_line,
            owner=body.owner,
            rollback_action=body.rollback_action,
            reason=body.reason,
            observation_window=body.observation_window,
            interference_notes=body.interference_notes,
            observation_limits=body.observation_limits,
        )
        return ok(serialize_experiment(experiment))


@router.get("/experiments")
def list_experiments(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100, alias="pageSize"),
    role: AdsRole = _READ,
    service: AdsOperationsService = Depends(get_service),
) -> dict[str, Any]:
    """分页查询广告实验单（按创建时间倒序）。"""
    with translate_domain_errors():
        page_result = service.list_experiments(role=role, page=page, page_size=page_size)
        return ok(
            {
                "items": [serialize_experiment(item) for item in page_result["items"]],
                "total": page_result["total"],
                "page": page_result["page"],
                "pageSize": page_result["pageSize"],
            }
        )


@router.get("/experiments/{experimentId}")
def get_experiment(
    experimentId: str,
    role: AdsRole = _READ,
    service: AdsOperationsService = Depends(get_service),
) -> dict[str, Any]:
    """查询广告实验单详情。"""
    with translate_domain_errors():
        experiment = service.get_experiment(experimentId, role=role)
    if experiment is None:
        raise NotFoundError("实验单不存在")
    return ok(serialize_experiment(experiment))


@router.post("/experiments/{experimentId}/approve")
def approve_experiment(
    experimentId: str,
    body: ExperimentDecisionRequest | None = None,
    role: AdsRole = _APPROVE,
    service: AdsOperationsService = Depends(get_service),
) -> dict[str, Any]:
    """planner 审批通过实验单（只改本地状态，不执行广告修改）。"""
    request_body = body or ExperimentDecisionRequest()
    with translate_domain_errors():
        experiment = service.decide_experiment(
            experimentId, approve=True, note=request_body.note, role=role
        )
        return ok(serialize_experiment(experiment))


@router.post("/experiments/{experimentId}/reject")
def reject_experiment(
    experimentId: str,
    body: ExperimentDecisionRequest | None = None,
    role: AdsRole = _APPROVE,
    service: AdsOperationsService = Depends(get_service),
) -> dict[str, Any]:
    """planner 驳回实验单（只改本地状态）。"""
    request_body = body or ExperimentDecisionRequest()
    with translate_domain_errors():
        experiment = service.decide_experiment(
            experimentId, approve=False, note=request_body.note, role=role
        )
        return ok(serialize_experiment(experiment))


@router.post("/experiments/{experimentId}/execute")
def execute_experiment(
    experimentId: str,
    role: AdsRole = _READ,
    service: AdsOperationsService = Depends(get_service),
) -> dict[str, Any]:
    """尝试执行实验单：任何状态都拒绝（未审批拒绝执行；平台不执行真实广告修改）。

    服务层 attempt_execute_experiment 恒抛 AdModificationRefusedError（经翻译为 409），
    本路由不存在成功返回分支。
    """
    with translate_domain_errors():
        service.attempt_execute_experiment(experimentId, role=role)
