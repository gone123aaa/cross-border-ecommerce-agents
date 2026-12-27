"""补货扫描脚本：从 ERP 补货清单挑出待补货 SKU，逐 SKU 试算补货建议并落库。

用法（仓库根目录）：
    .venv/Scripts/python.exe scripts/scan_replenishment.py --as-of 2026-11-19
    .venv/Scripts/python.exe scripts/scan_replenishment.py --as-of 2026-11-19 --limit 20
    .venv/Scripts/python.exe scripts/scan_replenishment.py --as-of 2026-11-19 --skus SKU-1,SKU-2

可由 Windows 任务计划 / cron 定时调用；观察日缺省读取配置 REPLENISHMENT_SCAN_AS_OF
（为空回退 ERP_DEMO_AS_OF）。脚本不打印任何凭据或联系人字段。
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path
from typing import Any

# 直接运行脚本时确保仓库根目录在导入路径中。
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy import inspect  # noqa: E402

from contexts.supply_chain.domain.models import (  # noqa: E402
    ReplenishmentScanStatus,
    Role,
    ScanTrigger,
)
from contexts.supply_chain.interface.dependencies import (  # noqa: E402
    build_supply_chain_container,
)
from shared.infrastructure.config import Settings, get_settings  # noqa: E402
from shared.infrastructure.db.session import (  # noqa: E402
    create_db_engine,
    create_session_factory,
)


def _parse_date(value: str) -> date:
    """解析 --as-of 参数为 ISO 日期。"""
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise argparse.ArgumentTypeError("观察日必须是 YYYY-MM-DD 格式") from exc


def _parse_limit(value: str) -> int:
    """解析 --limit 参数为 1~500 的整数。"""
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("limit 必须是整数") from exc
    if parsed < 1 or parsed > 500:
        raise argparse.ArgumentTypeError("limit 必须在 1~500 之间")
    return parsed


def _parse_skus(value: str) -> list[str]:
    """解析逗号分隔的 --skus 列表。"""
    items = [item.strip() for item in value.split(",") if item.strip()]
    if not items:
        raise argparse.ArgumentTypeError("skus 不能为空")
    return items


def main(
    argv: list[str] | None = None,
    *,
    settings: Settings | None = None,
    master_data: Any | None = None,
) -> int:
    """执行一次补货扫描并打印批次统计（不打印凭据）。

    Args:
        argv: 命令行参数列表，None 表示读取 sys.argv。
        settings: 可选显式配置（测试注入）；缺省读取环境/.env。
        master_data: 可选只读主数据适配器覆盖（测试注入假数据）；缺省真实 ERP 只读适配器。

    Returns:
        进程退出码：扫描批次 completed 返回 0，失败返回 1。
    """
    parser = argparse.ArgumentParser(description="执行一次补货扫描并把补货建议落库")
    parser.add_argument(
        "--as-of",
        type=_parse_date,
        default=None,
        help="观察日 YYYY-MM-DD；缺省取配置默认观察日",
    )
    parser.add_argument(
        "--limit",
        type=_parse_limit,
        default=None,
        help="最多扫描的补货清单 SKU 数量（1~500）；缺省扫描全部",
    )
    parser.add_argument(
        "--skus",
        type=_parse_skus,
        default=None,
        help="限定扫描的 SKU 列表（逗号分隔）；仅保留补货清单内的 SKU",
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="控制面 SQLite 连接串；缺省读取 Settings.DATABASE_URL",
    )
    args = parser.parse_args(argv)
    cfg = settings if settings is not None else get_settings()
    if args.database_url:
        cfg = cfg.model_copy(update={"database_url": args.database_url})
    engine = create_db_engine(cfg.database_url)
    try:
        if not inspect(engine).has_table("replenishment_scans"):
            print("补货扫描表不存在，请先执行: alembic upgrade head", file=sys.stderr)
            return 1
        session_factory = create_session_factory(engine)
        container = build_supply_chain_container(cfg, session_factory, master_data=master_data)
        with session_factory() as session:
            scan = container.service(session).run_replenishment_scan(
                as_of=args.as_of,
                limit=args.limit,
                skus=args.skus,
                role=Role.PLANNER,
                trigger=ScanTrigger.SCRIPT,
                triggered_by="script",
            )
    finally:
        engine.dispose()

    print(
        f"scan {scan.scan_id}: status={scan.status.value} as_of={scan.as_of.isoformat()} "
        f"scanned={scan.scanned_count} suggested={scan.suggested_count} "
        f"no_replenishment={scan.no_replenishment_count} stopped={scan.stopped_count} "
        f"failed={scan.failed_count}"
    )
    if scan.error_message:
        print(f"error: {scan.error_message}", file=sys.stderr)
    return 0 if scan.status is ReplenishmentScanStatus.COMPLETED else 1


if __name__ == "__main__":
    raise SystemExit(main())
