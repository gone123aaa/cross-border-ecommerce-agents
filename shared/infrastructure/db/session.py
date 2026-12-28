"""SQLite 控制面数据库引擎与会话工厂（阶段 4.0 骨架，阶段 4.2 接入建表）。"""

from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

_SQLITE_BUSY_TIMEOUT_MS = 30000


def create_db_engine(database_url: str) -> Engine:
    """根据连接串创建 SQLAlchemy Engine。

    SQLite 专用增强（第 192 轮 O4-B）：连接参数 `timeout=30` 秒并在每个连接上
    设置 `PRAGMA journal_mode=WAL` 与 `PRAGMA busy_timeout=30000`，降低并发后台写
    的 database is locked 概率；非 SQLite URL 不追加连接参数与 PRAGMA。

    Args:
        database_url: 数据库连接串，SQLite 文件路径会自动创建父目录。

    Returns:
        配置好的 SQLAlchemy Engine。
    """
    connect_args: dict[str, object] = {}
    is_sqlite = database_url.startswith("sqlite")
    if is_sqlite:
        # SQLite 需允许跨线程使用连接，供 TestClient / 多路由共享会话；timeout 为秒。
        connect_args["check_same_thread"] = False
        connect_args["timeout"] = 30
        file_part = database_url.removeprefix("sqlite:///")
        if file_part and file_part != ":memory:":
            Path(file_part).parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(database_url, connect_args=connect_args, pool_pre_ping=True)
    if is_sqlite:

        @event.listens_for(engine, "connect")
        def _configure_sqlite(dbapi_connection, _connection_record) -> None:
            """SQLite 连接建立时启用 WAL 与 busy_timeout。"""
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute(f"PRAGMA busy_timeout={_SQLITE_BUSY_TIMEOUT_MS}")
            finally:
                cursor.close()

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """基于 Engine 创建会话工厂。

    Args:
        engine: 由 create_db_engine 创建的引擎。

    Returns:
        可调用生成 Session 的工厂。
    """
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
