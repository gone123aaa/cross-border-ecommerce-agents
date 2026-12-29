"""广告与经营接口依赖：容器装配、请求级服务、角色权限与异常转换。"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import Depends, Request
from sqlalchemy.orm import Session, sessionmaker

from contexts.ads_operations.application.service import AdsOperationsService
from contexts.ads_operations.domain.models import (
    AdModificationRefusedError,
    AdsDataSourceError,
    AdsNotFoundError,
    AdsPermission,
    AdsPermissionDenied,
    AdsRole,
    ExperimentStateError,
    IncomparableAggregationError,
)
from contexts.ads_operations.domain.ports import AdTrafficRepository, ExplanationModelPort
from contexts.ads_operations.domain.rules import check_permission
from contexts.ads_operations.infrastructure.demo_fake_adapter import (
    DemoFakeAdTrafficRepository,
)
from contexts.ads_operations.infrastructure.erp_ad_adapter import ErpAdTrafficAdapter
from contexts.ads_operations.infrastructure.llm_explainer import OpenAICompatibleExplainer
from contexts.ads_operations.infrastructure.repositories import (
    SqlAdsAnalysisRepository,
    SqlAdsExperimentRepository,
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


class AdsOperationsContainer:
    """广告与经营服务容器：懒加载 ERP 广告只读适配器，按请求装配服务。"""

    def __init__(
        self,
        settings: Settings,
        session_factory: sessionmaker[Session],
        *,
        traffic: AdTrafficRepository | None = None,
        explainer: ExplanationModelPort | None = None,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._traffic_override = traffic
        self._explainer_override = explainer
        self._traffic: AdTrafficRepository | None = None
        self._demo_traffic: AdTrafficRepository | None = None
        self._explainer: ExplanationModelPort | None = explainer

    @property
    def settings(self) -> Settings:
        """返回应用配置。"""
        return self._settings

    @property
    def session_factory(self) -> sessionmaker[Session]:
        """返回控制面数据库会话工厂。"""
        return self._session_factory

    def _resolve_traffic(
        self, demo_simulation: bool | None = None
    ) -> AdTrafficRepository:
        """懒加载广告数据适配器（注入覆盖优先，否则按开关选模拟或 ERP 只读适配器）。"""
        if self._traffic_override is not None:
            return self._traffic_override
        effective_demo = (
            self._settings.demo_fake_data_enabled
            if demo_simulation is None
            else bool(demo_simulation)
        )
        if effective_demo:
            if self._demo_traffic is None:
                self._demo_traffic = DemoFakeAdTrafficRepository()
            return self._demo_traffic
        if self._traffic is None:
            self._traffic = ErpAdTrafficAdapter(
                self._settings.erp_base_url,
                self._settings.erp_app_id,
                self._settings.erp_app_secret,
                max_pages=self._settings.ads_traffic_max_pages,
                tls_verify=self._settings.erp_tls_verify,
            )
        return self._traffic

    def _resolve_explainer(self) -> ExplanationModelPort | None:
        """按配置解析可选解释模型：显式注入优先；开启且配置完整时懒创建。"""
        if self._explainer is not None:
            return self._explainer
        cfg = self._settings
        if (
            cfg.ads_llm_explanation_enabled
            and cfg.llm_base_url.strip()
            and cfg.llm_api_key.strip()
            and cfg.llm_model.strip()
        ):
            self._explainer = OpenAICompatibleExplainer(
                cfg.llm_base_url,
                cfg.llm_api_key,
                cfg.llm_model,
                timeout=cfg.llm_timeout_seconds,
                tls_verify=True,
            )
        return self._explainer

    def service(
        self, session: Session, *, demo_simulation: bool | None = None
    ) -> AdsOperationsService:
        """构造绑定给定数据库会话的广告与经营应用服务。"""
        effective_demo = (
            self._settings.demo_fake_data_enabled
            if demo_simulation is None
            else bool(demo_simulation)
        )
        demo_mode = self._traffic_override is None and effective_demo
        return AdsOperationsService(
            traffic=self._resolve_traffic(demo_simulation),
            analyses=SqlAdsAnalysisRepository(session),
            experiments=SqlAdsExperimentRepository(session),
            explainer=self._resolve_explainer(),
            llm_enabled=self._settings.ads_llm_explanation_enabled,
            llm_max_calls_per_run=self._settings.ads_llm_max_calls_per_run,
            demo_simulation=demo_mode,
        )


def build_ads_operations_container(
    settings: Settings,
    session_factory: sessionmaker[Session],
    *,
    traffic: AdTrafficRepository | None = None,
    explainer: ExplanationModelPort | None = None,
) -> AdsOperationsContainer:
    """构造广告与经营服务容器。"""
    return AdsOperationsContainer(
        settings, session_factory, traffic=traffic, explainer=explainer
    )


def get_container(request: Request) -> AdsOperationsContainer:
    """取应用级广告与经营容器；未注入时按配置懒加载。"""
    container = getattr(request.app.state, "ads_operations", None)
    if isinstance(container, AdsOperationsContainer):
        return container
    settings = getattr(request.app.state, "settings", None)
    session_factory = getattr(request.app.state, "session_factory", None)
    if not isinstance(settings, Settings) or session_factory is None:
        raise InternalError("广告与经营服务未初始化")
    container = build_ads_operations_container(settings, session_factory)
    request.app.state.ads_operations = container
    return container


def get_service(
    container: AdsOperationsContainer = Depends(get_container),
) -> Iterator[AdsOperationsService]:
    """为单次请求提供绑定独立会话的广告与经营应用服务。"""
    with container.session_factory() as session:
        yield container.service(session)


def resolve_role(user: CurrentUser) -> AdsRole:
    """把登录账号角色解析为模块四角色；未知角色返回 403。"""
    try:
        return AdsRole(user.role)
    except ValueError as exc:
        raise ForbiddenError("账号角色无效，无权访问") from exc


def require_permission(permission: AdsPermission):
    """构造模块四 RBAC 依赖：返回通过校验的角色。"""

    def _dependency(user: CurrentUser = Depends(get_current_user)) -> AdsRole:
        role = resolve_role(user)
        try:
            check_permission(role, permission)
        except AdsPermissionDenied as exc:
            raise ForbiddenError(
                f"角色 {role.value} 无权执行广告与经营操作 {permission.value}"
            ) from exc
        return role

    return _dependency


@contextmanager
def translate_domain_errors() -> Iterator[None]:
    """把广告领域/数据源异常转换为统一 AppException（不暴露内部细节）。"""
    try:
        yield
    except AdsPermissionDenied as exc:
        raise ForbiddenError(
            f"角色 {exc.role.value} 无权执行广告与经营操作 {exc.permission.value}"
        ) from exc
    except (ExperimentStateError, AdModificationRefusedError) as exc:
        raise ConflictError(str(exc)) from exc
    except AdsNotFoundError as exc:
        raise NotFoundError(str(exc)) from exc
    except IncomparableAggregationError as exc:
        raise BadRequestError(str(exc)) from exc
    except ValueError as exc:
        raise BadRequestError(str(exc)) from exc
    except AdsDataSourceError as exc:
        raise InternalError("外部 ERP 服务异常") from exc
