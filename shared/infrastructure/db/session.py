"""SQLite 控制面数据库引擎与会话工厂（阶段 4.0 骨架，阶段 4.2 接入建表）。"""

from pathlib import Path

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker


def create_db_engine(database_url: str) -> Engine:
    """根据连接串创建 SQLAlchemy Engine。

    Args:
        database_url: 数据库连接串，SQLite 文件路径会自动创建父目录。

    Returns:
        配置好的 SQLAlchemy Engine。
    """
    connect_args: dict[str, object] = {}
    if database_url.startswith("sqlite"):
        # SQLite 需允许跨线程使用连接，供 TestClient / 多路由共享会话。
        connect_args["check_same_thread"] = False
        file_part = database_url.removeprefix("sqlite:///")
        if file_part and file_part != ":memory:":
            Path(file_part).parent.mkdir(parents=True, exist_ok=True)
    return create_engine(database_url, connect_args=connect_args, pool_pre_ping=True)


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """基于 Engine 创建会话工厂。

    Args:
        engine: 由 create_db_engine 创建的引擎。

    Returns:
        可调用生成 Session 的工厂。
    """
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
