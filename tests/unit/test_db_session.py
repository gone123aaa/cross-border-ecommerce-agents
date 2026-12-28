"""数据库引擎会话配置测试：SQLite 启用 WAL 与 busy_timeout（第 192 轮 O4-B）。"""

from __future__ import annotations

from sqlalchemy import text

from shared.infrastructure.db.session import create_db_engine


def test_sqlite_engine_enables_wal_and_busy_timeout(tmp_path) -> None:
    """SQLite 文件引擎连接启用 WAL 日志模式并设置 busy_timeout。"""
    db_path = tmp_path / "wal-check.db"
    engine = create_db_engine(f"sqlite:///{db_path}")
    try:
        with engine.connect() as conn:
            journal_mode = conn.execute(text("PRAGMA journal_mode")).scalar_one()
            busy_timeout = conn.execute(text("PRAGMA busy_timeout")).scalar_one()
        assert str(journal_mode).lower() == "wal"
        assert int(busy_timeout) == 30000
    finally:
        engine.dispose()


def test_sqlite_memory_engine_remains_usable(tmp_path) -> None:
    """SQLite 内存引擎仍可正常执行查询（WAL 不适用时由 SQLite 自行忽略）。"""
    engine = create_db_engine("sqlite:///:memory:")
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SELECT 1")).scalar_one() == 1
    finally:
        engine.dispose()
