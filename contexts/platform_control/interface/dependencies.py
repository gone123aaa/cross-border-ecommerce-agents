"""平台控制台接口依赖：服务容器装配、仅管理员（planner）鉴权与领域错误转换。"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from fastapi import Depends, Request
from sqlalchemy.orm import Session, sessionmaker

from contexts.platform_control.application.service import PlatformConsoleService
from contexts.platform_control.domain.errors import (
    PlatformControlError,
    PolicyVersionInUseError,
    PolicyVersionNotFoundError,
)
from contexts.platform_control.domain.rules import is_platform_admin
from contexts.platform_control.infrastructure.repositories import (
    SqlPlatformControlRepository,
)
from shared.common.exception.base import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)
from shared.infrastructure.config import Settings
from shared.infrastructure.security.auth_service import CurrentUser
from shared.infrastructure.security.dependency import get_current_user


@dataclass(frozen=True)
class PlatformControlContainer:
    """平台控制台容器：按请求创建会话与服务，只读系统开关由配置派生。"""

    settings: Settings
    session_factory: sessionmaker[Session]

    @contextmanager
    def service(self) -> Iterator[PlatformConsoleService]:
        """按请求装配服务并统一转换领域错误为 400。

        Yields:
            PlatformConsoleService 实例。
        Raises:
            BadRequestError: 模块/动作/策略或参数不合法。
        """
        cfg = self.settings
        llm_configured = bool(
            cfg.llm_base_url.strip() and cfg.llm_model.strip() and cfg.llm_api_key.strip()
        )
        try:
            with self.session_factory() as session:
                yield PlatformConsoleService(
                    repository=SqlPlatformControlRepository(session),
                    erp_write_enabled=cfg.erp_write_enabled,
                    llm_configured=llm_configured,
                )
        except PolicyVersionNotFoundError as exc:
            raise NotFoundError(str(exc)) from exc
        except PolicyVersionInUseError as exc:
            raise ConflictError(str(exc)) from exc
        except PlatformControlError as exc:
            raise BadRequestError(str(exc)) from exc
        except ValueError as exc:
            raise BadRequestError(str(exc)) from exc


def get_container(request: Request) -> PlatformControlContainer:
    """取应用组装的平台控制台容器。"""
    return request.app.state.platform_control


def require_platform_admin(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    """平台控制台仅管理员（planner）可访问。

    Raises:
        ForbiddenError: 当前账号不是 planner。
    """
    if not is_platform_admin(user.role):
        raise ForbiddenError("仅平台管理员可访问平台控制台")
    return user
