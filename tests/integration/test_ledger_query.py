"""审计看板账本查询集成测试：多维过滤 + 按结果/风险聚合（FR-040 / ACC-019）。"""

from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from contexts.supply_chain.application.services import query_ledger
from contexts.supply_chain.domain.models import (
    ActionLedgerEntry,
    ActionType,
    LedgerFilter,
    RiskLevel,
)
from contexts.supply_chain.infrastructure.repositories import SqlActionLedgerRepository
from shared.infrastructure.db.session import create_db_engine, create_session_factory

REPO_ROOT = Path(__file__).resolve().parents[2]


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture
def session_factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    url = f"sqlite:///{tmp_path / 'ledger_query.db'}"
    command.upgrade(_alembic_config(url), "head")
    engine = create_db_engine(url)
    try:
        yield create_session_factory(engine)
    finally:
        engine.dispose()


@pytest.fixture
def make_session(
    session_factory: sessionmaker[Session],
) -> Iterator[Callable[[], Session]]:
    sessions: list[Session] = []

    def _make() -> Session:
        session = session_factory()
        sessions.append(session)
        return session

    yield _make
    for session in sessions:
        session.close()


def _seed(repo: SqlActionLedgerRepository) -> None:
    """写入 5 条覆盖动作类型、风险、结果、对象与日期的账本记录。"""
    entries = [
        ActionLedgerEntry(
            action_type=ActionType.READ,
            object_type="inventory",
            object_id="TEE-RD-S",
            result="success",
            created_at=datetime(2026, 3, 1, 9, 0, tzinfo=UTC),
        ),
        ActionLedgerEntry(
            action_type=ActionType.CREATE_PURCHASE_ORDER,
            object_type="purchase_order",
            object_id="po-1",
            result="success",
            risk_level=RiskLevel.MEDIUM,
            approval_id="apr-1",
            idempotency_key="idem-po-1",
            policy_version="v1",
            created_at=datetime(2026, 3, 5, 10, 0, tzinfo=UTC),
        ),
        ActionLedgerEntry(
            action_type=ActionType.SUBMIT_PURCHASE_ORDER,
            object_type="purchase_order",
            object_id="po-1",
            result="rejected",
            risk_level=RiskLevel.HIGH,
            approval_id="apr-2",
            policy_version="v1",
            created_at=datetime(2026, 3, 10, 0, 30, tzinfo=UTC),
        ),
        ActionLedgerEntry(
            action_type=ActionType.CREATE_PURCHASE_ORDER,
            object_type="purchase_order",
            object_id="po-2",
            result="denied",
            risk_level=RiskLevel.HIGH,
            policy_version="v2",
            created_at=datetime(2026, 3, 11, 12, 0, tzinfo=UTC),
        ),
        ActionLedgerEntry(
            action_type=ActionType.READ,
            object_type="run",
            object_id="run-1",
            result="success",
            created_at=datetime(2026, 3, 20, 8, 0, tzinfo=UTC),
        ),
    ]
    for entry in entries:
        repo.append(entry)


def test_query_ledger_filters_and_aggregates_by_result_and_risk(
    make_session: Callable[[], Session],
) -> None:
    """按结果过滤返回对应记录，并同时返回该过滤条件下的计数聚合。"""
    _seed(SqlActionLedgerRepository(make_session()))
    reader = SqlActionLedgerRepository(make_session())

    result = query_ledger(reader, LedgerFilter(result="success"))

    assert [entry.object_id for entry in result.entries] == [
        "TEE-RD-S",
        "po-1",
        "run-1",
    ]
    assert result.aggregate.total == 3
    assert result.aggregate.by_result == {"success": 3}
    assert result.aggregate.by_risk == {"unknown": 2, "medium": 1}


def test_query_ledger_combines_action_risk_object_and_time_filters(
    make_session: Callable[[], Session],
) -> None:
    """动作类型 + 风险 + 对象 + 时间区间组合过滤，聚合只统计过滤后的记录。"""
    _seed(SqlActionLedgerRepository(make_session()))
    reader = SqlActionLedgerRepository(make_session())

    result = query_ledger(
        reader,
        LedgerFilter(
            action_type=ActionType.CREATE_PURCHASE_ORDER,
            risk_level=RiskLevel.MEDIUM,
            object_type="purchase_order",
            object_id="po-1",
            start_date=date(2026, 3, 5),
            end_date=date(2026, 3, 5),
        ),
    )

    assert [entry.object_id for entry in result.entries] == ["po-1"]
    assert result.entries[0].approval_id == "apr-1"
    assert result.aggregate.total == 1
    assert result.aggregate.by_result == {"success": 1}
    assert result.aggregate.by_risk == {"medium": 1}


def test_query_ledger_time_range_only_matches_created_at(
    make_session: Callable[[], Session],
) -> None:
    """时间区间边界为日期闭区间，且无匹配时返回空列表与零计数。"""
    _seed(SqlActionLedgerRepository(make_session()))
    reader = SqlActionLedgerRepository(make_session())

    ranged = query_ledger(
        reader,
        LedgerFilter(start_date=date(2026, 3, 10), end_date=date(2026, 3, 11)),
    )
    assert [entry.object_id for entry in ranged.entries] == ["po-1", "po-2"]
    assert ranged.aggregate.total == 2
    assert ranged.aggregate.by_result == {"rejected": 1, "denied": 1}
    assert ranged.aggregate.by_risk == {"high": 2}

    empty = query_ledger(
        reader,
        LedgerFilter(start_date=date(2026, 4, 1), end_date=date(2026, 4, 30)),
    )
    assert empty.entries == []
    assert empty.aggregate.total == 0
    assert empty.aggregate.by_result == {}
    assert empty.aggregate.by_risk == {}
