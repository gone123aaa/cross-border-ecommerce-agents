"""SQLAlchemy 声明式基类与通用 UTC 时间工具。"""

from datetime import UTC, datetime

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """所有控制面 ORM 模型共用的声明式基类。"""


def utcnow() -> datetime:
    """返回当前带时区的 UTC 时间。"""
    return datetime.now(UTC)


__all__ = ["Base", "utcnow"]
