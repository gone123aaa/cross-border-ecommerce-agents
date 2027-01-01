"""FastAPI 应用入口：组装 CORS、链路追踪、统一异常与路由。"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session, sessionmaker

from api.handlers import register_exception_handlers
from api.routes import register_routes
from contexts.ads_operations.interface.dependencies import AdsOperationsContainer
from contexts.cs_operations.interface.dependencies import CsOperationsContainer
from contexts.platform_control.interface.dependencies import PlatformControlContainer
from contexts.product_research.interface.dependencies import (
    cleanup_interrupted_research_runs,
)
from contexts.profit_recon.interface.dependencies import ProfitReconContainer
from contexts.supply_chain.interface.dependencies import (
    build_replenishment_scan_scheduler,
    cleanup_interrupted_replenishment_scans,
)
from shared.infrastructure.config import Settings, get_settings
from shared.infrastructure.db.session import create_db_engine, create_session_factory
from shared.infrastructure.observability.tracing import TraceIdMiddleware
from shared.infrastructure.security.auth_service import AuthService


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """应用启动：清理遗留运行中扫描批次与研究运行，并按配置启动应用内定时扫描调度器。"""
    factory = getattr(app.state, "session_factory", None)
    settings = getattr(app.state, "settings", None)
    if factory is not None:
        try:
            cleanup_interrupted_replenishment_scans(factory)
        except Exception:
            # 数据表尚未迁移时跳过清理，不阻塞应用启动。
            pass
        try:
            cleanup_interrupted_research_runs(factory)
        except Exception:
            # 数据表尚未迁移时跳过清理，不阻塞应用启动。
            pass
    scheduler = None
    if (
        factory is not None
        and isinstance(settings, Settings)
        and settings.replenishment_scheduler_enabled
    ):
        try:
            scheduler = build_replenishment_scan_scheduler(
                settings,
                factory,
                container=getattr(app.state, "supply_chain", None),
            )
            app.state.scan_scheduler = scheduler
            scheduler.start()
        except Exception:
            # 调度器初始化失败不阻塞应用启动。
            scheduler = None
    try:
        yield
    finally:
        if scheduler is not None:
            scheduler.stop()


def create_app(
    settings: Settings | None = None,
    *,
    session_factory: sessionmaker[Session] | None = None,
    supply_chain: Any | None = None,
    product_research: Any | None = None,
    profit_recon: ProfitReconContainer | None = None,
    platform_control: PlatformControlContainer | None = None,
    ads_operations: AdsOperationsContainer | None = None,
    cs_operations: CsOperationsContainer | None = None,
) -> FastAPI:
    """创建 FastAPI 应用；导入本函数不读取本地配置、不连 ERP、不建库。

    Args:
        settings: 显式配置（测试注入）；缺省时读取环境/.env。
        session_factory: 可选的会话工厂（测试注入临时 SQLite）；缺省按配置创建引擎。
        supply_chain: 可选的供应链服务容器（测试注入）；缺省由供应链依赖懒加载。
        product_research: 可选的选品调研服务容器（测试注入）；缺省由依赖懒加载。
        profit_recon: 可选利润容器；默认只保存配置与会话工厂，不发起请求。
        platform_control: 可选平台控制台容器；默认只保存配置与会话工厂。
        ads_operations: 可选广告与经营容器；默认按配置懒加载。
        cs_operations: 可选客服退货与合规模块容器；默认按配置懒加载。

    Returns:
        组装完成的 FastAPI 应用实例。
    """
    cfg = settings if settings is not None else get_settings()
    app = FastAPI(
        title="跨境电商供应链计划 Agent",
        version="0.1.0",
        lifespan=_lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(TraceIdMiddleware)

    # 应用级共享依赖：配置、会话工厂、业务容器与平台认证服务（供路由使用）。
    factory = session_factory or create_session_factory(create_db_engine(cfg.database_url))
    app.state.settings = cfg
    app.state.session_factory = factory
    app.state.supply_chain = supply_chain
    app.state.product_research = product_research
    app.state.profit_recon = profit_recon or ProfitReconContainer(cfg, factory)
    app.state.platform_control = platform_control or PlatformControlContainer(cfg, factory)
    app.state.ads_operations = ads_operations
    app.state.cs_operations = cs_operations
    app.state.auth_service = AuthService(
        session_factory=factory,
        secret=cfg.jwt_secret,
        expire_hours=cfg.jwt_expire_hours,
    )

    register_exception_handlers(app)
    register_routes(app)
    return app


def __getattr__(name: str) -> Any:
    """按需暴露 ASGI 应用 `app`，避免仅导入 create_app 时强制要求本地配置。"""
    if name == "app":
        return create_app()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
