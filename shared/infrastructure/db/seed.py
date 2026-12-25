"""演示账号种子数据：幂等写入 planner / buyer / viewer / finance 四个账号（密码 bcrypt 哈希入库）。

默认演示密码不写入仓库代码，由初始化脚本参数或本地环境变量显式传入。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from shared.infrastructure.db.base import utcnow
from shared.infrastructure.db.models.supply_chain import UserModel
from shared.infrastructure.security.password import hash_password

# (用户名, 角色, 显示名)；角色值使用与领域 Role 一致的普通字符串，shared 不依赖 contexts。
DEMO_ACCOUNTS: tuple[tuple[str, str, str], ...] = (
    ("planner", "planner", "计划员"),
    ("buyer", "buyer", "采购员"),
    ("viewer", "viewer", "查看者"),
    ("finance", "finance", "财务"),
)


def seed_demo_users(session: Session, password: str) -> list[str]:
    """幂等写入 4 个演示账号，已存在的用户名跳过且不修改已有密码。

    Args:
        session: SQLAlchemy 会话。
        password: 演示账号明文密码（由调用方从本地配置/参数显式传入，无默认值）。

    Returns:
        本次新增的用户名列表（全部已存在时为空列表）。

    Raises:
        ValueError: 密码为空白或超过 bcrypt 长度上限（由 hash_password 校验）。
    """
    # 先校验密码并计算一次哈希，空密码等错误在任何写入前抛出。
    password_hash = hash_password(password)
    created: list[str] = []
    for username, role, display_name in DEMO_ACCOUNTS:
        existing = session.scalar(select(UserModel).where(UserModel.username == username))
        if existing is not None:
            continue
        session.add(
            UserModel(
                username=username,
                password_hash=password_hash,
                role=role,
                display_name=display_name,
                created_at=utcnow(),
            )
        )
        created.append(username)
    if created:
        session.commit()
    return created
