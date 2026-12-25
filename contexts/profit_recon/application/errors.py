"""利润与对账应用层异常（由接口层翻译为统一 HTTP 错误）。"""


class ProfitReconApplicationError(ValueError):
    """应用层业务错误基类。"""


class ProfitReconValidationError(ProfitReconApplicationError):
    """输入参数或查询边界非法。"""


class ProfitReconLimitError(ProfitReconApplicationError):
    """订单数、页数或数据量超过单次查询上限。"""


class ProfitReconNotFoundError(ProfitReconApplicationError):
    """分析记录不存在。"""


class ProfitReconUnsupportedError(ProfitReconApplicationError):
    """不支持的分析类型或回刷操作。"""
