"""统一 JSON 响应外壳：{code, message, data, traceId}。"""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from shared.common.exception.codes import ErrorCode
from shared.infrastructure.observability.tracing import get_trace_id


class ApiResponse(BaseModel):
    """统一接口响应模型。"""

    model_config = ConfigDict(populate_by_name=True)

    code: int = ErrorCode.SUCCESS
    message: str = "success"
    data: Any = None
    trace_id: str = Field(default="", alias="traceId")


def ok(data: Any = None, message: str = "success") -> dict[str, Any]:
    """构造成功响应字典。

    Args:
        data: 业务数据。
        message: 提示消息，默认 "success"。

    Returns:
        使用 camelCase 别名字段的响应字典。
    """
    return ApiResponse(
        code=ErrorCode.SUCCESS,
        message=message,
        data=data,
        trace_id=get_trace_id(),
    ).model_dump(by_alias=True)
