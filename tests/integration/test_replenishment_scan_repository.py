"""补货扫描批次与明细仓储集成测试：临时 SQLite + Alembic 迁移，不依赖本机 .env。"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy.orm import Session

from alembic import command
from contexts.supply_chain.domain.models import (
    ApprovalRoute,
    PolicyDecision,
    ReplenishmentItemStatus,
    ReplenishmentScan,
    ReplenishmentScanItem,
    ReplenishmentScanSchedule,
    ReplenishmentScanStatus,
    RiskLevel,
    ScanTrigger,
    StopReason,
)
from contexts.supply_chain.infrastructure.repositories import (
    SqlReplenishmentScanRepository,
    SqlReplenishmentScanScheduleRepository,
)
from shared.infrastructure.db.session import create_db_engine, create_session_factory

REPO_ROOT = Path(__file__).resolve().parents[2]


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture
def make_session(
    tmp_path: Path,
) -> Iterator[Callable[[], Session]]:
    url = f"sqlite:///{tmp_path / 'scan_repository.db'}"
    command.upgrade(_alembic_config(url), "head")
    engine = create_db_engine(url)
    sessions: list[Session] = []

    def _make() -> Session:
        session = create_session_factory(engine)()
        sessions.append(session)
        return session

    yield _make
    for session in sessions:
        session.close()
    engine.dispose()


def _make_scan(
    scan_id: str,
    *,
    as_of: date = date(2026, 1, 31),
    status: ReplenishmentScanStatus = ReplenishmentScanStatus.COMPLETED,
    trigger: ScanTrigger = ScanTrigger.MANUAL,
    started_at: datetime | None = None,
    finished_at: datetime | None = None,
    suggested_count: int = 0,
) -> ReplenishmentScan:
    base = datetime(2026, 12, 26, 8, 0, tzinfo=UTC)
    return ReplenishmentScan(
        scan_id=scan_id,
        as_of=as_of,
        status=status,
        trigger=trigger,
        triggered_by="planner",
        params_json='{"limit": 50}',
        scanned_count=3,
        suggested_count=suggested_count,
        no_replenishment_count=1,
        stopped_count=1,
        failed_count=0,
        started_at=started_at or base,
        finished_at=finished_at,
    )


def test_save_scan_and_query_latest_completed_and_running(
    make_session: Callable[[], Session],
) -> None:
    """批次保存与读取：最近成功批次按完成时间取最新，运行中批次可查询。"""
    repo = SqlReplenishmentScanRepository(make_session())
    base = datetime(2026, 12, 26, 8, 0, tzinfo=UTC)
    repo.save_scan(
        _make_scan(
            "scan-old",
            status=ReplenishmentScanStatus.COMPLETED,
            started_at=base,
            finished_at=base + timedelta(minutes=1),
            suggested_count=1,
        )
    )
    repo.save_scan(
        _make_scan(
            "scan-new",
            status=ReplenishmentScanStatus.COMPLETED,
            started_at=base + timedelta(minutes=5),
            finished_at=base + timedelta(minutes=6),
            suggested_count=2,
        )
    )
    repo.save_scan(
        _make_scan(
            "scan-failed",
            status=ReplenishmentScanStatus.FAILED,
            started_at=base + timedelta(minutes=10),
            finished_at=base + timedelta(minutes=11),
        )
    )
    repo.save_scan(
        _make_scan(
            "scan-running",
            status=ReplenishmentScanStatus.RUNNING,
            started_at=base + timedelta(minutes=15),
            finished_at=None,
        )
    )

    fetched = repo.get_scan("scan-new")
    assert fetched is not None
    assert fetched.scan_id == "scan-new"
    assert fetched.as_of == date(2026, 1, 31)
    assert fetched.status is ReplenishmentScanStatus.COMPLETED
    assert fetched.trigger is ScanTrigger.MANUAL
    assert fetched.triggered_by == "planner"
    assert fetched.params_json == '{"limit": 50}'
    assert fetched.scanned_count == 3
    assert fetched.suggested_count == 2
    assert fetched.no_replenishment_count == 1
    assert fetched.stopped_count == 1
    assert fetched.failed_count == 0
    assert fetched.started_at == base + timedelta(minutes=5)
    assert fetched.finished_at == base + timedelta(minutes=6)
    assert fetched.created_at is not None and fetched.created_at.tzinfo is not None

    latest = repo.get_latest_completed_scan()
    assert latest is not None
    assert latest.scan_id == "scan-new"

    running = repo.get_running_scan()
    assert running is not None
    assert running.scan_id == "scan-running"
    assert repo.get_scan("missing") is None


def test_save_items_roundtrip_filter_and_limit(make_session: Callable[[], Session]) -> None:
    """明细保存与查询：字段往返、按状态过滤、保持顺序与 limit 截断。"""
    repo = SqlReplenishmentScanRepository(make_session())
    repo.save_scan(_make_scan("scan-1", suggested_count=1))
    decision_json = '{"sku": "SKU-1", "suggested_qty": 72}'
    supplier_json = '{"recommended": "SUP-B"}'
    items = [
        ReplenishmentScanItem(
            scan_id="scan-1",
            sku="SKU-1",
            as_of=date(2026, 1, 31),
            status=ReplenishmentItemStatus.SUGGESTED,
            explanation="建议补货 72 件",
            decision_json=decision_json,
            supplier_json=supplier_json,
            policy_decision=PolicyDecision.AUTO,
            autonomy_level=None,
            policy_version="v1",
            risk_level=RiskLevel.LOW,
            approval_route=ApprovalRoute.AUTO,
            recommended_supplier="SUP-B",
            suggested_qty=72,
            reference_suggested_qty=Decimal("60.5"),
            reference_daily_sales=Decimal("4.25"),
            urgency="高",
            status_text="待处理",
            suggested_purchase_date=date(2026, 11, 19),
        ),
        ReplenishmentScanItem(
            scan_id="scan-1",
            sku="SKU-2",
            as_of=date(2026, 1, 31),
            status=ReplenishmentItemStatus.STOPPED,
            stop_reason=StopReason.MISSING_SALES,
            explanation="缺少销量数据，无法计算日均销量",
            reference_suggested_qty=Decimal("10"),
            urgency="中",
            status_text="待采购",
        ),
        ReplenishmentScanItem(
            scan_id="scan-1",
            sku="SKU-3",
            as_of=date(2026, 1, 31),
            status=ReplenishmentItemStatus.FAILED,
            error_message="ERP 读取失败",
        ),
    ]
    repo.save_items(items)

    loaded = repo.list_items("scan-1")
    assert [item.sku for item in loaded] == ["SKU-1", "SKU-2", "SKU-3"]
    first = loaded[0]
    assert first.item_id is not None
    assert first.status is ReplenishmentItemStatus.SUGGESTED
    assert first.decision_json == decision_json
    assert first.supplier_json == supplier_json
    assert first.policy_decision is PolicyDecision.AUTO
    assert first.policy_version == "v1"
    assert first.risk_level is RiskLevel.LOW
    assert first.approval_route is ApprovalRoute.AUTO
    assert first.recommended_supplier == "SUP-B"
    assert first.suggested_qty == 72
    assert first.reference_suggested_qty == Decimal("60.5")
    assert first.reference_daily_sales == Decimal("4.25")
    assert first.urgency == "高"
    assert first.status_text == "待处理"
    assert first.suggested_purchase_date == date(2026, 11, 19)
    assert first.explanation == "建议补货 72 件"
    assert first.created_at is not None and first.created_at.tzinfo is not None

    second = loaded[1]
    assert second.status is ReplenishmentItemStatus.STOPPED
    assert second.stop_reason is StopReason.MISSING_SALES
    assert second.suggested_purchase_date is None
    assert loaded[2].error_message == "ERP 读取失败"

    only_suggested = repo.list_items(
        "scan-1", status=ReplenishmentItemStatus.SUGGESTED
    )
    assert [item.sku for item in only_suggested] == ["SKU-1"]
    limited = repo.list_items("scan-1", limit=2)
    assert [item.sku for item in limited] == ["SKU-1", "SKU-2"]
    assert repo.list_items("scan-1", status=ReplenishmentItemStatus.NO_REPLENISHMENT) == []
    assert repo.list_items("missing") == []


def test_duplicate_item_for_same_scan_is_rejected(
    make_session: Callable[[], Session],
) -> None:
    """同一批次同一 SKU 重复写入触发唯一约束并转换为 ValueError。"""
    repo = SqlReplenishmentScanRepository(make_session())
    repo.save_scan(_make_scan("scan-1"))
    item = ReplenishmentScanItem(
        scan_id="scan-1",
        sku="SKU-1",
        as_of=date(2026, 1, 31),
        status=ReplenishmentItemStatus.NO_REPLENISHMENT,
    )
    repo.save_items([item])
    with pytest.raises(ValueError):
        repo.save_items([item])


def test_mark_running_scans_failed(make_session: Callable[[], Session]) -> None:
    """清理遗留运行中批次：标记 failed、记录原因与完成时间，不影响已完成批次。"""
    repo = SqlReplenishmentScanRepository(make_session())
    base = datetime(2026, 12, 26, 8, 0, tzinfo=UTC)
    repo.save_scan(
        _make_scan(
            "scan-done",
            status=ReplenishmentScanStatus.COMPLETED,
            started_at=base,
            finished_at=base + timedelta(minutes=1),
        )
    )
    repo.save_scan(
        _make_scan(
            "scan-stale",
            status=ReplenishmentScanStatus.RUNNING,
            started_at=base + timedelta(minutes=2),
            finished_at=None,
        )
    )

    count = repo.mark_running_scans_failed("服务重启，扫描被中断")

    assert count == 1
    stale = repo.get_scan("scan-stale")
    assert stale is not None
    assert stale.status is ReplenishmentScanStatus.FAILED
    assert stale.error_message == "服务重启，扫描被中断"
    assert stale.finished_at is not None
    done = repo.get_scan("scan-done")
    assert done is not None and done.status is ReplenishmentScanStatus.COMPLETED
    assert repo.get_running_scan() is None
    assert repo.mark_running_scans_failed("再次清理") == 0


def test_list_scans_paginates_newest_first_and_counts(
    make_session: Callable[[], Session],
) -> None:
    """历史列表按开始时间倒序分页，总数统计正确。"""
    repo = SqlReplenishmentScanRepository(make_session())
    base = datetime(2026, 12, 26, 8, 0, tzinfo=UTC)
    for index in range(3):
        repo.save_scan(
            _make_scan(
                f"scan-{index}",
                started_at=base + timedelta(minutes=index),
                finished_at=base + timedelta(minutes=index + 1),
            )
        )

    first_page = repo.list_scans(limit=2, offset=0)
    assert [scan.scan_id for scan in first_page] == ["scan-2", "scan-1"]
    second_page = repo.list_scans(limit=2, offset=2)
    assert [scan.scan_id for scan in second_page] == ["scan-0"]
    assert repo.count_scans() == 3
    assert repo.list_scans(limit=10, offset=10) == []


def test_list_items_supports_offset_and_count_items(
    make_session: Callable[[], Session],
) -> None:
    """明细查询支持 offset 分页，count_items 支持按状态统计。"""
    repo = SqlReplenishmentScanRepository(make_session())
    repo.save_scan(_make_scan("scan-1"))
    repo.save_items(
        [
            ReplenishmentScanItem(
                scan_id="scan-1",
                sku=f"SKU-{index}",
                as_of=date(2026, 1, 31),
                status=status,
            )
            for index, status in enumerate(
                (
                    ReplenishmentItemStatus.SUGGESTED,
                    ReplenishmentItemStatus.STOPPED,
                    ReplenishmentItemStatus.FAILED,
                ),
                start=1,
            )
        ]
    )

    page = repo.list_items("scan-1", offset=1, limit=1)
    assert [item.sku for item in page] == ["SKU-2"]
    assert repo.count_items("scan-1") == 3
    assert repo.count_items("scan-1", status=ReplenishmentItemStatus.FAILED) == 1
    assert repo.count_items("missing") == 0


def test_schedule_repository_reads_seeded_default_and_updates(
    make_session: Callable[[], Session],
) -> None:
    """定时配置仓储：迁移种子默认为暂停/08:00/空观察日，保存后可往返读取。"""
    repo = SqlReplenishmentScanScheduleRepository(make_session())
    seeded = repo.get_schedule()
    assert seeded is not None
    assert seeded.schedule_id == "default"
    assert seeded.enabled is False
    assert seeded.daily_time == "08:00"
    assert seeded.as_of is None
    assert seeded.updated_by == "system"
    assert seeded.updated_at is not None and seeded.updated_at.tzinfo is not None

    updated_at = datetime(2026, 12, 27, 1, 30, tzinfo=UTC)
    saved = repo.save_schedule(
        ReplenishmentScanSchedule(
            enabled=True,
            daily_time="09:30",
            as_of=date(2026, 11, 19),
            updated_by="planner",
            updated_at=updated_at,
        )
    )
    assert saved.schedule_id == "default"
    assert saved.enabled is True
    assert saved.daily_time == "09:30"
    assert saved.as_of == date(2026, 11, 19)
    assert saved.updated_by == "planner"
    assert saved.updated_at == updated_at

    reloaded = repo.get_schedule()
    assert reloaded is not None
    assert reloaded.enabled is True
    assert reloaded.daily_time == "09:30"
    assert reloaded.as_of == date(2026, 11, 19)
    assert reloaded.updated_by == "planner"


def test_delete_scan_cascades_items_and_get_item_and_decision_filter(
    make_session: Callable[[], Session],
) -> None:
    """删除批次级联明细；按 SKU 取明细；按是否有决策结果过滤并正确计数。"""
    repo = SqlReplenishmentScanRepository(make_session())
    repo.save_scan(_make_scan("scan-1", suggested_count=1))
    repo.save_scan(_make_scan("scan-2"))
    repo.save_items(
        [
            ReplenishmentScanItem(
                scan_id="scan-1",
                sku="SKU-1",
                as_of=date(2026, 1, 31),
                status=ReplenishmentItemStatus.SUGGESTED,
                decision_json='{"sku": "SKU-1", "suggested_qty": 72}',
                suggested_qty=72,
            ),
            ReplenishmentScanItem(
                scan_id="scan-1",
                sku="SKU-2",
                as_of=date(2026, 1, 31),
                status=ReplenishmentItemStatus.STOPPED,
                stop_reason=StopReason.MISSING_SALES,
            ),
            ReplenishmentScanItem(
                scan_id="scan-1",
                sku="SKU-3",
                as_of=date(2026, 1, 31),
                status=ReplenishmentItemStatus.STOPPED,
                stop_reason=StopReason.NO_COMPLIANT_SUPPLIER,
                decision_json='{"sku": "SKU-3", "suggested_qty": 24}',
                suggested_qty=24,
            ),
            ReplenishmentScanItem(
                scan_id="scan-1",
                sku="SKU-4",
                as_of=date(2026, 1, 31),
                status=ReplenishmentItemStatus.FAILED,
                error_message="ERP 读取失败",
            ),
            ReplenishmentScanItem(
                scan_id="scan-2",
                sku="SKU-9",
                as_of=date(2026, 1, 31),
                status=ReplenishmentItemStatus.SUGGESTED,
                decision_json='{"sku": "SKU-9", "suggested_qty": 12}',
            ),
        ]
    )

    fetched = repo.get_item("scan-1", "SKU-1")
    assert fetched is not None and fetched.sku == "SKU-1"
    assert repo.get_item("scan-1", "SKU-MISSING") is None
    assert repo.get_item("scan-missing", "SKU-1") is None

    assert [item.sku for item in repo.list_items("scan-1", has_decision=True)] == [
        "SKU-1",
        "SKU-3",
    ]
    assert repo.count_items("scan-1", has_decision=True) == 2
    assert [
        item.sku
        for item in repo.list_items(
            "scan-1",
            status=ReplenishmentItemStatus.STOPPED,
            has_decision=True,
        )
    ] == ["SKU-3"]
    assert repo.count_items(
        "scan-1", status=ReplenishmentItemStatus.STOPPED, has_decision=True
    ) == 1
    assert repo.count_items(
        "scan-1", status=ReplenishmentItemStatus.FAILED, has_decision=True
    ) == 0
    assert [
        item.sku
        for item in repo.list_items("scan-1", has_decision=True, limit=1, offset=1)
    ] == ["SKU-3"]

    assert repo.delete_scan("scan-1") is True
    assert repo.get_scan("scan-1") is None
    assert repo.list_items("scan-1") == []
    assert repo.count_items("scan-1") == 0
    assert repo.count_items("scan-1", has_decision=True) == 0
    assert repo.get_scan("scan-2") is not None
    assert [item.sku for item in repo.list_items("scan-2")] == ["SKU-9"]
    assert repo.delete_scan("scan-1") is False
    assert repo.delete_scan("scan-missing") is False


def test_latest_completed_scan_prefers_main_scan_over_newer_retry(
    make_session: Callable[[], Session],
) -> None:
    """最近成功主扫描不含失败重试补充批次；避免重试批次覆盖页面推荐快照。"""
    repo = SqlReplenishmentScanRepository(make_session())
    base = datetime(2026, 12, 27, 8, 0, tzinfo=UTC)
    repo.save_scan(
        _make_scan(
            "scan-main",
            status=ReplenishmentScanStatus.COMPLETED,
            trigger=ScanTrigger.SCRIPT,
            started_at=base,
            finished_at=base + timedelta(minutes=1),
        )
    )
    repo.save_scan(
        _make_scan(
            "scan-retry",
            status=ReplenishmentScanStatus.COMPLETED,
            trigger=ScanTrigger.RETRY,
            started_at=base + timedelta(minutes=10),
            finished_at=base + timedelta(minutes=11),
        )
    )
    latest = repo.get_latest_completed_scan()
    assert latest is not None and latest.scan_id == "scan-main"
