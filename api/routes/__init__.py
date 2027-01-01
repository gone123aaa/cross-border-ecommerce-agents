"""路由注册入口：集中挂载各模块路由。"""

from fastapi import FastAPI

from api.routes.auth import router as auth_router
from api.routes.health import router as health_router
from contexts.ads_operations.interface.routes import router as ads_operations_router
from contexts.cs_operations.interface.routes import router as cs_operations_router
from contexts.platform_control.interface.routes import router as platform_control_router
from contexts.product_research.interface.routes import router as product_research_router
from contexts.profit_recon.interface.routes import router as profit_recon_router
from contexts.supply_chain.interface.routes import router as supply_chain_router


def register_routes(app: FastAPI) -> None:
    """注册健康检查、平台认证及业务上下文路由。

    Args:
        app: 待注册的 FastAPI 应用。
    """
    app.include_router(health_router)
    app.include_router(ads_operations_router)
    app.include_router(auth_router)
    app.include_router(supply_chain_router)
    app.include_router(product_research_router)
    app.include_router(profit_recon_router)
    app.include_router(cs_operations_router)
    app.include_router(platform_control_router)
