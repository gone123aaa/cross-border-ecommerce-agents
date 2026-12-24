"""FastAPI 平台鉴权依赖：从 Authorization 头提取 Bearer 令牌并还原当前用户。

所有受保护路由（包括各业务上下文接口）共用本依赖，统一在缺失/无效令牌时抛 401。
"""

from __future__ import annotations

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from shared.common.exception.base import InternalError, UnauthorizedError
from shared.infrastructure.security.auth_service import AuthService, CurrentUser

_bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> CurrentUser:
    """解析 Bearer 令牌并返回当前登录用户。

    Args:
        request: 当前请求（从 app.state 取认证服务）。
        credentials: HTTPBearer 解析出的凭证（缺失或非 Bearer 时为 None）。

    Returns:
        当前登录用户（用户名、账号表角色、显示名）。

    Raises:
        InternalError: 应用未初始化认证服务。
        UnauthorizedError: 缺少令牌、令牌无效/过期或用户不存在。
    """
    auth_service = getattr(request.app.state, "auth_service", None)
    if not isinstance(auth_service, AuthService):
        raise InternalError("认证服务未初始化")
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise UnauthorizedError("未登录或缺少访问令牌")
    return auth_service.authenticate(credentials.credentials)
