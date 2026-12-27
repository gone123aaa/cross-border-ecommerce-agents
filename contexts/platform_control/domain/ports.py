"""平台控制面端口：策略与账本仓储协议。"""

from __future__ import annotations

from datetime import date
from typing import Protocol, runtime_checkable

from contexts.platform_control.domain.models import (
    AutonomyLevel,
    LedgerEntry,
    ModulePolicy,
    PolicyThresholds,
)


@runtime_checkable
class PlatformControlRepository(Protocol):
    """平台控制面仓储：策略读取、账本写入与平台/历史账本查询。"""

    def get_active_policy(self, module_key: str) -> ModulePolicy | None:
        """读取模块当前生效策略。"""
        ...

    def list_policies(self) -> list[ModulePolicy]:
        """列出各模块生效策略。"""
        ...

    def create_policy_version(
        self,
        *,
        module_key: str,
        thresholds: PolicyThresholds,
        autonomy_level: AutonomyLevel,
        created_by: str = "",
    ) -> ModulePolicy:
        """保存策略：与当前生效版本不同时新建下一版本并同步供应链生效策略。"""
        ...

    def list_policy_versions(self, module_key: str) -> list[ModulePolicy]:
        """列出模块全部策略版本（新版本在前）。"""
        ...

    def delete_policy_version(self, *, module_key: str, version: str) -> None:
        """删除未生效且未被引用的策略版本（同时删除平台与供应链记录）。"""
        ...

    def append_ledger(self, entry: LedgerEntry) -> LedgerEntry:
        """追加一条平台账本记录并返回带记录编号的条目。"""
        ...

    def list_platform_ledger(
        self,
        *,
        module_key: str | None = None,
        action_key: str | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> list[LedgerEntry]:
        """按可选条件查询平台账本。"""
        ...

    def list_legacy_ledger(
        self,
        *,
        module_key: str | None = None,
        action_key: str | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> list[LedgerEntry]:
        """只读查询供应链既有控制面账本并映射为平台账本条目。"""
        ...

