"""平台控制面领域异常。"""


class PlatformControlError(Exception):
    """平台控制面领域错误基类。"""


class UnknownModuleError(PlatformControlError):
    """模块未在平台注册表中登记。"""


class UnknownActionError(PlatformControlError):
    """模块动作目录中不存在指定动作。"""


class PolicyUnavailableError(PlatformControlError):
    """模块没有生效策略版本。"""
