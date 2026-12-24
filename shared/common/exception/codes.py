"""统一 API 错误码定义（与 docs/architecture.md 契约保持一致）。"""

from enum import IntEnum


class ErrorCode(IntEnum):
    """接口响应业务码：0 表示成功，其余按 HTTP 语义分段。"""

    SUCCESS = 0

    BAD_REQUEST = 40000
    UNAUTHORIZED = 40100
    FORBIDDEN = 40300
    NOT_FOUND = 40400
    CONFLICT = 40900

    INTERNAL = 50000
