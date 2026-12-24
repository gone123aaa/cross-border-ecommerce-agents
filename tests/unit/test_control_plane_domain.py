"""控制面领域对象、自治开关与端口协议单元测试（阶段 4.2 第 1 步）。"""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from contexts.supply_chain.domain import ports
from contexts.supply_chain.domain.models import (
    Permission,
    PolicyThresholds,
    PolicyVersion,
    Role,
)
from contexts.supply_chain.domain.rules import PolicyVersionRegistry


def test_policy_version_defaults_to_auto_autonomy() -> None:
    version = PolicyVersion("v2")
    assert version.autonomy_level.value == "auto"


def test_policy_version_rejects_invalid_autonomy() -> None:
    with pytest.raises(ValueError):
        PolicyVersion("v2", autonomy_level="auto")  # type: ignore[arg-type]


def test_registry_set_autonomy_changes_active_version() -> None:
    from contexts.supply_chain.domain.models import AutonomyLevel

    registry = PolicyVersionRegistry()
    registry.register(PolicyVersion("v2", PolicyThresholds()))
    registry.activate("v2")
    updated = registry.set_autonomy(AutonomyLevel.SEMI_AUTO, role=Role.PLANNER)
    assert updated.version == "v2"
    assert updated.autonomy_level is AutonomyLevel.SEMI_AUTO
    assert registry.active.autonomy_level is AutonomyLevel.SEMI_AUTO
    assert registry.get("v2").autonomy_level is AutonomyLevel.SEMI_AUTO
    assert registry.get("v1").autonomy_level is AutonomyLevel.AUTO


def test_registry_set_autonomy_requires_planner_permission() -> None:
    from contexts.supply_chain.domain.models import AutonomyLevel, PermissionDenied

    registry = PolicyVersionRegistry()
    for role in (Role.BUYER, Role.VIEWER):
        with pytest.raises(PermissionDenied):
            registry.set_autonomy(AutonomyLevel.ASSISTED, role=role)
    assert registry.active.autonomy_level is AutonomyLevel.AUTO


def test_planner_has_configure_autonomy_permission() -> None:
    from contexts.supply_chain.domain.rules import has_permission

    assert has_permission(Role.PLANNER, Permission.CONFIGURE_AUTONOMY)
    assert not has_permission(Role.BUYER, Permission.CONFIGURE_AUTONOMY)
    assert not has_permission(Role.VIEWER, Permission.CONFIGURE_AUTONOMY)


def test_user_validation() -> None:
    from contexts.supply_chain.domain.models import User

    user = User(username="planner", password_hash="hash", role=Role.PLANNER)
    assert user.user_id is None
    with pytest.raises(ValueError):
        User(username="  ", password_hash="hash", role=Role.PLANNER)
    with pytest.raises(ValueError):
        User(username="planner", password_hash="", role=Role.PLANNER)
    with pytest.raises(ValueError):
        User(username="planner", password_hash="hash", role="planner")  # type: ignore[arg-type]


def test_draft_validation() -> None:
    from contexts.supply_chain.domain.models import Draft, DraftStatus

    draft = Draft(
        draft_id="d-1",
        sku="TEE-RD-S",
        supplier_id="SUP-B",
        quantity=72,
        unit_cost=Decimal("39"),
        cargo_value=Decimal("2808"),
        currency="CNY",
        status=DraftStatus.DRAFT,
        idempotency_key="k-1",
        created_by="planner",
    )
    assert draft.run_id is None
    assert draft.created_at is None
    with pytest.raises(ValueError):
        Draft(
            draft_id="d-1",
            sku="TEE-RD-S",
            supplier_id="SUP-B",
            quantity=0,
            unit_cost=Decimal("39"),
            cargo_value=Decimal("0"),
            currency="CNY",
            status=DraftStatus.DRAFT,
            idempotency_key="k-1",
            created_by="planner",
        )
    with pytest.raises(ValueError):
        Draft(
            draft_id="d-1",
            sku="TEE-RD-S",
            supplier_id="SUP-B",
            quantity=1,
            unit_cost=Decimal("-1"),
            cargo_value=Decimal("-1"),
            currency="CNY",
            status=DraftStatus.DRAFT,
            idempotency_key="k-1",
            created_by="planner",
        )
    with pytest.raises(ValueError):
        Draft(
            draft_id="d-1",
            sku="TEE-RD-S",
            supplier_id="SUP-B",
            quantity=1,
            unit_cost=Decimal("1"),
            cargo_value=Decimal("1"),
            currency="CNY",
            status=DraftStatus.DRAFT,
            idempotency_key="  ",
            created_by="planner",
        )


def test_run_defaults_and_validation() -> None:
    from contexts.supply_chain.domain.models import Run, RunStatus

    run = Run(
        run_id="r-1",
        sku="TEE-RD-S",
        as_of=date(2026, 3, 31),
        idempotency_key="k-1",
        status=RunStatus.PENDING_APPROVAL,
        created_by="planner",
    )
    assert run.stop_reason is None
    assert run.decision_json is None
    assert run.approval_route is None
    for field_name, value in (
        ("run_id", " "),
        ("sku", ""),
        ("idempotency_key", "  "),
    ):
        kwargs = {
            "run_id": "r-1",
            "sku": "TEE-RD-S",
            "as_of": date(2026, 3, 31),
            "idempotency_key": "k-1",
            "status": RunStatus.RUNNING,
        }
        kwargs[field_name] = value
        with pytest.raises(ValueError):
            Run(**kwargs)  # type: ignore[arg-type]


