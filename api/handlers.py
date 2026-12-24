"""统一异常处理：将应用异常、参数校验异常与 HTTP 异常转换为统一 JSON。"""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from shared.common.exception.base import AppException
from shared.common.exception.codes import ErrorCode
from shared.infrastructure.observability.tracing import TRACE_ID_HEADER, get_trace_id
from shared.infrastructure.web.response import ApiResponse


def _resolve_trace_id(request: Request) -> str:
    """优先取上下文 traceId，兜底取请求状态上的 traceId。"""
    return get_trace_id() or getattr(request.state, "trace_id", "")


def _error_response(
    request: Request,
    *,
    http_status: int,
    code: ErrorCode,
    message: str,
    data: Any = None,
) -> JSONResponse:
    """构造统一错误响应。

    Args:
        request: 当前请求。
        http_status: HTTP 状态码。
        code: 业务错误码。
        message: 错误消息。
        data: 附加错误数据。

    Returns:
        带 traceId 响应头的 JSONResponse。
    """
    trace_id = _resolve_trace_id(request)
    payload = ApiResponse(
        code=int(code),
        message=message,
        data=data,
        trace_id=trace_id,
    ).model_dump(by_alias=True)
    headers = {TRACE_ID_HEADER: trace_id} if trace_id else None
    return JSONResponse(status_code=http_status, content=payload, headers=headers)


def register_exception_handlers(app: FastAPI) -> None:
    """在 FastAPI 应用上注册统一异常处理器。

    Args:
        app: 待注册的 FastAPI 应用。
    """

    @app.exception_handler(AppException)
    async def handle_app_exception(request: Request, exc: AppException) -> JSONResponse:
        return _error_response(
            request,
            http_status=exc.http_status,
            code=exc.code,
            message=exc.message,
            data=exc.data,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = [
            {
                "loc": list(err.get("loc", ())),
                "msg": err.get("msg", ""),
                "type": err.get("type", ""),
            }
            for err in exc.errors()
        ]
        return _error_response(
            request,
            http_status=400,
            code=ErrorCode.BAD_REQUEST,
            message="请求参数校验失败",
            data={"errors": errors},
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        status_map = {
            401: ErrorCode.UNAUTHORIZED,
            403: ErrorCode.FORBIDDEN,
            404: ErrorCode.NOT_FOUND,
            409: ErrorCode.CONFLICT,
        }
        code = status_map.get(
            exc.status_code,
            ErrorCode.INTERNAL if exc.status_code >= 500 else ErrorCode.BAD_REQUEST,
        )
        message = exc.detail if isinstance(exc.detail, str) else "请求处理失败"
        return _error_response(
            request,
            http_status=exc.status_code,
            code=code,
            message=message,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_exception(request: Request, _exc: Exception) -> JSONResponse:
        return _error_response(
            request,
            http_status=500,
            code=ErrorCode.INTERNAL,
            message="服务内部错误",
        )
