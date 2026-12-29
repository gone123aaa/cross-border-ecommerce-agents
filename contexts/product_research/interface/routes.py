"""选品调研 HTTP 路由：发起调研、分页列表、运行详情与缓存管理。

所有路由挂在 `/api/v1/product-research` 前缀下，登录后按 RBAC 角色校验权限
（查看所有角色、发起仅 planner/buyer、强制刷新与缓存清理仅 planner），返回统一
`ok(...)` 响应结构；领域异常经 `translate_domain_errors()` 转为统一错误。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, Path, Query

from contexts.product_research.application.service import (
    ProductResearchService,
    ResearchRunPlan,
    mark_run_failed,
)
from contexts.product_research.domain.models import Permission, Role
from contexts.product_research.domain.rules import ensure_permission
from contexts.product_research.infrastructure.repositories import (
    SqlResearchRunRepository,
)
from contexts.product_research.interface.dependencies import (
    ProductResearchContainer,
    get_product_research,
    get_service,
    require_permission,
    translate_domain_errors,
)
from contexts.product_research.interface.schemas import (
    ResearchRunCreateRequest,
    serialize_cache_stats,
    serialize_run_detail,
    serialize_run_page,
)
from shared.common.exception.base import NotFoundError
from shared.infrastructure.security.auth_service import CurrentUser
from shared.infrastructure.security.dependency import get_current_user
from shared.infrastructure.web.response import ok

router = APIRouter(prefix="/api/v1/product-research", tags=["product-research"])

# RBAC 权限依赖：查看三角色均可；发起调研仅 planner/buyer；缓存管理仅 planner。
_READ = Depends(require_permission(Permission.READ))
_RUN = Depends(require_permission(Permission.RUN))
_MANAGE_CACHE = Depends(require_permission(Permission.MANAGE_CACHE))


def _pagination(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100, alias="pageSize"),
) -> tuple[int, int]:
    """解析通用分页参数。

    Args:
        page: 页码（从 1 开始）。
        page_size: 每页条数（1~100）。

    Returns:
        (页码, 每页条数) 元组。
    """
    return page, page_size


def _queue_research_run(
    background_tasks: BackgroundTasks,
    container: ProductResearchContainer,
    run_id: str,
    plan: ResearchRunPlan,
) -> None:
    """把调研运行加入 FastAPI 后台任务，用独立会话执行并逐步写库。"""

    def _execute_background() -> None:
        """后台任务：使用独立会话执行编排并更新终态与缓存。

        服务/编排器构建或执行逸出异常时，改用全新独立会话兜底标记 failed，
        不依赖可能已被污染/回滚的原会话，避免记录卡 running 直到重启清理。
        """
        with container.session_factory() as session:
            try:
                service = container.service(session)
                service.execute_run(run_id, plan)
            except Exception as exc:
                with container.session_factory() as fresh_session:
                    mark_run_failed(
                        SqlResearchRunRepository(fresh_session), run_id, exc
                    )

    background_tasks.add_task(_execute_background)


@router.post("/runs")
def create_run(
    background_tasks: BackgroundTasks,
    body: ResearchRunCreateRequest,
    role: Role = _RUN,
    user: CurrentUser = Depends(get_current_user),
    service: ProductResearchService = Depends(get_service),
    container: ProductResearchContainer = Depends(get_product_research),
) -> dict[str, Any]:
    """创建一次选品调研：缓存命中同步返回 completed，未命中返回 running 并后台执行。

    Args:
        background_tasks: FastAPI 后台任务集合。
        body: 发起参数（query、可选 marketplace/language/forceRefresh 与 additionalParams）。
        role: 通过 run 权限校验的角色（planner/buyer）。
        user: 当前登录用户（记录发起人）。
        service: 请求级选品调研应用服务。
        container: 选品调研容器（后台任务用独立会话执行编排）。

    Returns:
        统一响应包装的运行详情：缓存命中为 completed，否则为新建 running 记录（steps 为空）。

    Raises:
        ForbiddenError: 非 planner 请求 forceRefresh=true。
    """
    with translate_domain_errors():
        if body.force_refresh:
            ensure_permission(role, Permission.MANAGE_CACHE)
        record, plan = service.start_run(
            query=body.query,
            marketplace=body.marketplace,
            language=body.language,
            created_by=user.username,
            force_refresh=body.force_refresh,
            data_source=body.data_source,
            steps=body.steps,
            overseas_sources=body.overseas_sources,
            additional_params=body.additional_params,
        )
    if plan is not None:
        _queue_research_run(background_tasks, container, record.run_id, plan)
    return ok(serialize_run_detail(record))


@router.get("/runs")
def list_runs(
    pagination: tuple[int, int] = Depends(_pagination),
    _role: Role = _READ,
    service: ProductResearchService = Depends(get_service),
) -> dict[str, Any]:
    """按创建时间倒序分页返回运行摘要列表。

    Args:
        pagination: 分页参数（page、pageSize）。
        _role: 通过只读权限校验的角色（未使用）。
        service: 请求级选品调研应用服务。

    Returns:
        统一响应包装的分页运行摘要。
    """
    page, page_size = pagination
    with translate_domain_errors():
        items, total = service.list_runs(page=page, page_size=page_size)
    return ok(
        serialize_run_page(items, total=total, page=page, page_size=page_size)
    )


@router.get("/runs/{runId}")
def get_run(
    runId: str = Path(min_length=1),
    _role: Role = _READ,
    service: ProductResearchService = Depends(get_service),
) -> dict[str, Any]:
    """返回运行详情：摘要、意图结果、步骤快照、报告或回答。

    Args:
        runId: 运行 ID。
        _role: 通过只读权限校验的角色（未使用）。
        service: 请求级选品调研应用服务。

    Returns:
        统一响应包装的运行详情。

    Raises:
        NotFoundError: 运行记录不存在。
    """
    with translate_domain_errors():
        record = service.get_run(runId)
        if record is None:
            raise NotFoundError("运行记录不存在")
    return ok(serialize_run_detail(record))


@router.delete("/runs/{runId}")
def delete_run(
    runId: str = Path(min_length=1),
    _role: Role = _MANAGE_CACHE,
    service: ProductResearchService = Depends(get_service),
) -> dict[str, Any]:
    """删除指定选品调研运行记录及步骤快照（仅 planner）。

    Args:
        runId: 运行 ID。
        _role: 通过 manage_cache 权限校验的角色（planner）。
        service: 请求级选品调研应用服务。

    Returns:
        统一响应包装的删除结果 ``{"runId": ..., "deleted": true}``。

    Raises:
        NotFoundError: 运行记录不存在。
    """
    with translate_domain_errors():
        deleted = service.delete_run(runId)
        if not deleted:
            raise NotFoundError("运行记录不存在")
    return ok({"runId": runId, "deleted": True})


@router.delete("/cache")
def clear_cache(
    _role: Role = _MANAGE_CACHE,
    service: ProductResearchService = Depends(get_service),
) -> dict[str, Any]:
    """清空选品调研内存缓存（仅 planner/manage_cache 权限）。

    Args:
        _role: 通过 manage_cache 权限校验的角色（planner）。
        service: 请求级选品调研应用服务。

    Returns:
        统一响应包装的清除条数 ``{"cleared": n}``。
    """
    return ok({"cleared": service.clear_cache()})


@router.get("/cache/stats")
def get_cache_stats(
    _role: Role = _READ,
    service: ProductResearchService = Depends(get_service),
) -> dict[str, Any]:
    """返回选品调研内存缓存统计（三角色只读可访问）。

    Args:
        _role: 通过只读权限校验的角色。
        service: 请求级选品调研应用服务。

    Returns:
        统一响应包装的缓存统计（entries/hits/misses/ttlHours）。
    """
    return ok(serialize_cache_stats(service.cache_stats()))
