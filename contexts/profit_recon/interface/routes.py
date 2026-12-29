"""利润与对账六条受保护路由：分析、历史、详情、解释、财务确认与回刷。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from contexts.profit_recon.domain.models import AnalysisRecord, SensitivityAdjustment
from contexts.profit_recon.interface.dependencies import (
    ProfitReconContainer,
    get_container,
    require_permission,
)
from contexts.profit_recon.interface.schemas import (
    AnalysisQuery,
    AnalysisRequest,
    AnalysisResponse,
    ConfirmRequest,
    EmptyAction,
    HistoryResponse,
)
from shared.infrastructure.security.auth_service import CurrentUser
from shared.infrastructure.web.response import ok

router = APIRouter(prefix="/api/v1/profit-recon/analyses", tags=["利润与对账"])
Container = Annotated[ProfitReconContainer, Depends(get_container)]
Runner = Annotated[CurrentUser, Depends(require_permission("run"))]
Reader = Annotated[CurrentUser, Depends(require_permission("read"))]
Deleter = Annotated[CurrentUser, Depends(require_permission("delete_analysis"))]


def _snapshot(record: AnalysisRecord) -> dict:
    """将快照放入统一响应封套。

    Args:
        record: 应用层返回的快照。
    Returns:
        带 traceId 的 camelCase 响应。
    """
    return ok(AnalysisResponse.model_validate(record).model_dump(mode="json", by_alias=True))


@router.post("")
def run_analysis(body: AnalysisRequest, user: Runner, container: Container) -> dict:
    """按指定类型发起分析。

    Args:
        body: 分析类型、SKU 和可选日期区间。
        user: 有运行权限的账号。
        container: 请求服务容器。
    Returns:
        新建快照。
    Raises:
        BadRequestError: 范围超限或数据口径非法。
        InternalError: ERP 取数失败。
    """
    start, end = body.period(container.today(), container.settings.profit_bridge_default_days)
    with container.service(demo_simulation=body.demo_data) as service:
        if body.analysis_type == "sensitivity":
            adjustments = (
                [
                    SensitivityAdjustment(factor=item.factor, delta=item.delta)
                    for item in body.adjustments
                ]
                if body.adjustments is not None
                else None
            )
            return _snapshot(
                service.run_sensitivity(
                    skus=body.skus,
                    start=start,
                    end=end,
                    adjustments=adjustments,
                    actor=user.username,
                )
            )
        run = (
            service.run_profit_bridge
            if body.analysis_type == "profit_bridge"
            else service.run_reconciliation
        )
        return _snapshot(run(skus=body.skus, start=start, end=end, actor=user.username))


@router.get("")
def list_analyses(
    query: Annotated[AnalysisQuery, Query()], user: Reader, container: Container
) -> dict:
    """分页读取分析历史。

    Args:
        query: 可选类型与分页参数。
        user: 已通过读取权限校验的账号。
        container: 请求服务容器。
    Returns:
        按创建时间倒序的快照页。
    """
    with container.service() as service:
        page = service.list_analyses(
            analysis_type=query.analysisType, page=query.page, page_size=query.pageSize
        )
        return ok(HistoryResponse.model_validate(page).model_dump(mode="json", by_alias=True))


@router.get("/{analysisId}")
def get_analysis(analysisId: str, user: Reader, container: Container) -> dict:
    """按版本 ID 读取详情。

    Args:
        analysisId: 快照 ID。
        user: 有读取权限的账号。
        container: 请求服务容器。
    Returns:
        指定版本快照。
    Raises:
        NotFoundError: 快照不存在。
    """
    with container.service() as service:
        return _snapshot(service.get_analysis(analysisId))


@router.post("/{analysisId}/explain")
def explain_analysis(
    analysisId: str, user: Runner, container: Container, body: EmptyAction | None = None
) -> dict:
    """生成并保存解释；模型不可用时使用确定性结果。

    Args:
        analysisId: 快照 ID。
        user: 有运行权限的账号。
        container: 请求服务容器。
        body: 可省略的空对象。
    Returns:
        含解释的快照。
    Raises:
        NotFoundError: 快照不存在。
    """
    with container.service(explain=True) as service:
        return _snapshot(service.explain_analysis(analysisId, actor=user.username))


@router.post("/{analysisId}/confirm")
def confirm_analysis(
    analysisId: str,
    user: Annotated[CurrentUser, Depends(require_permission("confirm"))],
    container: Container,
    body: ConfirmRequest | None = None,
) -> dict:
    """保存财务确认，不重算、不改账。

    Args:
        analysisId: 快照 ID。
        user: 有确认权限的账号。
        container: 请求服务容器。
        body: 可选确认备注。
    Returns:
        含财务确认的快照。
    Raises:
        NotFoundError: 快照不存在。
    """
    with container.service() as service:
        return _snapshot(
            service.confirm_analysis(
                analysisId,
                actor=user.username,
                note=body.note if body else "",
                confirmed_hypothesis_keys=body.confirmed_hypothesis_keys if body else None,
            )
        )


@router.delete("/{analysisId}")
def delete_analysis(
    analysisId: str,
    user: Deleter,
    container: Container,
) -> dict:
    """删除一条分析历史及其整条回刷版本链（仅 planner）。

    Args:
        analysisId: 快照 ID。
        user: 有 delete_analysis 权限的账号（仅 planner）。
        container: 请求服务容器。
    Returns:
        删除结果（analysisId、deleted、deletedIds、deletedCount）。
    Raises:
        NotFoundError: 快照不存在。
    """
    with container.service() as service:
        deleted_ids = service.delete_analysis(analysisId)
    return ok(
        {
            "analysisId": analysisId,
            "deleted": True,
            "deletedIds": deleted_ids,
            "deletedCount": len(deleted_ids),
        }
    )


@router.post("/{analysisId}/refresh")
def refresh_analysis(
    analysisId: str,
    user: Annotated[CurrentUser, Depends(require_permission("manage_versions"))],
    container: Container,
    body: EmptyAction | None = None,
) -> dict:
    """按原参数回刷并保存新版本。

    Args:
        analysisId: 原快照 ID。
        user: 有版本管理权限的账号。
        container: 请求服务容器。
        body: 可省略的空对象。
    Returns:
        带对比摘要的新快照。
    Raises:
        NotFoundError: 原快照不存在。
        BadRequestError: 参数无效或超过限制。
        InternalError: ERP 取数失败。
    """
    with container.service() as service:
        return _snapshot(service.refresh_analysis(analysisId, actor=user.username))
