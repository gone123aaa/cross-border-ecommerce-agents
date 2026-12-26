"""平台控制台四条受保护路由：总览、路由判定、全局账本与账号只读。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from contexts.platform_control.interface.dependencies import (
    PlatformControlContainer,
    get_container,
    require_platform_admin,
)
from contexts.platform_control.interface.schemas import (
    LedgerQuery,
    PolicyUpdateRequest,
    RouteRequest,
    serialize_account,
    serialize_ledger_entry,
    serialize_module_policy,
    serialize_overview,
    serialize_route_result,
)
from shared.infrastructure.security.auth_service import CurrentUser
from shared.infrastructure.web.response import ok

router = APIRouter(prefix="/api/v1/platform", tags=["平台控制台"])
Container = Annotated[PlatformControlContainer, Depends(get_container)]
Admin = Annotated[CurrentUser, Depends(require_platform_admin)]


@router.get("/console/overview")
def console_overview(user: Admin, container: Container) -> dict:
    """平台总览：模块注册与策略摘要、账本统计、最近记录与系统只读开关。"""
    with container.service() as service:
        return ok(serialize_overview(service.overview()))


@router.post("/control-plane/route")
def route_action(body: RouteRequest, user: Admin, container: Container) -> dict:
    """按已注册模块的动作目录执行路由判定并写入平台账本。"""
    with container.service() as service:
        result = service.route_action(
            module=body.module,
            action=body.action,
            amount=body.amount,
            agent=body.agent,
            target=body.target,
            autonomy_level=body.autonomy_level,
        )
        return ok(serialize_route_result(result))


@router.put("/control-plane/policy")
def update_policy(body: PolicyUpdateRequest, user: Admin, container: Container) -> dict:
    """原地修改供应链计划模块的生效策略（风险阈值与自治档），并同步供应链策略。"""
    with container.service() as service:
        policy = service.update_policy(
            auto_limit=body.auto_limit,
            approval_limit=body.approval_limit,
            autonomy_level=body.autonomy_level,
        )
        return ok(serialize_module_policy(policy))


@router.get("/control-plane/ledger")
def list_ledger(
    query: Annotated[LedgerQuery, Query()], user: Admin, container: Container
) -> dict:
    """全局动作账本分页（合并平台账本与供应链既有控制面历史记录）。"""
    with container.service() as service:
        page = service.list_ledger(
            module=query.module,
            action=query.action,
            start_date=query.start,
            end_date=query.end,
            page=query.page,
            page_size=query.pageSize,
        )
        items = [serialize_ledger_entry(item) for item in page["items"]]
        return ok(
            {
                "items": items,
                "total": page["total"],
                "page": page["page"],
                "pageSize": page["page_size"],
            }
        )


@router.get("/users")
def list_users(user: Admin, container: Container) -> dict:
    """平台账号只读列表（用户名、角色、显示名，不返回密码哈希）。"""
    with container.service() as service:
        return ok({"items": [serialize_account(item) for item in service.list_accounts()]})
