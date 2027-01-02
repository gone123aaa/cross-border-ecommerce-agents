"""模块五接口依赖：容器装配、角色权限与异常转换。"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import Depends, Request
from sqlalchemy.orm import Session, sessionmaker

from contexts.cs_operations.application.service import CsOperationsService
from contexts.cs_operations.domain.models import (
    CsModelError,
    CsModelUnavailableError,
    CsNotFoundError,
    CsPermission,
    CsPermissionDenied,
    CsRole,
)
from contexts.cs_operations.domain.ports import (
    CsDemoDataRepository,
    DraftModelPort,
    KnowledgeRuleRepository,
)
from contexts.cs_operations.domain.rules import check_permission
from contexts.cs_operations.infrastructure.model_adapter import LocalDraftModelAdapter
from contexts.cs_operations.infrastructure.repositories import (
    LocalCsDemoDataRepository,
    LocalKnowledgeRuleRepository,
    SqlCsAnalysisRepository,
    SqlCsModelTestRunRepository,
)
from shared.common.exception.base import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    InternalError,
    NotFoundError,
)
from shared.infrastructure.config import Settings
from shared.infrastructure.security.auth_service import CurrentUser
from shared.infrastructure.security.dependency import get_current_user


class CsOperationsContainer:
    """客服、退货与合规服务容器：持有本地规则库/演示数据并按请求装配 SQLite 仓储。"""

    def __init__(
        self,
        settings: Settings,
        session_factory: sessionmaker[Session],
        *,
        rules: KnowledgeRuleRepository | None = None,
        demo: CsDemoDataRepository | None = None,
        model: DraftModelPort | None = None,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._rules = rules if rules is not None else LocalKnowledgeRuleRepository()
        self._demo = demo if demo is not None else LocalCsDemoDataRepository()
        self._model = model

    @property
    def settings(self) -> Settings:
        """返回应用配置。"""
        return self._settings

    @property
    def session_factory(self) -> sessionmaker[Session]:
        """返回控制面数据库会话工厂。"""
        return self._session_factory

    def _resolve_model(self) -> DraftModelPort | None:
        """按配置解析可选草稿模型：显式注入优先；开关开启且服务地址非空时懒创建。"""
        if self._model is not None:
            return self._model
        cfg = self._settings
        if cfg.cs_model_enabled and cfg.cs_model_base_url.strip():
            self._model = LocalDraftModelAdapter(
                cfg.cs_model_base_url,
                cfg.cs_model_name,
                timeout=cfg.cs_model_timeout_seconds,
            )
        return self._model

    def service(self, session: Session) -> CsOperationsService:
        """构造绑定给定数据库会话的模块五应用服务。"""
        model = self._resolve_model()
        return CsOperationsService(
            rules=self._rules,
            demo=self._demo,
            analyses=SqlCsAnalysisRepository(session),
            model_tests=SqlCsModelTestRunRepository(session),
            model=model,
            model_name=self._settings.cs_model_name if model is not None else "",
        )


def build_cs_operations_container(
    settings: Settings,
    session_factory: sessionmaker[Session],
    *,
    rules: KnowledgeRuleRepository | None = None,
    demo: CsDemoDataRepository | None = None,
    model: DraftModelPort | None = None,
) -> CsOperationsContainer:
    """构造模块五服务容器。"""
    return CsOperationsContainer(
        settings, session_factory, rules=rules, demo=demo, model=model
    )


def get_container(request: Request) -> CsOperationsContainer:
    """取应用级模块五容器；未注入时按配置懒加载。"""
    container = getattr(request.app.state, "cs_operations", None)
    if isinstance(container, CsOperationsContainer):
        return container
    settings = getattr(request.app.state, "settings", None)
    session_factory = getattr(request.app.state, "session_factory", None)
    if not isinstance(settings, Settings) or session_factory is None:
        raise InternalError("客服退货与合规服务未初始化")
    container = build_cs_operations_container(settings, session_factory)
    request.app.state.cs_operations = container
    return container


def get_service(
    container: CsOperationsContainer = Depends(get_container),
) -> Iterator[CsOperationsService]:
    """为单次请求提供绑定独立会话的模块五应用服务。"""
    with container.session_factory() as session:
        yield container.service(session)


def resolve_role(user: CurrentUser) -> CsRole:
    """把登录账号角色解析为模块五角色；未知角色返回 403。"""
    try:
        return CsRole(user.role)
    except ValueError as exc:
        raise ForbiddenError("账号角色无效，无权访问") from exc


def require_permission(permission: CsPermission):
    """构造模块五 RBAC 依赖：返回通过校验的角色。"""

    def _dependency(user: CurrentUser = Depends(get_current_user)) -> CsRole:
        role = resolve_role(user)
        try:
            check_permission(role, permission)
        except CsPermissionDenied as exc:
            raise ForbiddenError(
                f"角色 {role.value} 无权执行客服退货与合规操作 {permission.value}"
            ) from exc
        return role

    return _dependency


@contextmanager
def translate_domain_errors() -> Iterator[None]:
    """把模块五领域异常转换为统一 AppException（不暴露内部细节）。"""
    try:
        yield
    except CsPermissionDenied as exc:
        raise ForbiddenError(
            f"角色 {exc.role.value} 无权执行客服退货与合规操作 {exc.permission.value}"
        ) from exc
    except CsNotFoundError as exc:
        raise NotFoundError(str(exc)) from exc
    except CsModelUnavailableError as exc:
        raise ConflictError(str(exc)) from exc
    except CsModelError as exc:
        raise InternalError("本地推理服务异常") from exc
    except ValueError as exc:
        raise BadRequestError(str(exc)) from exc
