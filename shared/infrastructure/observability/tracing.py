"""请求链路追踪：为每个请求生成/透传 traceId，并写入响应头。"""

from contextvars import ContextVar
from uuid import uuid4

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

_trace_id_var: ContextVar[str] = ContextVar("trace_id", default="")

TRACE_ID_HEADER = "X-Trace-Id"


def get_trace_id() -> str:
    """返回当前请求上下文中的 traceId（无则为空串）。"""
    return _trace_id_var.get()


def set_trace_id(trace_id: str) -> None:
    """在当前上下文设置 traceId。"""
    _trace_id_var.set(trace_id)


class TraceIdMiddleware(BaseHTTPMiddleware):
    """为请求附加 traceId：优先复用请求头，否则生成 32 位十六进制值。"""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        """处理单个请求并回写 X-Trace-Id 响应头。

        Args:
            request: 当前 HTTP 请求。
            call_next: 下游处理链。

        Returns:
            下游返回的响应（已附加 X-Trace-Id 头）。
        """
        incoming = request.headers.get(TRACE_ID_HEADER, "").strip()
        trace_id = incoming if incoming else uuid4().hex
        request.state.trace_id = trace_id
        token = _trace_id_var.set(trace_id)
        try:
            response = await call_next(request)
        finally:
            _trace_id_var.reset(token)
        response.headers[TRACE_ID_HEADER] = trace_id
        return response
