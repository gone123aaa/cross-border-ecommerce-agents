"""控制面数据库迁移测试：临时 SQLite 下验证 Alembic 升降级、建表与默认策略种子。"""

import json
from datetime import date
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
    "profit_analyses",
    "platform_modules",
    "platform_policy_versions",
    "platform_action_ledger",
    "replenishment_scans",
    "replenishment_scan_items",
    "replenishment_scan_schedule",
    "ads_analysis_runs",
    "ads_experiments",
    "cs_analyses",
    "cs_model_test_runs",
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


def test_profit_migration_preserves_existing_tables_and_supports_snapshot_versions(
    tmp_path: Path,
) -> None:
    """验证快照字段、索引、父版本引用，以及升级和降级对旧数据的影响。"""
    url = _db_url(tmp_path)
    cfg = _alembic_config(url)
    command.upgrade(cfg, "0002_research_tables")

    engine = create_db_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(text("UPDATE policy_versions SET is_active = 0 WHERE version = 'v1'"))
        command.upgrade(cfg, "head")
        inspector = inspect(engine)
        assert set(inspector.get_table_names()) == EXPECTED_TABLES | {"alembic_version"}
        assert inspector.get_pk_constraint("profit_analyses")["constrained_columns"] == ["id"]
        assert {
            fk["referred_table"]: (fk["constrained_columns"], fk["referred_columns"])
            for fk in inspector.get_foreign_keys("profit_analyses")
        } == {"profit_analyses": (["parent_id"], ["id"])}
        assert {
            tuple(index["column_names"]) for index in inspector.get_indexes("profit_analyses")
        } == {("analysis_type", "business_date"), ("created_by",)}
        with engine.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
                "0010_cs_operations"
            )
            assert conn.execute(text("SELECT is_active FROM policy_versions")).scalar_one() == 0

        from shared.infrastructure.db.models.profit_recon import ProfitAnalysisModel

        fields = {
            "analysis_type": "profit_bridge",
            "caliber_version": "real-v1",
            "business_date": date(2026, 12, 1),
            "as_of_date": date(2026, 12, 25),
            "params_json": '{"sku":"TEST-SKU"}',
            "created_by": "finance",
        }
        session_factory = create_session_factory(engine)
        with session_factory.begin() as session:
            session.add(
                ProfitAnalysisModel(id="original", result_json='{"profit":"100.00"}', **fields)
            )
        with session_factory.begin() as session:
            session.add(
                ProfitAnalysisModel(
                    id="refresh",
                    parent_id="original",
                    version_no=2,
                    result_json='{"profit":"90.00"}',
                    **fields,
                )
            )
        with session_factory() as session:
            original = session.get(ProfitAnalysisModel, "original")
            refresh = session.get(ProfitAnalysisModel, "refresh")
            assert original is not None and refresh is not None
            assert (
                original.parent_id,
                original.version_no,
                refresh.parent_id,
                refresh.version_no,
            ) == (None, 1, "original", 2)
            assert original.created_at is not None
            assert original.params_json == fields["params_json"]
            assert original.result_json == '{"profit":"100.00"}'
            assert refresh.result_json == '{"profit":"90.00"}'

        command.downgrade(cfg, "0002_research_tables")
        assert set(inspect(engine).get_table_names()) == (
            EXPECTED_TABLES
            - {
                "profit_analyses",
                "platform_modules",
                "platform_policy_versions",
                "platform_action_ledger",
                "replenishment_scans",
                "replenishment_scan_items",
                "replenishment_scan_schedule",
                "ads_analysis_runs",
                "ads_experiments",
                "cs_analyses",
                "cs_model_test_runs",
            }
            | {"alembic_version"}
        )
        with engine.connect() as conn:
            assert conn.execute(text("SELECT is_active FROM policy_versions")).scalar_one() == 0
    finally:
        engine.dispose()


