"""平台账号读取：直接读取 shared 的 users 表，供登录与令牌鉴权使用。

本模块不依赖任何领域上下文，不改动用户表结构。
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from shared.infrastructure.db.models.supply_chain import UserModel


@dataclass(frozen=True)
class UserAccount:
    """账号表的一行只读视图（含密码哈希，仅限认证内部使用）。"""

    user_id: int
    username: str
    password_hash: str
    role: str
    display_name: str


class UserAccountRepository:
    """按用户名查询平台账号。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_username(self, username: str) -> UserAccount | None:
        """返回匹配用户名的账号，不存在返回 None。

        Args:
            username: 登录名。

        Returns:
            账号只读视图或 None。
        """
        row = self._session.scalar(select(UserModel).where(UserModel.username == username))
        return self._to_account(row)

    def get_by_role(self, role: str) -> UserAccount | None:
        """按角色返回一个演示账号（存在多个同角色账号时取最早创建的），不存在返回 None。

        Args:
            role: 角色字符串（planner / buyer / viewer / finance）。

        Returns:
            账号只读视图或 None。
        """
        row = self._session.scalar(
            select(UserModel).where(UserModel.role == role).order_by(UserModel.id).limit(1)
        )
        return self._to_account(row)

    @staticmethod
    def _to_account(row: UserModel | None) -> UserAccount | None:
        """把 ORM 行转换为账号只读视图。"""
        if row is None:
            return None
        return UserAccount(
            user_id=row.id,
            username=row.username,
            password_hash=row.password_hash,
            role=row.role,
            display_name=row.display_name or "",
        )
