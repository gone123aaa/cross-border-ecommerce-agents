"""控制面数据库迁移测试：临时 SQLite 下验证 Alembic 升降级、建表与默认策略种子。"""

import json
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import inspect, text

from alembic import command
from shared.infrastructure.db.base import Base
from shared.infrastructure.db.models import REGISTERED_TABLES
from shared.infrastructure.db.session import create_db_engine, create_session_factory

REPO_ROOT = Path(__file__).resolve().parents[2]

EXPECTED_TABLES = {
    "users",
    "policy_versions",
    "runs",
    "run_checkpoints",
    "drafts",
    "approvals",
    "purchase_orders",
    "action_ledger",
    "idempotency_keys",
    "research_runs",
    "research_results",
}


def _db_url(tmp_path: Path) -> str:
    return f"sqlite:///{tmp_path / 'control_plane.db'}"


def _alembic_config(db_url: str) -> Config:
    # 显式传入临时库 URL，确保迁移测试不读取本机 .env。
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def test_upgrade_creates_control_plane_tables_and_seeds_active_policy(tmp_path: Path) -> None:
    url = _db_url(tmp_path)
    command.upgrade(_alembic_config(url), "head")

    engine = create_db_engine(url)
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        assert EXPECTED_TABLES.issubset(tables)

        session = create_session_factory(engine)()
        try:
            rows = session.execute(
                text(
                    "SELECT version, thresholds_json, is_active FROM policy_versions "
                    "ORDER BY id"
                )
            ).all()
        finally:
            session.close()
    finally:
        engine.dispose()

    assert len(rows) == 1
    version, thresholds_json, is_active = rows[0]
    assert version == "v1"
    assert bool(is_active) is True
    thresholds = json.loads(thresholds_json)
    assert thresholds["auto_limit"] == "10000"
    assert thresholds["approval_limit"] == "500000"
    assert thresholds["autonomy_level"] == "auto"


def test_downgrade_drops_tables_and_upgrade_is_repeatable(tmp_path: Path) -> None:
    url = _db_url(tmp_path)
    cfg = _alembic_config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")

    engine = create_db_engine(url)
    try:
        tables_after_downgrade = set(inspect(engine).get_table_names())
        assert tables_after_downgrade.isdisjoint(EXPECTED_TABLES)
    finally:
        engine.dispose()

    command.upgrade(cfg, "head")
    engine = create_db_engine(url)
    try:
        tables = set(inspect(engine).get_table_names())
        assert EXPECTED_TABLES.issubset(tables)
        session = create_session_factory(engine)()
        try:
            count = session.execute(text("SELECT COUNT(*) FROM policy_versions")).scalar_one()
        finally:
            session.close()
    finally:
        engine.dispose()

    assert count == 1


def test_migration_only_creates_control_plane_tables(tmp_path: Path) -> None:
    url = _db_url(tmp_path)
    command.upgrade(_alembic_config(url), "head")

    engine = create_db_engine(url)
    try:
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()

    # 控制面只落本地状态，不存 ERP 主数据（商品/库存/销量/供应商报价等）。
    assert tables - {"alembic_version"} == EXPECTED_TABLES
    for forbidden in ("products", "inventory", "sales", "suppliers", "supplier_quotes"):
        assert forbidden not in tables


def test_orm_metadata_matches_migration_tables(tmp_path: Path) -> None:
    url = _db_url(tmp_path)
    command.upgrade(_alembic_config(url), "head")

    engine = create_db_engine(url)
    try:
        inspector = inspect(engine)
        migrated_columns = {
            table: {column["name"] for column in inspector.get_columns(table)}
            for table in EXPECTED_TABLES
        }
    finally:
        engine.dispose()

    assert set(Base.metadata.tables) == EXPECTED_TABLES
    assert set(REGISTERED_TABLES) == EXPECTED_TABLES
    for table in EXPECTED_TABLES:
        assert set(Base.metadata.tables[table].columns.keys()) == migrated_columns[table]


@pytest.mark.parametrize(
    "unique_column",
    [
        ("users", "username"),
        ("policy_versions", "version"),
        ("drafts", "idempotency_key"),
        ("purchase_orders", "idempotency_key"),
        ("purchase_orders", "po_no"),
    ],
)
def test_migration_declares_expected_unique_constraints(
    tmp_path: Path, unique_column: tuple[str, str]
) -> None:
    table, column = unique_column
    url = _db_url(tmp_path)
    command.upgrade(_alembic_config(url), "head")

    engine = create_db_engine(url)
    try:
        inspector = inspect(engine)
        unique_sets = [
            set(constraint["column_names"])
            for constraint in inspector.get_unique_constraints(table)
        ]
        indexes = [
            set(index["column_names"]) for index in inspector.get_indexes(table) if index["unique"]
        ]
    finally:
        engine.dispose()

    assert any({column} in candidates for candidates in (unique_sets, indexes))


def test_research_results_unique_per_run_step(tmp_path: Path) -> None:
    """同一调研运行下每个步骤最多一条结果记录。"""
    url = _db_url(tmp_path)
    command.upgrade(_alembic_config(url), "head")

    engine = create_db_engine(url)
    try:
        inspector = inspect(engine)
        unique_sets = [
            set(constraint["column_names"])
            for constraint in inspector.get_unique_constraints("research_results")
        ]
        indexes = [
            set(index["column_names"])
            for index in inspector.get_indexes("research_results")
            if index["unique"]
        ]
    finally:
        engine.dispose()

    assert {"run_id", "step"} in unique_sets or {"run_id", "step"} in indexes
