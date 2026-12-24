"""控制面 SQLAlchemy 仓储集成测试：临时 SQLite + Alembic 迁移，不依赖本机 .env。"""

from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from contexts.supply_chain.domain.models import (
    ActionLedgerEntry,
    ActionType,
    Approval,
    ApprovalRoute,
    ApprovalStatus,
    ArrivalStatus,
    AutonomyLevel,
    Draft,
    DraftStatus,
    IdempotencyConflictError,
    IdempotencyRecord,
    LedgerFilter,
    PermissionDenied,
    PolicyThresholds,
    PolicyVersion,
    PurchaseOrder,
    PurchaseOrderStatus,
    RiskLevel,
    Role,
    Run,
    RunCheckpoint,
    RunStatus,
    StopReason,
    User,
)
from contexts.supply_chain.infrastructure.repositories import (
    SqlActionLedgerRepository,
    SqlApprovalRepository,
    SqlDraftRepository,
    SqlIdempotencyKeyRepository,
    SqlPolicyVersionRepository,
    SqlPurchaseOrderRepository,
    SqlRunRepository,
    SqlUserRepository,
)
from shared.infrastructure.db.session import create_db_engine, create_session_factory

REPO_ROOT = Path(__file__).resolve().parents[2]


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture
def session_factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    url = f"sqlite:///{tmp_path / 'repositories.db'}"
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


def _make_draft(draft_id: str = "draft-1", key: str = "idem-draft-1") -> Draft:
    return Draft(
        draft_id=draft_id,
        sku="TEE-RD-S",
        supplier_id="SUP-B",
        quantity=72,
        unit_cost=Decimal("39"),
        cargo_value=Decimal("2808"),
        currency="CNY",
        status=DraftStatus.DRAFT,
        idempotency_key=key,
        created_by="planner",
        run_id="run-1",
    )


def _make_po(
    po_id: str = "po-1",
    *,
    key: str = "idem-po-1",
    status: PurchaseOrderStatus = PurchaseOrderStatus.PENDING_APPROVAL,
    po_no: str | None = None,
) -> PurchaseOrder:
    return PurchaseOrder(
        po_id=po_id,
        sku="TEE-RD-S",
        supplier_id="SUP-B",
        quantity=72,
        unit_cost=Decimal("39"),
        cargo_value=Decimal("2808"),
        currency="CNY",
        approval_route=ApprovalRoute.APPROVAL,
        policy_version="v1",
        idempotency_key=key,
        order_date=date(2026, 3, 20),
        status=status,
        po_no=po_no,
    )


def test_user_repository_insert_get_list_and_duplicate(
    make_session: Callable[[], Session],
) -> None:
    repo = SqlUserRepository(make_session())
    user = User(
        username="planner", password_hash="hash-1", role=Role.PLANNER, display_name="计划员"
    )

    created = repo.insert(user)

    assert created.user_id is not None
    assert created.created_at is not None
    assert created.created_at.tzinfo is not None

    reader = SqlUserRepository(make_session())
    loaded = reader.get_by_username("planner")
    assert loaded is not None
    assert loaded.username == "planner"
    assert loaded.role is Role.PLANNER
    assert loaded.password_hash == "hash-1"
    assert loaded.display_name == "计划员"
    assert [u.username for u in reader.list()] == ["planner"]
    assert reader.get_by_username("missing") is None

    with pytest.raises(ValueError):
        reader.insert(User(username="planner", password_hash="hash-2", role=Role.BUYER))


def test_draft_repository_save_update_and_idempotency_lookup(
    make_session: Callable[[], Session],
) -> None:
    repo = SqlDraftRepository(make_session())
    draft = _make_draft()

    saved = repo.save(draft)
    assert saved.draft_id == "draft-1"
    assert saved.unit_cost == Decimal("39")
    assert saved.created_at is not None

    reader = SqlDraftRepository(make_session())
    assert reader.get("draft-1") == saved
    assert reader.find_by_idempotency_key("idem-draft-1") == saved
    assert reader.find_by_idempotency_key("missing") is None

    updated = reader.save(
        Draft(
            **{**draft.__dict__, "status": DraftStatus.PO_CREATED},
        )
    )
    assert updated.status is DraftStatus.PO_CREATED
    assert updated.created_at == saved.created_at
    assert [d.draft_id for d in reader.list()] == ["draft-1"]

    with pytest.raises(ValueError):
        reader.save(_make_draft("draft-2", "idem-draft-1"))


