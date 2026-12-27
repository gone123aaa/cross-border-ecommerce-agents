"""平台控制面基础设施测试：迁移种子、策略读取与更新、平台账本与历史账本合并。"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from contexts.platform_control.domain.errors import (
    PolicyUnavailableError,
    PolicyVersionInUseError,
    PolicyVersionNotFoundError,
)
from contexts.platform_control.domain.models import (
    AutonomyLevel,
    LedgerEntry,
    PolicyDecision,
    PolicyThresholds,
    RiskLevel,
)
from contexts.platform_control.infrastructure.repositories import SqlPlatformControlRepository
from shared.infrastructure.db.models.platform_control import (
    PlatformModuleModel,
    PlatformPolicyModel,
)
from shared.infrastructure.db.models.supply_chain import ActionLedgerModel
from tests.api.api_support import prepare_session_factory


@pytest.fixture
def session_factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine, factory = prepare_session_factory(f"sqlite:///{tmp_path / 'platform.db'}")
    try:
        yield factory
    finally:
        engine.dispose()


def _entry(
    *,
    module_key: str = "supply_chain",
    action_key: str = "create_purchase_order",
    amount: Decimal = Decimal("4800"),
    created_at: datetime | None = None,
) -> LedgerEntry:
    return LedgerEntry(
        module_key=module_key,
        action_key=action_key,
        amount=amount,
        agent="platform_agent",
        target="白T恤",
        risk_level=RiskLevel.LOW,
        decision=PolicyDecision.AUTO,
        approval_required=False,
        required_approvers=(),
        autonomy_level=AutonomyLevel.AUTO,
        policy_autonomy_level=AutonomyLevel.AUTO,
        autonomy_overridden=False,
        policy_version="v1",
        explanation="写操作在 auto 自治档与 low 风险下判定为 auto",
        created_at=created_at,
    )


def test_migration_seeds_only_supply_chain_module_and_policy(session_factory):
    with session_factory() as session:
        modules = session.execute(
            select(PlatformModuleModel).order_by(PlatformModuleModel.sort_order)
        ).scalars().all()
        policies = session.execute(
            select(PlatformPolicyModel).order_by(PlatformPolicyModel.module_key)
        ).scalars().all()

    assert [m.module_key for m in modules] == ["supply_chain"]
    assert [m.status for m in modules] == ["online"]
    supply_actions = json.loads(modules[0].action_catalog_json)
    assert [a["key"] for a in supply_actions] == [
        "read",
        "create_purchase_order",
        "submit_purchase_order",
        "place_purchase_order",
        "payment",
    ]
    assert [(p.module_key, p.version, p.autonomy_level, bool(p.is_active)) for p in policies] == [
        ("supply_chain", "v1", "auto", True),
    ]
    thresholds = json.loads(policies[0].thresholds_json)
    assert thresholds == {"auto_limit": "10000", "approval_limit": "500000"}


def test_repository_reads_policies_and_registry_is_consistent(session_factory):
    with session_factory() as session:
        repo = SqlPlatformControlRepository(session)
        policy = repo.get_active_policy("supply_chain")
        assert policy is not None
        assert policy.module_key == "supply_chain"
        assert policy.version == "v1"
        assert policy.thresholds == PolicyThresholds(Decimal("10000"), Decimal("500000"))
        assert policy.autonomy_level is AutonomyLevel.AUTO
        assert policy.is_active is True
        for module_key in ("product_research", "profit_recon", "advertising"):
            assert repo.get_active_policy(module_key) is None
        assert [p.module_key for p in repo.list_policies()] == ["supply_chain"]


def test_repository_create_policy_version_increments_and_syncs_both_tables(session_factory):
    from shared.infrastructure.db.models.supply_chain import PolicyVersionModel

    with session_factory() as session:
        repo = SqlPlatformControlRepository(session)
        created = repo.create_policy_version(
            module_key="supply_chain",
            thresholds=PolicyThresholds(Decimal("20000"), Decimal("800000")),
            autonomy_level=AutonomyLevel.SEMI_AUTO,
            created_by="planner",
        )
        assert created.version == "v2"
        assert created.created_by == "planner"
        assert created.created_at is not None
        assert created.is_active is True
        assert created.thresholds == PolicyThresholds(Decimal("20000"), Decimal("800000"))
        assert created.autonomy_level is AutonomyLevel.SEMI_AUTO

        platform_rows = session.execute(
            select(PlatformPolicyModel).order_by(PlatformPolicyModel.id)
        ).scalars().all()
        assert [(row.version, bool(row.is_active), row.created_by) for row in platform_rows] == [
            ("v1", False, "system"),
            ("v2", True, "planner"),
        ]
        supply_rows = session.execute(
            select(PolicyVersionModel).order_by(PolicyVersionModel.id)
        ).scalars().all()
        assert [(row.version, bool(row.is_active), row.created_by) for row in supply_rows] == [
            ("v1", False, "system"),
            ("v2", True, "planner"),
        ]
        assert json.loads(supply_rows[1].thresholds_json) == {
            "auto_limit": "20000",
            "approval_limit": "800000",
            "autonomy_level": "semi_auto",
        }

        # 参数与当前生效版本一致：不新建版本，直接返回当前生效版本。
        same = repo.create_policy_version(
            module_key="supply_chain",
            thresholds=PolicyThresholds(Decimal("20000"), Decimal("800000")),
            autonomy_level=AutonomyLevel.SEMI_AUTO,
            created_by="planner",
        )
        assert same.version == "v2"
        assert len(session.execute(select(PlatformPolicyModel)).scalars().all()) == 2
        assert len(session.execute(select(PolicyVersionModel)).scalars().all()) == 2

        # 再次修改生成 v3，旧版本保持非生效。
        third = repo.create_policy_version(
            module_key="supply_chain",
            thresholds=PolicyThresholds(Decimal("30000"), Decimal("900000")),
            autonomy_level=AutonomyLevel.AUTO,
            created_by="planner",
        )
        assert third.version == "v3"
        listed = repo.list_policy_versions("supply_chain")
        assert [item.version for item in listed] == ["v3", "v2", "v1"]
        assert [item.is_active for item in listed] == [True, False, False]
        assert [item.created_by for item in listed] == ["planner", "planner", "system"]
        assert repo.get_active_policy("supply_chain").version == "v3"
        assert repo.get_active_policy("supply_chain").thresholds == PolicyThresholds(
            Decimal("30000"), Decimal("900000")
        )
        with pytest.raises(PolicyUnavailableError):
            repo.create_policy_version(
                module_key="unknown",
                thresholds=PolicyThresholds(),
                autonomy_level=AutonomyLevel.AUTO,
                created_by="planner",
            )


def test_repository_delete_policy_version_guards_active_and_references(session_factory):
    from shared.infrastructure.db.models.supply_chain import ApprovalModel, PolicyVersionModel

    with session_factory() as session:
        repo = SqlPlatformControlRepository(session)
        repo.create_policy_version(
            module_key="supply_chain",
            thresholds=PolicyThresholds(Decimal("20000"), Decimal("800000")),
            autonomy_level=AutonomyLevel.SEMI_AUTO,
            created_by="planner",
        )
        repo.create_policy_version(
            module_key="supply_chain",
            thresholds=PolicyThresholds(Decimal("30000"), Decimal("900000")),
            autonomy_level=AutonomyLevel.AUTO,
            created_by="planner",
        )
        assert [item.version for item in repo.list_policy_versions("supply_chain")] == [
            "v3",
            "v2",
            "v1",
        ]

        with pytest.raises(PolicyVersionInUseError, match="生效"):
            repo.delete_policy_version(module_key="supply_chain", version="v3")
        with pytest.raises(PolicyVersionNotFoundError):
            repo.delete_policy_version(module_key="supply_chain", version="v9")

        # 被审批单引用时禁止删除。
        session.add(
            ApprovalModel(
                id="apr-ref",
                po_id=None,
                route="approval",
                policy_version="v2",
                status="pending",
            )
        )
        session.commit()
        with pytest.raises(PolicyVersionInUseError, match="引用"):
            repo.delete_policy_version(module_key="supply_chain", version="v2")
        session.query(ApprovalModel).filter_by(id="apr-ref").delete()
        session.commit()

        repo.delete_policy_version(module_key="supply_chain", version="v2")
        assert [item.version for item in repo.list_policy_versions("supply_chain")] == [
            "v3",
            "v1",
        ]
        supply_versions = [
            row.version for row in session.execute(select(PolicyVersionModel)).scalars().all()
        ]
        assert supply_versions == ["v1", "v3"]
        with pytest.raises(PolicyVersionNotFoundError):
            repo.delete_policy_version(module_key="supply_chain", version="v2")


@pytest.mark.parametrize(
    "reference_kind",
    ["purchase_order", "action_ledger", "platform_ledger", "scan_item", "run"],
)
def test_repository_delete_policy_version_blocks_all_reference_sources(
    session_factory, reference_kind: str
) -> None:
    from shared.infrastructure.db.models.platform_control import PlatformLedgerModel
    from shared.infrastructure.db.models.supply_chain import (
        ActionLedgerModel,
        PurchaseOrderModel,
        ReplenishmentScanItemModel,
        ReplenishmentScanModel,
        RunModel,
    )

    with session_factory() as session:
        repo = SqlPlatformControlRepository(session)
        repo.create_policy_version(
            module_key="supply_chain",
            thresholds=PolicyThresholds(Decimal("20000"), Decimal("800000")),
            autonomy_level=AutonomyLevel.SEMI_AUTO,
            created_by="planner",
        )
        repo.create_policy_version(
            module_key="supply_chain",
            thresholds=PolicyThresholds(Decimal("30000"), Decimal("900000")),
            autonomy_level=AutonomyLevel.AUTO,
            created_by="planner",
        )
        if reference_kind == "purchase_order":
            session.add(
                PurchaseOrderModel(
                    id="po-ref",
                    sku="SKU-1",
                    supplier_id="SUP-B",
                    quantity=1,
                    unit_cost=Decimal("10"),
                    cargo_value=Decimal("10"),
                    approval_route="auto",
                    status="confirmed",
                    idempotency_key="k-po-ref",
                    policy_version="v2",
                    order_date=date(2026, 1, 1),
                )
            )
        elif reference_kind == "action_ledger":
            session.add(
                ActionLedgerModel(
                    action_type="read",
                    object_type="run",
                    object_id="run-ref",
                    result="success",
                    policy_version="v2",
                )
            )
        elif reference_kind == "platform_ledger":
            session.add(
                PlatformLedgerModel(
                    module_key="supply_chain",
                    action_key="read",
                    amount="0",
                    agent="agent",
                    risk_level="low",
                    decision="auto",
                    autonomy_level="auto",
                    policy_autonomy_level="auto",
                    policy_version="v2",
                )
            )
        elif reference_kind == "scan_item":
            session.add(
                ReplenishmentScanModel(
                    id="scan-ref",
                    as_of=date(2026, 1, 1),
                    status="completed",
                    trigger="script",
                    triggered_by="script",
                )
            )
            session.flush()
            session.add(
                ReplenishmentScanItemModel(
                    scan_id="scan-ref",
                    sku="SKU-1",
                    as_of=date(2026, 1, 1),
                    status="no_replenishment",
                    policy_version="v2",
                )
            )
        else:
            session.add(
                RunModel(
                    id="run-ref",
                    sku="SKU-1",
                    as_of=date(2026, 1, 1),
                    idempotency_key="k-run-ref",
                    status="completed",
                    decision_json=json.dumps({"policy_version": "v2"}),
                )
            )
        session.commit()
        with pytest.raises(PolicyVersionInUseError, match="引用"):
            repo.delete_policy_version(module_key="supply_chain", version="v2")


def test_repository_appends_and_filters_platform_ledger(session_factory):
    created = datetime(2026, 12, 26, 8, 0, tzinfo=UTC)
    with session_factory() as session:
        repo = SqlPlatformControlRepository(session)
        saved = repo.append_ledger(_entry(created_at=created))
        repo.append_ledger(
            _entry(
                module_key="supply_chain",
                action_key="read",
                amount=Decimal("0"),
                created_at=datetime(2026, 12, 27, 8, 0, tzinfo=UTC),
            )
        )
        assert saved.record_id is not None and saved.record_id > 0
        assert saved.source == "platform"
        all_items = repo.list_platform_ledger()
        assert len(all_items) == 2
        by_module = repo.list_platform_ledger(module_key="supply_chain")
        assert len(by_module) == 2
        by_action = repo.list_platform_ledger(action_key="create_purchase_order")
        assert [item.amount for item in by_action] == [Decimal("4800")]
        assert by_module[0].required_approvers == ()
        assert by_module[0].autonomy_level is AutonomyLevel.AUTO
        by_date = repo.list_platform_ledger(
            start_date=date(2026, 12, 27), end_date=date(2026, 12, 27)
        )
        assert [item.action_key for item in by_date] == ["read"]
        assert repo.list_platform_ledger(module_key="advertising") == []


def test_repository_reads_legacy_supply_chain_control_plane_ledger(session_factory):
    detail = {
        "module": "supply_chain",
        "action": "submit_purchase_order",
        "amount": "4800",
        "agent": "procurement_agent",
        "target": "白T恤",
        "riskLevel": "low",
        "decision": "approval",
        "approvalRequired": True,
        "requiredApprovers": ["采购经理"],
        "autonomyLevel": "semi_auto",
        "policyAutonomyLevel": "auto",
        "autonomyOverridden": True,
    }
    with session_factory() as session:
        session.add_all(
            [
                ActionLedgerModel(
                    action_type="submit_purchase_order",
                    object_type="control_plane",
                    object_id="route-1",
                    risk_level="low",
                    result="approval",
                    policy_version="v1",
                    detail_json=json.dumps(detail, ensure_ascii=False),
                    created_at=datetime(2026, 12, 25, 10, 0, tzinfo=UTC),
                ),
                ActionLedgerModel(
                    action_type="create_purchase_order",
                    object_type="purchase_order",
                    object_id="PO-1",
                    result="created",
                    created_at=datetime(2026, 12, 25, 11, 0, tzinfo=UTC),
                ),
            ]
        )
        session.commit()
        repo = SqlPlatformControlRepository(session)
        legacy = repo.list_legacy_ledger()
        assert len(legacy) == 1
        item = legacy[0]
        assert item.source == "legacy"
        assert item.module_key == "supply_chain"
        assert item.action_key == "submit_purchase_order"
        assert item.amount == Decimal("4800")
        assert item.risk_level is RiskLevel.LOW
        assert item.decision is PolicyDecision.APPROVAL
        assert item.approval_required is True
        assert item.required_approvers == ("采购经理",)
        assert item.autonomy_level is AutonomyLevel.SEMI_AUTO
        assert item.policy_autonomy_level is AutonomyLevel.AUTO
        assert item.autonomy_overridden is True
        assert item.record_id is not None
        assert repo.list_legacy_ledger(module_key="profit_recon") == []
        assert len(repo.list_legacy_ledger(action_key="submit_purchase_order")) == 1
        assert repo.list_legacy_ledger(start_date=date(2026, 12, 26)) == []
        assert len(repo.list_legacy_ledger(start_date=date(2026, 12, 25))) == 1

