"""平台模块注册表：当前仅登记参与控制面的模块。

控制面是写操作（尤其是资金/外部写操作）的风险闸口：只有存在受控写操作的模块才登记动作目录。
当前只有供应链计划（采购/付款写操作）；选品调研、利润与对账等只读分析模块不参与控制面。
未来模块出现经审批的资金/外部写操作时再在此登记模块与动作目录。
"""

from __future__ import annotations

from contexts.platform_control.domain.models import (
    ActionKind,
    ControlAction,
    ModuleRegistration,
    ModuleStatus,
)

_SUPPLY_CHAIN_ACTIONS = (
    ControlAction("read", "只读查询", "查看库存、决策与看板（只读始终自动放行）", ActionKind.READ),
    ControlAction("create_purchase_order", "创建采购单", "生成采购草稿或采购单"),
    ControlAction("submit_purchase_order", "提交采购单", "提交采购单进入审批流"),
    ControlAction("place_purchase_order", "下单采购单", "向供应商正式下单"),
    ControlAction("payment", "付款", "向供应商付款（付款始终拒绝自动执行）", ActionKind.PAYMENT),
)
MODULE_REGISTRY: tuple[ModuleRegistration, ...] = (
    ModuleRegistration(
        key="supply_chain",
        name="供应链计划",
        status=ModuleStatus.ONLINE,
        description="补货决策、审批路由、采购单执行与到货跟踪。",
        sort_order=1,
        actions=_SUPPLY_CHAIN_ACTIONS,
    ),
)


def list_modules() -> tuple[ModuleRegistration, ...]:
    """返回按 sort_order 排序的模块注册项。"""
    return tuple(sorted(MODULE_REGISTRY, key=lambda item: item.sort_order))


def find_module(module_key: str) -> ModuleRegistration | None:
    """按模块 key 查找注册项，不存在返回 None。"""
    for module in MODULE_REGISTRY:
        if module.key == module_key:
            return module
    return None


def require_module(module_key: str) -> ModuleRegistration:
    """按模块 key 查找注册项，不存在抛出 UnknownModuleError。"""
    from contexts.platform_control.domain.models import require_module as _require

    return _require(find_module(module_key), module_key)


def require_action(module_key: str, action_key: str) -> tuple[ModuleRegistration, ControlAction]:
    """按模块与动作 key 查找动作目录项，任一步缺失抛出对应领域异常。"""
    module = require_module(module_key)
    return module, module.find_action(action_key)