def test_purchase_order_repository_round_trip_and_po_no_update(
    make_session: Callable[[], Session],
) -> None:
    repo = SqlPurchaseOrderRepository(make_session())
    order = _make_po()
    saved = repo.save(order)
    assert saved.po_no is None
    assert saved.status is PurchaseOrderStatus.PENDING_APPROVAL
    assert saved.arrival_status is None
    assert saved.created_at is not None
    assert saved.updated_at is not None

    reader = SqlPurchaseOrderRepository(make_session())
    assert reader.get("po-1") == saved
    assert reader.find_by_po_no("PO-2026-0001") is None

    confirmed = reader.save(
        PurchaseOrder(
            **{
                **order.__dict__,
                "status": PurchaseOrderStatus.CONFIRMED,
                "po_no": "PO-2026-0001",
                "draft_id": "draft-1",
                "erp_receipt_json": '{"poNo": "PO-2026-0001", "status": "confirmed"}',
                "eta": date(2026, 4, 30),
                "arrival_status": ArrivalStatus.SCHEDULED,
            }
        )
    )
    assert confirmed.po_no == "PO-2026-0001"
    assert confirmed.status is PurchaseOrderStatus.CONFIRMED
    assert confirmed.arrival_status is ArrivalStatus.SCHEDULED
    assert confirmed.eta == date(2026, 4, 30)
    assert confirmed.created_at == saved.created_at

    reader2 = SqlPurchaseOrderRepository(make_session())
    assert reader2.find_by_po_no("PO-2026-0001") == confirmed
    assert reader2.get("po-1") == confirmed
    assert [o.po_id for o in reader2.list()] == ["po-1"]
    assert reader2.list(sku="OTHER") == []


def test_approval_repository_persists_status_and_finds_by_po(
    make_session: Callable[[], Session],
) -> None:
    repo = SqlApprovalRepository(make_session())
    approval = Approval(
        approval_id="apr-1",
        po_id="po-1",
        route=ApprovalRoute.APPROVAL,
        policy_version="v1",
        status=ApprovalStatus.PENDING,
        required_approvers=("planner",),
    )
    repo.save(approval)
    decided_at = datetime(2026, 3, 21, 8, 30, tzinfo=UTC)
    updated = repo.save(
        Approval(
            **{
                **approval.__dict__,
                "status": ApprovalStatus.APPROVED,
                "decided_by": "planner",
                "decided_at": decided_at,
            }
        )
    )

    reader = SqlApprovalRepository(make_session())
    loaded = reader.get("apr-1")
    assert loaded == updated
    assert loaded is not None
    assert loaded.status is ApprovalStatus.APPROVED
    assert loaded.decided_by == "planner"
    assert loaded.decided_at == decided_at
    assert loaded.required_approvers == ("planner",)
    assert loaded.created_at is not None
    assert reader.find_by_po("po-1") == [loaded]
    assert reader.find_by_po("po-missing") == []
    assert [a.approval_id for a in reader.list()] == ["apr-1"]