def test_run_checkpoint_validation() -> None:
    from contexts.supply_chain.domain.models import RunCheckpoint

    checkpoint = RunCheckpoint(run_id="r-1", step="computed", payload_json="{}")
    assert checkpoint.checkpoint_id is None
    with pytest.raises(ValueError):
        RunCheckpoint(run_id=" ", step="computed", payload_json="{}")
    with pytest.raises(ValueError):
        RunCheckpoint(run_id="r-1", step="", payload_json="{}")


def test_action_ledger_entry_validation_and_filter_defaults() -> None:
    from contexts.supply_chain.domain.models import (
        ActionLedgerEntry,
        ActionType,
        LedgerAggregate,
        LedgerFilter,
        RiskLevel,
    )

    entry = ActionLedgerEntry(
        action_type=ActionType.CREATE_PURCHASE_ORDER,
        object_type="purchase_order",
        object_id="po-1",
        result="success",
        risk_level=RiskLevel.LOW,
        policy_version="v1",
    )
    assert entry.record_id is None
    assert entry.created_at is None
    assert LedgerFilter() == LedgerFilter()
    assert LedgerFilter().action_type is None
    assert LedgerFilter().start_date is None
    assert LedgerAggregate(total=0).by_result == {}
    with pytest.raises(ValueError):
        ActionLedgerEntry(
            action_type=ActionType.READ,
            object_type=" ",
            object_id="x",
            result="success",
        )
    with pytest.raises(ValueError):
        ActionLedgerEntry(
            action_type=ActionType.READ,
            object_type="x",
            object_id="x",
            result="",
        )


def test_idempotency_record_validation_and_conflict_error() -> None:
    from contexts.supply_chain.domain.models import IdempotencyConflictError, IdempotencyRecord

    record = IdempotencyRecord(
        key="k-1", payload_hash="abc", ref_type="purchase_order", ref_id="po-1"
    )
    assert record.scope == ""
    assert record.created_at is None
    with pytest.raises(ValueError):
        IdempotencyRecord(key=" ", payload_hash="abc", ref_type="po", ref_id="po-1")
    with pytest.raises(ValueError):
        IdempotencyRecord(key="k", payload_hash="", ref_type="po", ref_id="po-1")
    error = IdempotencyConflictError("k-1")
    assert error.key == "k-1"


def test_purchase_order_and_approval_new_optional_fields_default_none() -> None:
    from contexts.supply_chain.domain.models import Approval, ApprovalRoute
    from contexts.supply_chain.domain.rules import create_purchase_order

    po = create_purchase_order(
        po_id="po-1",
        sku="TEE-RD-S",
        supplier_id="SUP-B",
        quantity=72,
        unit_cost=Decimal("39"),
        approval_route=ApprovalRoute.AUTO,
        policy_version="v1",
        idempotency_key="k-1",
        order_date=date(2026, 3, 31),
    )
    assert po.draft_id is None
    assert po.erp_receipt_json is None
    assert po.eta is None
    assert po.arrival_status is None
    assert po.created_at is None
    assert po.updated_at is None
    approval = Approval(
        approval_id="a-1",
        po_id="po-1",
        route=ApprovalRoute.APPROVAL,
        policy_version="v1",
    )
    assert approval.decided_at is None
    assert isinstance(approval.decided_at, type(None))


def test_control_plane_ports_declare_expected_methods() -> None:
    expected = {
        ports.UserRepository: {"get_by_username", "insert", "list"},
        ports.DraftRepository: {"get", "list", "save", "find_by_idempotency_key"},
        ports.PurchaseOrderRepository: {"get", "list", "save", "find_by_po_no"},
        ports.ApprovalRepository: {"get", "list", "save", "find_by_po"},
        ports.ActionLedgerRepository: {"append", "query", "aggregate"},
        ports.RunRepository: {"get", "list", "save", "save_checkpoint", "get_checkpoint"},
        ports.IdempotencyKeyRepository: {"get", "insert"},
        ports.PolicyVersionRepository: {
            "get_active",
            "list",
            "register",
            "activate",
            "rollback",
            "set_autonomy",
        },
    }
    for protocol, methods in expected.items():
        assert getattr(protocol, "_is_protocol", False)
        for method in methods:
            assert callable(getattr(protocol, method))


def test_control_plane_ports_runtime_checkable_with_fake() -> None:
    fake_user_repo = SimpleNamespace(
        get_by_username=lambda username: None,
        insert=lambda user: user,
        list=lambda: [],
    )
    assert isinstance(fake_user_repo, ports.UserRepository)
    assert not isinstance(SimpleNamespace(list=lambda: []), ports.UserRepository)
