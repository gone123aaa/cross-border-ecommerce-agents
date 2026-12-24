"""应用异常基类与常见子类，由 api/handlers.py 统一转换为 JSON 响应。"""

from typing import Any

from shared.common.exception.codes import ErrorCode


class AppException(Exception):
    """业务/应用异常基类，携带业务码、HTTP 状态、消息与可选数据。"""

    default_code: ErrorCode = ErrorCode.INTERNAL
    default_http_status: int = 500
    default_message: str = "服务内部错误"

    def __init__(
        self,
        message: str | None = None,
        *,
        code: ErrorCode | None = None,
        http_status: int | None = None,
        data: Any = None,
    ) -> None:
        """初始化异常。

        Args:
            message: 面向用户的中文错误消息，缺省使用类默认消息。
            code: 业务错误码，缺省使用类默认错误码。
            http_status: HTTP 状态码，缺省使用类默认状态码。
            data: 附加错误数据（如校验明细），可为 None。
        """
        self.code = code if code is not None else self.default_code
        self.http_status = http_status if http_status is not None else self.default_http_status
        self.message = message if message is not None else self.default_message
        self.data = data
        super().__init__(self.message)


class BadRequestError(AppException):
    """请求参数不合法（HTTP 400）。"""

    default_code = ErrorCode.BAD_REQUEST
    default_http_status = 400
    default_message = "请求参数不合法"


class UnauthorizedError(AppException):
    """未登录或登录已失效（HTTP 401）。"""

    default_code = ErrorCode.UNAUTHORIZED
    default_http_status = 401
    default_message = "未登录或登录已失效"


class ForbiddenError(AppException):
    """无权限执行该操作（HTTP 403）。"""

    default_code = ErrorCode.FORBIDDEN
    default_http_status = 403
    default_message = "无权限执行该操作"


class NotFoundError(AppException):
    """请求的资源不存在（HTTP 404）。"""

    default_code = ErrorCode.NOT_FOUND
    default_http_status = 404
    default_message = "请求的资源不存在"


class ConflictError(AppException):
    """资源状态或幂等键冲突（HTTP 409）。"""

    default_code = ErrorCode.CONFLICT
    default_http_status = 409
    default_message = "资源状态冲突"


class InternalError(AppException):
    """服务内部错误（HTTP 500）。"""

    default_code = ErrorCode.INTERNAL
    default_http_status = 500
    default_message = "服务内部错误"
