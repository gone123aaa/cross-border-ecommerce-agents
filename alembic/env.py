"""Alembic 迁移环境：从 shared Settings 读取 DATABASE_URL（阶段 4.0 骨架）。"""

from __future__ import annotations

import logging
from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool

from alembic import context
from shared.infrastructure.config import get_settings
from shared.infrastructure.db import models  # noqa: F401  注册全部控制面表到 metadata
from shared.infrastructure.db.base import Base

config = context.config

if config.config_file_name is not None and not logging.getLogger().handlers:
    # 已有日志处理器（如测试 caplog）时不重配 root，避免丢失捕获处理器或禁用既有 logger。
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _get_url() -> str:
    """优先使用配置传入的连接串，否则读取应用 Settings。"""
    return config.get_main_option("sqlalchemy.url") or get_settings().database_url


def run_migrations_offline() -> None:
    """离线模式生成迁移 SQL。"""
    url = _get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """在线模式连接数据库执行迁移。"""
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = _get_url()
    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