def test_schedule_migration_seeds_default_disabled_schedule(tmp_path: Path) -> None:
    """迁移 0007 种入单行定时扫描配置：默认暂停、每日 08:00、观察日为空。"""
    url = _db_url(tmp_path)
    command.upgrade(_alembic_config(url), "head")
    engine = create_db_engine(url)
    try:
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, enabled, daily_time, as_of, updated_by "
                    "FROM replenishment_scan_schedule"
                )
            ).all()
    finally:
        engine.dispose()
    assert len(rows) == 1
    row = rows[0]
    assert row.id == "default"
    assert bool(row.enabled) is False
    assert row.daily_time == "08:00"
    assert row.as_of is None
    assert row.updated_by == "system"


def test_policy_version_created_by_migration_backfills_and_downgrade(
    tmp_path: Path,
) -> None:
    """迁移 0008：为两张策略版本表增加 created_by 并回填既有行为 system，可降级。"""
    url = _db_url(tmp_path)
    cfg = _alembic_config(url)
    command.upgrade(cfg, "0007_replenishment_scan_schedule")

    engine = create_db_engine(url)
    try:
        inspector = inspect(engine)
        assert "created_by" not in {
            column["name"] for column in inspector.get_columns("policy_versions")
        }
        assert "created_by" not in {
            column["name"] for column in inspector.get_columns("platform_policy_versions")
        }
        command.upgrade(cfg, "0008_policy_version_created_by")
        inspector = inspect(engine)
        assert "created_by" in {
            column["name"] for column in inspector.get_columns("policy_versions")
        }
        assert "created_by" in {
            column["name"] for column in inspector.get_columns("platform_policy_versions")
        }
        with engine.connect() as conn:
            assert conn.execute(
                text("SELECT version, created_by FROM policy_versions ORDER BY id")
            ).all() == [("v1", "system")]
            assert conn.execute(
                text(
                    "SELECT module_key, version, created_by FROM platform_policy_versions "
                    "ORDER BY id"
                )
            ).all() == [("supply_chain", "v1", "system")]
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
                "0008_policy_version_created_by"
            )
        command.downgrade(cfg, "0007_replenishment_scan_schedule")
        inspector = inspect(engine)
        assert "created_by" not in {
            column["name"] for column in inspector.get_columns("policy_versions")
        }
        assert "created_by" not in {
            column["name"] for column in inspector.get_columns("platform_policy_versions")
        }
        with engine.connect() as conn:
            assert conn.execute(
                text("SELECT version FROM policy_versions ORDER BY id")
            ).all() == [("v1",)]
    finally:
        engine.dispose()


def test_run_llm_explanation_migration_keeps_legacy_rows_null(tmp_path: Path) -> None:
    """迁移 0009：runs 新增可空 llm_explanation_json，既有无值行保持 NULL，可降级。"""
    url = _db_url(tmp_path)
    cfg = _alembic_config(url)
    command.upgrade(cfg, "0008_policy_version_created_by")

    engine = create_db_engine(url)
    try:
        inspector = inspect(engine)
        assert "llm_explanation_json" not in {
            column["name"] for column in inspector.get_columns("runs")
        }
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO runs (id, sku, as_of, idempotency_key, status, "
                    "explanation, created_by, created_at, updated_at) VALUES "
                    "('legacy-run', 'SKU-LEGACY', '2026-03-31', 'legacy-key', "
                    "'stopped', '历史解释', 'planner', "
                    "'2026-03-31 00:00:00', '2026-03-31 00:00:00')"
                )
            )
        command.upgrade(cfg, "head")
        inspector = inspect(engine)
        columns = {column["name"]: column for column in inspector.get_columns("runs")}
        assert "llm_explanation_json" in columns
        assert columns["llm_explanation_json"]["nullable"] is True
        with engine.connect() as conn:
            assert conn.execute(
                text("SELECT llm_explanation_json FROM runs WHERE id = 'legacy-run'")
            ).scalar_one() is None
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == (
                "0010_cs_operations"
            )

        command.downgrade(cfg, "0008_policy_version_created_by")
        inspector = inspect(engine)
        assert "llm_explanation_json" not in {
            column["name"] for column in inspector.get_columns("runs")
        }
        with engine.connect() as conn:
            assert conn.execute(
                text("SELECT explanation FROM runs WHERE id = 'legacy-run'")
            ).scalar_one() == "历史解释"
    finally:
        engine.dispose()
