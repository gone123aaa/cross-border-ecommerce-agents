"""补货扫描 CLI 脚本集成测试：临时 SQLite + 假主数据，不读取本机 .env、不触真实 ERP。"""

from __future__ import annotations

import importlib.util
from decimal import Decimal
from pathlib import Path
from types import ModuleType

import pytest
from alembic.config import Config

from alembic import command
from contexts.supply_chain.domain.models import (
    DataSourceError,
    ReplenishmentItemStatus,
    ReplenishmentReferenceItem,
    ReplenishmentScanStatus,
    ScanTrigger,
)
from contexts.supply_chain.infrastructure.repositories import SqlReplenishmentScanRepository
from shared.infrastructure.config import Settings
from shared.infrastructure.db.session import create_db_engine, create_session_factory
from tests.integration.orchestration_support import AS_OF, SKU, FakeMasterData

REPO_ROOT = Path(__file__).resolve().parents[2]


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def _load_script() -> ModuleType:
    path = REPO_ROOT / "scripts" / "scan_replenishment.py"
    spec = importlib.util.spec_from_file_location("scan_replenishment_script", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _settings(db_url: str, **overrides: object) -> Settings:
    params: dict[str, object] = {
        "database_url": db_url,
        "jwt_secret": "unit-test-jwt-secret-0123456789abcdef",
        "erp_app_id": "",
        "erp_app_secret": "",
        "replenishment_scan_as_of": "2026-03-31",
    }
    params.update(overrides)
    return Settings(_env_file=None, **params)


@pytest.fixture
def migrated_url(tmp_path: Path) -> str:
    url = f"sqlite:///{tmp_path / 'scan_script.db'}"
    command.upgrade(_alembic_config(url), "head")
    return url


def _read_scans(db_url: str) -> tuple[list, list]:
    engine = create_db_engine(db_url)
    try:
        with create_session_factory(engine)() as session:
            repo = SqlReplenishmentScanRepository(session)
            from sqlalchemy import text

            ids = [
                row[0]
                for row in session.execute(
                    text("SELECT id FROM replenishment_scans ORDER BY created_at")
                ).all()
            ]
            scans = [repo.get_scan(scan_id) for scan_id in ids]
            items = [repo.list_items(scan_id) for scan_id in ids]
            return scans, items
    finally:
        engine.dispose()


def test_script_runs_scan_synchronously_with_script_trigger(
    migrated_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """脚本同步执行扫描：落库批次与明细，使用 script 触发来源且不打印凭据。"""
    script = _load_script()
    master = FakeMasterData()
    master.replenishment_items = [
        ReplenishmentReferenceItem(
            sku=SKU,
            suggested_qty=Decimal("72"),
            daily_sales=Decimal("4"),
            urgency="中",
            status_text="待处理",
            suggested_purchase_date=AS_OF,
        )
    ]

    code = script.main(
        ["--as-of", "2026-03-31", "--limit", "1", "--database-url", migrated_url],
        settings=_settings(migrated_url),
        master_data=master,
    )

    assert code == 0
    captured = capsys.readouterr()
    assert "status=completed" in captured.out
    assert "as_of=2026-03-31" in captured.out
    assert "scanned=1" in captured.out
    assert "suggested=1" in captured.out
    assert "unit-test-jwt-secret" not in captured.out
    assert "unit-test-jwt-secret" not in captured.err
    assert master.scan_context_calls == 1

    scans, items = _read_scans(migrated_url)
    assert len(scans) == 1
    scan = scans[0]
    assert scan is not None
    assert scan.status is ReplenishmentScanStatus.COMPLETED
    assert scan.trigger is ScanTrigger.SCRIPT
    assert scan.triggered_by == "script"
    assert scan.as_of == AS_OF
    assert len(items[0]) == 1
    assert items[0][0].status is ReplenishmentItemStatus.SUGGESTED
    assert items[0][0].suggested_qty == 72


def test_script_uses_configured_default_observation_day(
    migrated_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """未传 --as-of 时使用配置中的默认观察日。"""
    script = _load_script()
    code = script.main(
        ["--limit", "1"],
        settings=_settings(migrated_url, replenishment_scan_as_of="2026-01-31"),
        master_data=FakeMasterData(),
    )
    assert code == 0
    captured = capsys.readouterr()
    assert "as_of=2026-01-31" in captured.out
    assert "stopped=1" in captured.out


def test_script_failure_returns_nonzero_and_sanitizes_output(
    migrated_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """主数据读取失败时批次 failed、退出码 1，并输出脱敏错误摘要。"""
    script = _load_script()
    master = FakeMasterData()
    master.errors["load_scan_context"] = DataSourceError("ERP down")
    code = script.main(
        ["--as-of", "2026-03-31"],
        settings=_settings(migrated_url),
        master_data=master,
    )
    assert code == 1
    captured = capsys.readouterr()
    assert "status=failed" in captured.out
    assert "外部 ERP 数据读取失败" in captured.err
    assert "unit-test-jwt-secret" not in captured.err


def test_script_reports_missing_tables_and_validates_args(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """未迁移数据库返回非 0；非法参数由 argparse 拒绝。"""
    script = _load_script()
    empty_url = f"sqlite:///{tmp_path / 'empty.db'}"
    code = script.main(["--as-of", "2026-03-31"], settings=_settings(empty_url))
    assert code == 1
    assert "alembic upgrade head" in capsys.readouterr().err

    with pytest.raises(SystemExit):
        script.main(["--limit", "0"])
    with pytest.raises(SystemExit):
        script.main(["--limit", "501"])
    with pytest.raises(SystemExit):
        script.main(["--as-of", "bad-date"])
    with pytest.raises(SystemExit):
        script.main(["--skus", " , "])


def test_script_skus_filter_marks_unmatched_failed(
    migrated_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """--skus 仅保留补货清单内 SKU；全部不匹配时扫描失败并返回非 0。"""
    script = _load_script()
    master = FakeMasterData()
    master.replenishment_items = [
        ReplenishmentReferenceItem(sku=SKU, suggested_qty=Decimal("10"))
    ]
    code = script.main(
        ["--as-of", "2026-03-31", "--skus", "NOT-IN-POOL"],
        settings=_settings(migrated_url),
        master_data=master,
    )
    assert code == 1
    captured = capsys.readouterr()
    assert "status=failed" in captured.out
    assert "指定的 SKU 不在待补货清单中" in captured.err
