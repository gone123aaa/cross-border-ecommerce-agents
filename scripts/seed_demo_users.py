"""初始化演示账号脚本：在已迁移的控制面库中幂等写入 planner / buyer / viewer / finance。

用法（仓库根目录）：
    .venv/Scripts/python.exe scripts/seed_demo_users.py --password <演示密码>
    DEMO_USER_PASSWORD=<演示密码> .venv/Scripts/python.exe scripts/seed_demo_users.py

数据库连接默认取 Settings.DATABASE_URL，可用 --database-url 显式指定。
演示密码不写入仓库，必须通过 --password 或环境变量 DEMO_USER_PASSWORD 提供。
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# 直接运行脚本时确保仓库根目录在导入路径中。
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy import inspect  # noqa: E402

from shared.infrastructure.config import get_settings  # noqa: E402
from shared.infrastructure.db.seed import seed_demo_users  # noqa: E402
from shared.infrastructure.db.session import (  # noqa: E402
    create_db_engine,
    create_session_factory,
)


def main(argv: list[str] | None = None) -> int:
    """解析参数、写入演示账号并打印新增账号数量（不打印密码或哈希）。

    Args:
        argv: 命令行参数列表，None 表示读取 sys.argv。

    Returns:
        进程退出码：0 成功。

    Raises:
        SystemExit: 缺少密码或数据库尚未迁移时以非 0 退出。
    """
    parser = argparse.ArgumentParser(
        description="写入演示账号（planner / buyer / viewer / finance）"
    )
    parser.add_argument(
        "--password",
        default=os.environ.get("DEMO_USER_PASSWORD"),
        help="演示账号密码；缺省读取环境变量 DEMO_USER_PASSWORD",
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="控制面 SQLite 连接串；缺省读取 Settings.DATABASE_URL",
    )
    args = parser.parse_args(argv)
    if not args.password or not args.password.strip():
        parser.error("必须通过 --password 或环境变量 DEMO_USER_PASSWORD 提供演示密码")

    database_url = args.database_url or get_settings().database_url
    engine = create_db_engine(database_url)
    try:
        if not inspect(engine).has_table("users"):
            print("控制面表不存在，请先执行: alembic upgrade head", file=sys.stderr)
            return 1
        with create_session_factory(engine)() as session:
            created = seed_demo_users(session, args.password)
    finally:
        engine.dispose()

    print(f"seed_demo_users: created {len(created)} accounts: {', '.join(created) or '-'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