def test_action_ledger_append_query_filters_and_aggregate(
    make_session: Callable[[], Session],
) -> None:
    repo = SqlActionLedgerRepository(make_session())
    day1 = datetime(2026, 3, 1, 10, 0, tzinfo=UTC)
    day5 = datetime(2026, 3, 5, 23, 59, tzinfo=UTC)
    day10 = datetime(2026, 3, 10, 0, 0, tzinfo=UTC)
    entries = [
        ActionLedgerEntry(
            action_type=ActionType.READ,
            object_type="inventory",
            object_id="TEE-RD-S",
            result="success",
            created_at=day1,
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
            detail_json='{"qty": 72}',
            created_at=day5,
        ),
        ActionLedgerEntry(
            action_type=ActionType.SUBMIT_PURCHASE_ORDER,
            object_type="purchase_order",
            object_id="po-1",
            result="rejected",
            risk_level=RiskLevel.HIGH,
            approval_id="apr-2",
            policy_version="v2",
            created_at=day10,
        ),
    ]
    appended = [repo.append(e) for e in entries]
    assert [item.record_id for item in appended] == [1, 2, 3]
    assert appended[0].risk_level is None
    assert appended[1].created_at == day5

    reader = SqlActionLedgerRepository(make_session())
    all_items = reader.query(LedgerFilter())
    assert [item.record_id for item in all_items] == [1, 2, 3]
    assert all_items[1].action_type is ActionType.CREATE_PURCHASE_ORDER
    assert all_items[1].risk_level is RiskLevel.MEDIUM
    assert all_items[1].policy_version == "v1"
    assert all_items[1].detail_json == '{"qty": 72}'

    # 时间过滤按 created_at 日期闭区间：仅含 3/5 的记录。
    ranged = reader.query(
        LedgerFilter(start_date=date(2026, 3, 2), end_date=date(2026, 3, 5))
    )
    assert [item.record_id for item in ranged] == [2]
    # 单日边界包含当天 23:59。
    same_day = LedgerFilter(start_date=date(2026, 3, 5), end_date=date(2026, 3, 5))
    assert [item.record_id for item in reader.query(same_day)] == [2]
    assert [
        item.record_id for item in reader.query(LedgerFilter(start_date=date(2026, 3, 10)))
    ] == [3]
    assert [
        item.record_id
        for item in reader.query(LedgerFilter(action_type=ActionType.READ))
    ] == [1]
    assert [
        item.record_id for item in reader.query(LedgerFilter(risk_level=RiskLevel.HIGH))
    ] == [3]
    assert [
        item.record_id for item in reader.query(LedgerFilter(result="success"))
    ] == [1, 2]
    assert [
        item.record_id
        for item in reader.query(LedgerFilter(object_type="purchase_order", object_id="po-1"))
    ] == [2, 3]

    full = reader.aggregate(LedgerFilter())
    assert full.total == 3
    assert full.by_result == {"success": 2, "rejected": 1}
    assert full.by_risk == {"unknown": 1, "medium": 1, "high": 1}

    filtered = reader.aggregate(LedgerFilter(object_type="purchase_order"))
    assert filtered.total == 2
    assert filtered.by_result == {"success": 1, "rejected": 1}
    assert filtered.by_risk == {"medium": 1, "high": 1}


def test_run_repository_saves_run_and_checkpoints(
    make_session: Callable[[], Session],
) -> None:
    repo = SqlRunRepository(make_session())
    run = Run(
        run_id="run-1",
        sku="TEE-RD-S",
        as_of=date(2026, 3, 20),
        idempotency_key="idem-run-1",
        status=RunStatus.RUNNING,
        created_by="planner",
    )
    saved = repo.save(run)
    assert saved.created_at is not None
    assert saved.updated_at is not None

    stopped = repo.save(
        Run(
            **{
                **run.__dict__,
                "status": RunStatus.STOPPED,
                "stop_reason": StopReason.BUDGET_CONFLICT,
            }
        )
    )
    assert stopped.stop_reason is StopReason.BUDGET_CONFLICT

    awaiting = repo.save(
        Run(
            **{
                **run.__dict__,
                "status": RunStatus.PENDING_APPROVAL,
                "stop_reason": None,
                "decision_json": '{"suggestedQty": 72}',
                "supplier_json": '{"recommended": "SUP-B"}',
                "approval_route": ApprovalRoute.APPROVAL,
                "explanation": "中等风险，需要审批",
            }
        )
    )
    reader = SqlRunRepository(make_session())
    loaded = reader.get("run-1")
    assert loaded == awaiting
    assert loaded is not None
    assert loaded.status is RunStatus.PENDING_APPROVAL
    assert loaded.stop_reason is None
    assert loaded.approval_route is ApprovalRoute.APPROVAL
    assert loaded.decision_json == '{"suggestedQty": 72}'
    assert loaded.created_at == saved.created_at
    assert reader.get("missing") is None
    assert [r.run_id for r in reader.list()] == ["run-1"]

    assert reader.get_checkpoint("run-1") is None
    first = reader.save_checkpoint(
        RunCheckpoint(run_id="run-1", step="decision", payload_json='{"step": 1}')
    )
    repo2 = SqlRunRepository(make_session())
    second = repo2.save_checkpoint(
        RunCheckpoint(run_id="run-1", step="approval_wait", payload_json='{"step": 2}')
    )
    assert first.checkpoint_id is not None
    assert second.checkpoint_id > first.checkpoint_id

    latest = SqlRunRepository(make_session()).get_checkpoint("run-1")
    assert latest == second
    assert latest is not None
    assert latest.step == "approval_wait"
    assert latest.created_at is not None


