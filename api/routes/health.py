"""健康检查路由（无需登录）。"""

from typing import Any

from fastapi import APIRouter

from shared.infrastructure.web.response import ok

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check() -> dict[str, Any]:
    """返回服务存活状态。

    Returns:
        统一成功响应，data 为 {"status": "ok"}。
    """
    return ok({"status": "ok"})
