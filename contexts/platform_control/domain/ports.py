"""平台控制面端口：策略/账本仓储与账号只读目录。"""

from __future__ import annotations

from datetime import date
from typing import Protocol, runtime_checkable

from contexts.platform_control.domain.models import (
    AccountSummary,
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

    def update_active_policy(
        self,
        *,
        module_key: str,
        thresholds: PolicyThresholds,
        autonomy_level: AutonomyLevel,
    ) -> ModulePolicy:
        """原地修改模块当前生效策略（阈值与自治档），并同步供应链生效策略。"""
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


@runtime_checkable
class AccountDirectory(Protocol):
    """账号只读目录（不暴露密码哈希）。"""

    def list_accounts(self) -> list[AccountSummary]:
        """列出全部账号摘要。"""
        ...