def test_idempotency_key_repository_reenforces_hash_match(
    make_session: Callable[[], Session],
) -> None:
    repo = SqlIdempotencyKeyRepository(make_session())
    record = IdempotencyRecord(
        key="idem-1", payload_hash="hash-a", ref_type="purchase_order", ref_id="po-1"
    )

    assert repo.get("idem-1") is None
    created = repo.insert(record)
    assert created.key == "idem-1"
    assert created.created_at is not None

    reader = SqlIdempotencyKeyRepository(make_session())
    assert reader.get("idem-1") == created
    # 同键同载荷幂等：返回已有记录，不覆盖引用对象。
    repeated = reader.insert(
        IdempotencyRecord(
            key="idem-1", payload_hash="hash-a", ref_type="purchase_order", ref_id="po-OTHER"
        )
    )
    assert repeated == created
    assert repeated.ref_id == "po-1"

    with pytest.raises(IdempotencyConflictError) as exc_info:
        reader.insert(
            IdempotencyRecord(
                key="idem-1", payload_hash="hash-b", ref_type="purchase_order", ref_id="po-2"
            )
        )
    assert exc_info.value.key == "idem-1"
    assert SqlIdempotencyKeyRepository(make_session()).get("idem-1") == created


def test_policy_version_repository_activation_rollback_and_autonomy_switch(
    make_session: Callable[[], Session],
) -> None:
    repo = SqlPolicyVersionRepository(make_session())
    active = repo.get_active()
    assert active == PolicyVersion(
        "v1", PolicyThresholds(Decimal("10000"), Decimal("500000")), AutonomyLevel.AUTO
    )

    v2 = PolicyVersion(
        "v2", PolicyThresholds(Decimal("20000"), Decimal("300000")), AutonomyLevel.ASSISTED
    )
    repo.register(v2)
    with pytest.raises(ValueError):
        repo.register(v2)

    reader = SqlPolicyVersionRepository(make_session())
    assert [p.version for p in reader.list()] == ["v1", "v2"]
    assert reader.get_active().version == "v1"

    with pytest.raises(PermissionDenied):
        reader.activate("v2", role=Role.BUYER)
    activated = reader.activate("v2", role=Role.PLANNER)
    assert activated.version == "v2"
    assert activated.autonomy_level is AutonomyLevel.ASSISTED
    assert SqlPolicyVersionRepository(make_session()).get_active() == v2

    with pytest.raises(ValueError):
        reader.activate("v9", role=Role.PLANNER)

    with pytest.raises(PermissionDenied):
        reader.rollback("v1", role=Role.VIEWER)
    rolled = reader.rollback("v1", role=Role.PLANNER)
    assert rolled.version == "v1"
    assert SqlPolicyVersionRepository(make_session()).get_active().version == "v1"

    # 实时切换自治档：仅改当前生效版本，持久化后新会话可见。
    for role in (Role.BUYER, Role.VIEWER):
        with pytest.raises(PermissionDenied):
            reader.set_autonomy(AutonomyLevel.SEMI_AUTO, role=role)
    with pytest.raises(ValueError):
        reader.set_autonomy("semi_auto", role=Role.PLANNER)  # type: ignore[arg-type]

    switched = reader.set_autonomy(AutonomyLevel.SEMI_AUTO, role=Role.PLANNER)
    assert switched.version == "v1"
    assert switched.autonomy_level is AutonomyLevel.SEMI_AUTO
    assert switched.thresholds == PolicyThresholds(Decimal("10000"), Decimal("500000"))

    fresh = SqlPolicyVersionRepository(make_session())
    assert fresh.get_active() == switched
    by_version = {p.version: p for p in fresh.list()}
    assert by_version["v1"].autonomy_level is AutonomyLevel.SEMI_AUTO
    assert by_version["v2"].autonomy_level is AutonomyLevel.ASSISTED

    # 回滚到 v2 时恢复 v2 自己的阈值与自治档。
    reverted = fresh.rollback("v2", role=Role.PLANNER)
    assert reverted == v2


def test_ledger_aggregate_respects_created_at_date_boundaries(
    make_session: Callable[[], Session],
) -> None:
    repo = SqlActionLedgerRepository(make_session())
    base = datetime(2026, 3, 1, 0, 0, tzinfo=UTC)
    for offset_days in (0, 1, 2):
        repo.append(
            ActionLedgerEntry(
                action_type=ActionType.READ,
                object_type="inventory",
                object_id="TEE-RD-S",
                result="success",
                created_at=base + timedelta(days=offset_days),
            )
        )
    reader = SqlActionLedgerRepository(make_session())
    agg = reader.aggregate(
        LedgerFilter(start_date=date(2026, 3, 2), end_date=date(2026, 3, 2))
    )
    assert agg.total == 1
    assert agg.by_result == {"success": 1}
    assert agg.by_risk == {"unknown": 1}
