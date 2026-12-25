"""平台认证路由：登录、登出与当前用户查询（FR-036 / ACC-017）。"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from shared.infrastructure.security.auth_service import AuthService, CurrentUser, LoginResult
from shared.infrastructure.security.dependency import get_current_user
from shared.infrastructure.web.response import ok

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class LoginRequest(BaseModel):
    """登录请求体。"""

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class SwitchIdentityRequest(BaseModel):
    """管理员切换演示身份请求体（拒绝未知字段）。"""

    model_config = ConfigDict(extra="forbid")

    role: Literal["planner", "buyer", "viewer", "finance"]


def _token_payload(result: LoginResult) -> dict[str, Any]:
    """把登录/切换结果组装为接口响应数据（令牌、类型、有效期与用户信息）。"""
    return {
        "token": result.token,
        "tokenType": "Bearer",
        "expiresIn": result.expires_in_seconds,
        "user": result.user.as_dict(),
    }


@router.post("/login", summary="账号密码登录并签发访问令牌")
def login(payload: LoginRequest, request: Request) -> dict[str, Any]:
    """校验账号密码，返回 Bearer 令牌与用户信息。

    Args:
        payload: 用户名与密码。
        request: 当前请求（从 app.state 取认证服务）。

    Returns:
        统一响应：{token, tokenType, expiresIn, user}。

    Raises:
        UnauthorizedError: 用户名或密码错误。
    """
    auth_service: AuthService = request.app.state.auth_service
    result = auth_service.login(payload.username, payload.password)
    return ok(_token_payload(result))


@router.post("/logout", summary="登出（前端清除令牌）")
def logout(current: CurrentUser = Depends(get_current_user)) -> dict[str, Any]:
    """要求已登录；无状态 JWT 由前端清除令牌，后端返回成功。

    Args:
        current: 当前登录用户（由鉴权依赖校验）。

    Returns:
        统一成功响应（data 为 null）。
    """
    return ok(None)


@router.get("/me", summary="获取当前登录用户")
def me(current: CurrentUser = Depends(get_current_user)) -> dict[str, Any]:
    """返回当前登录用户的用户名、角色与显示名。

    Args:
        current: 当前登录用户（由鉴权依赖校验）。

    Returns:
        统一响应：{username, role, displayName}。
    """
    return ok(current.as_dict())


@router.post("/switch-identity", summary="管理员（planner）切换演示身份并获取目标账号令牌")
def switch_identity(
    payload: SwitchIdentityRequest,
    request: Request,
    current: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """管理员登录后切换为指定演示角色，返回目标角色账号的 Bearer 令牌。

    Args:
        payload: 目标角色（planner / buyer / viewer）。
        request: 当前请求（从 app.state 取认证服务）。
        current: 当前登录用户（须为 planner）。

    Returns:
        统一响应：{token, tokenType, expiresIn, user}。

    Raises:
        UnauthorizedError: 未登录或令牌无效。
        ForbiddenError: 当前用户不是管理员。
        NotFoundError: 目标角色没有对应演示账号。
    """
    auth_service: AuthService = request.app.state.auth_service
    result = auth_service.switch_identity(operator=current, role=payload.role)
    return ok(_token_payload(result))
