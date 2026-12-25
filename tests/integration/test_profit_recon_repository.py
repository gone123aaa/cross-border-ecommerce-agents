"""利润与对账快照仓储测试：临时 SQLite 下验证 JSON 往返、分页与版本链。"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from contexts.profit_recon.domain.models import AnalysisRecord
from contexts.profit_recon.infrastructure.repositories import SqlProfitAnalysisRepository
from tests.api.api_support import prepare_session_factory


@pytest.fixture
def session_factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine, factory = prepare_session_factory(f"sqlite:///{tmp_path / 'profit.db'}")
    try:
        yield factory
    finally:
        engine.dispose()


def _record(
    analysis_id: str,
    *,
    analysis_type: str = "profit_bridge",
    version_no: int = 1,
    parent_id: str | None = None,
    created_at: datetime | None = None,
) -> AnalysisRecord:
    return AnalysisRecord(
        id=analysis_id,
        analysis_type=analysis_type,
        params={"skus": ["SKU-A"], "start": "2026-01-01", "end": "2026-01-31"},
        caliber_version="real-v1",
        business_date=date(2026, 1, 31),
        as_of_date=date(2026, 1, 31),
        version_no=version_no,
        parent_id=parent_id,
        result={"netSales": "20.56", "deductions": [{"key": "combined_fee"}]},
        created_by="finance",
        created_at=created_at or datetime(2026, 12, 25, 8, 0, tzinfo=UTC),
    )


def test_save_get_roundtrip_preserves_json_and_times(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        repo = SqlProfitAnalysisRepository(session)
        saved = repo.save(_record("a1"))
        assert saved.id == "a1" and saved.result["netSales"] == "20.56"
        assert saved.params["skus"] == ["SKU-A"] and saved.parent_id is None
        assert saved.business_date == date(2026, 1, 31) and saved.as_of_date == date(2026, 1, 31)
        assert (
            saved.created_at.tzinfo is not None
            and saved.created_at.utcoffset().total_seconds() == 0
        )
        loaded = repo.get("a1")
        assert loaded == saved
        assert repo.get("missing") is None


def test_list_filters_orders_and_paginates(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as session:
        repo = SqlProfitAnalysisRepository(session)
        repo.save(_record("old", created_at=datetime(2026, 12, 1, tzinfo=UTC)))
        repo.save(
            _record(
                "new", analysis_type="reconciliation", created_at=datetime(2026, 12, 2, tzinfo=UTC)
            )
        )
        repo.save(_record("mid", created_at=datetime(2026, 12, 3, tzinfo=UTC)))
        items, total = repo.list(analysis_type=None, page=1, page_size=2)
        assert [item.id for item in items] == ["mid", "new"] and total == 3
        items2, total2 = repo.list(page=2, page_size=2)
        assert [item.id for item in items2] == ["old"] and total2 == 3
        filtered, total3 = repo.list(analysis_type="reconciliation")
        assert [item.id for item in filtered] == ["new"] and total3 == 1


def test_list_chain_walks_versions_from_any_node(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as session:
        repo = SqlProfitAnalysisRepository(session)
        repo.save(_record("root"))
        repo.save(_record("v2", version_no=2, parent_id="root"))
        repo.save(_record("v3", version_no=3, parent_id="v2"))
        repo.save(_record("other"))
        chain = repo.list_chain("v2")
        assert sorted(item.version_no for item in chain) == [1, 2, 3]
        assert {item.id for item in chain} == {"root", "v2", "v3"}
        assert [item.version_no for item in repo.list_chain("other")] == [1]


def test_update_result_merges_persisted_snapshot(session_factory: sessionmaker[Session]) -> None:
    with session_factory() as session:
        repo = SqlProfitAnalysisRepository(session)
        repo.save(_record("a1"))
        updated = repo.update_result(
            "a1", {"netSales": "20.56", "confirmation": {"confirmedBy": "finance"}}
        )
        assert updated is not None and updated.result["confirmation"]["confirmedBy"] == "finance"
        assert updated.params["skus"] == ["SKU-A"] and updated.created_by == "finance"
        assert repo.update_result("missing", {}) is None
