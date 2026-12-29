"""平台控制面应用服务测试：路由判定、策略修改、全局账本合并分页与总览。"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from contexts.platform_control.application.service import PlatformConsoleService
from contexts.platform_control.domain.errors import (
    PolicyUnavailableError,
    PolicyVersionInUseError,
    PolicyVersionNotFoundError,
    UnknownActionError,
    UnknownModuleError,
)
from contexts.platform_control.domain.models import (
    AutonomyLevel,
    PolicyDecision,
    RiskLevel,
)
from contexts.platform_control.infrastructure.repositories import SqlPlatformControlRepository
from shared.infrastructure.db.models.supply_chain import ActionLedgerModel
from tests.api.api_support import prepare_session_factory


@pytest.fixture
def session_factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine, factory = prepare_session_factory(f"sqlite:///{tmp_path / 'service.db'}")
    try:
        yield factory
    finally:
        engine.dispose()


def _service(session: Session, **flags: object) -> PlatformConsoleService:
    params: dict[str, object] = {
        "erp_write_enabled": False,
        "llm_configured": True,
    }
    params.update(flags)
    return PlatformConsoleService(
        repository=SqlPlatformControlRepository(session),
        **params,  # type: ignore[arg-type]
    )


def test_route_action_writes_platform_ledger_and_uses_active_policy(session_factory):
    with session_factory() as session:
        service = _service(session)
        result = service.route_action(
            module="supply_chain",
            action="create_purchase_order",
            amount=Decimal("4800"),
            agent="procurement_agent",
            target="白T恤",
        )
        assert result.decision is PolicyDecision.AUTO
        assert result.risk_level is RiskLevel.LOW
        assert result.approval_required is False
        assert result.required_approvers == ()
        assert result.autonomy_level is AutonomyLevel.AUTO
        assert result.policy_autonomy_level is AutonomyLevel.AUTO
        assert result.autonomy_overridden is False
        assert result.policy_version == "v1"
        assert result.action_label == "创建采购单"
        assert result.ledger_record_id > 0
        assert result.ledger_object_id == f"platform-{result.ledger_record_id}"
        assert "4800" in result.explanation and "v1" in result.explanation
        entries = service.list_ledger()["items"]
        assert len(entries) == 1
        entry = entries[0]
        assert entry.source == "platform"
        assert entry.module_key == "supply_chain"
        assert entry.action_key == "create_purchase_order"
        assert entry.amount == Decimal("4800")
        assert entry.explanation == result.explanation


def test_route_action_simulated_autonomy_does_not_change_policy(session_factory):
    with session_factory() as session:
        service = _service(session)
        high = service.route_action(
            module="supply_chain",
            action="create_purchase_order",
            amount=Decimal("800000"),
            autonomy_level=AutonomyLevel.SEMI_AUTO,
        )
        assert high.decision is PolicyDecision.MULTI_APPROVAL
        assert high.autonomy_level is AutonomyLevel.SEMI_AUTO
        assert high.policy_autonomy_level is AutonomyLevel.AUTO
        assert high.autonomy_overridden is True
        assert high.required_approvers == ("采购经理", "财务", "负责人")
        again = service.route_action(
            module="supply_chain", action="create_purchase_order", amount=Decimal("100")
        )
        assert again.autonomy_level is AutonomyLevel.AUTO
        assert again.autonomy_overridden is False
        assert again.decision is PolicyDecision.AUTO


def test_route_action_payment_deny_and_validation_errors(session_factory):
    with session_factory() as session:
        service = _service(session)
        payment = service.route_action(
            module="supply_chain", action="payment", amount=Decimal("1")
        )
        assert payment.decision is PolicyDecision.DENY
        assert payment.approval_required is False
        with pytest.raises(UnknownActionError):
            service.route_action(
                module="supply_chain", action="read", amount=Decimal("0")
            )
        with pytest.raises(UnknownModuleError):
            service.route_action(
                module="unknown", action="create_purchase_order", amount=Decimal("0")
            )
        with pytest.raises(UnknownActionError):
            service.route_action(
                module="supply_chain", action="no_such_action", amount=Decimal("0")
            )
        for module_key in ("advertising", "product_research", "profit_recon"):
            with pytest.raises(UnknownModuleError):
                service.route_action(
                    module=module_key, action="create_purchase_order", amount=Decimal("0")
                )
        with pytest.raises(UnknownActionError):
            service.route_action(module="supply_chain", action="run_research", amount=Decimal("0"))
        with pytest.raises(ValueError):
            service.route_action(
                module="supply_chain", action="create_purchase_order", amount=Decimal("-1")
            )
        with pytest.raises(ValueError):
            service.route_action(
                module="supply_chain",
                action="create_purchase_order",
                amount=Decimal("1"),
                agent="x" * 65,
            )
        with pytest.raises(ValueError):
            service.route_action(
                module="supply_chain",
                action="create_purchase_order",
                amount=Decimal("1"),
                target="x" * 129,
            )


def test_route_action_requires_active_policy(session_factory):
    with session_factory() as session:
        from shared.infrastructure.db.models.platform_control import PlatformPolicyModel

        for row in session.query(PlatformPolicyModel).filter_by(module_key="supply_chain"):
            row.is_active = False
        session.commit()
        with pytest.raises(PolicyUnavailableError):
            _service(session).route_action(
                module="supply_chain", action="create_purchase_order", amount=Decimal("0")
            )


def test_route_action_blank_agent_defaults_to_platform_console(session_factory):
    with session_factory() as session:
        result = _service(session).route_action(
            module="supply_chain", action="create_purchase_order", amount=Decimal("0"), agent="  "
        )
        assert result.agent == "platform_console"
        assert result.target == ""


def test_ledger_merges_platform_and_legacy_records_sorted_and_paginated(session_factory):
    with session_factory() as session:
        session.add(
            ActionLedgerModel(
                action_type="submit_purchase_order",
                object_type="control_plane",
                object_id="route-legacy",
                risk_level="low",
                result="approval",
                policy_version="v1",
                detail_json=json.dumps(
                    {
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
                    },
                    ensure_ascii=False,
                ),
                created_at=datetime(2026, 12, 25, 10, 0),
            )
        )
        session.commit()
        service = _service(session)
        service.route_action(
            module="supply_chain", action="create_purchase_order", amount=Decimal("100")
        )
        service.route_action(
            module="supply_chain", action="submit_purchase_order", amount=Decimal("200")
        )
        page = service.list_ledger(page=1, page_size=2)
        assert page["total"] == 3
        assert len(page["items"]) == 2
        assert all(item.created_at is not None for item in page["items"])
        assert page["items"][0].created_at >= page["items"][1].created_at
        second = service.list_ledger(page=2, page_size=2)
        assert len(second["items"]) == 1
        assert second["total"] == 3
        assert second["items"][0].source == "legacy"
        assert second["items"][0].record_id == 1
        empty = service.list_ledger(page=5, page_size=2)
        assert empty["items"] == [] and empty["total"] == 3

        only_supply = service.list_ledger(module="supply_chain")
        assert len(only_supply["items"]) == 3
        assert service.list_ledger(module="profit_recon")["items"] == []
        by_submit = service.list_ledger(action="submit_purchase_order")
        assert {i.source for i in by_submit["items"]} == {"platform", "legacy"}
        day = service.list_ledger(start_date=date(2026, 12, 25), end_date=date(2026, 12, 25))
        assert [i.source for i in day["items"]] == ["legacy"]
        with pytest.raises(ValueError):
            service.list_ledger(page=0)
        with pytest.raises(ValueError):
            service.list_ledger(page_size=101)
        with pytest.raises(ValueError):
            service.list_ledger(start_date=date(2026, 12, 26), end_date=date(2026, 12, 25))


def test_overview_lists_modules_policies_stats_and_system_flags(session_factory):
    with session_factory() as session:
        service = _service(session, erp_write_enabled=False, llm_configured=True)
        service.route_action(
            module="supply_chain", action="create_purchase_order", amount=Decimal("0")
        )
        overview = service.overview()
        modules = overview["modules"]
        assert [m["key"] for m in modules] == ["supply_chain"]
        assert modules[0]["name"] == "供应链计划"
        assert modules[0]["status"] == "online"
        assert modules[0]["actions"][0]["key"] == "create_purchase_order"
        assert modules[0]["policy"]["version"] == "v1"
        assert modules[0]["policy"]["auto_limit"] == "10000"
        assert modules[0]["policy"]["approval_limit"] == "500000"
        assert modules[0]["policy"]["autonomy_level"] == "auto"
        stats = overview["ledger_stats"]
        assert stats["total"] == 1
        assert stats["platform"] == 1
        assert stats["legacy"] == 0
        assert [e.action_key for e in overview["recent_ledger"]] == ["create_purchase_order"]
        assert overview["system_flags"] == {
            "erp_write_enabled": False,
            "llm_configured": True,
        }


def test_update_policy_creates_new_version_and_changes_route_decision(session_factory):
    with session_factory() as session:
        service = _service(session)
        policy = service.update_policy(
            auto_limit=Decimal("5000"),
            approval_limit=Decimal("100000"),
            autonomy_level=AutonomyLevel.ASSISTED,
            actor="planner",
        )
        assert policy.module_key == "supply_chain"
        assert policy.version == "v2"
        assert policy.created_by == "planner"
        assert policy.thresholds.auto_limit == Decimal("5000")
        assert policy.thresholds.approval_limit == Decimal("100000")
        assert policy.autonomy_level is AutonomyLevel.ASSISTED
        view = service.overview()["modules"][0]["policy"]
        assert view["version"] == "v2"
        assert view["auto_limit"] == "5000"
        assert view["approval_limit"] == "100000"
        assert view["autonomy_level"] == "assisted"
        assert view["created_by"] == "planner"
        result = service.route_action(
            module="supply_chain", action="create_purchase_order", amount=Decimal("4000")
        )
        assert result.decision is PolicyDecision.DENY
        assert result.autonomy_level is AutonomyLevel.ASSISTED
        assert result.policy_version == "v2"

        # 同参数保存不新建版本。
        same = service.update_policy(
            auto_limit=Decimal("5000"),
            approval_limit=Decimal("100000"),
            autonomy_level=AutonomyLevel.ASSISTED,
            actor="planner",
        )
        assert same.version == "v2"
        versions = service.list_policy_versions()
        assert [item.version for item in versions] == ["v2", "v1"]
        assert [item.is_active for item in versions] == [True, False]
        assert [item.created_by for item in versions] == ["planner", "system"]

        with pytest.raises(ValueError):
            service.update_policy(
                auto_limit=Decimal("100000"),
                approval_limit=Decimal("5000"),
                autonomy_level=AutonomyLevel.AUTO,
            )
        with pytest.raises(ValueError):
            service.update_policy(
                auto_limit=Decimal("-1"),
                approval_limit=Decimal("5000"),
                autonomy_level=AutonomyLevel.AUTO,
            )
        with pytest.raises(ValueError):
            service.update_policy(
                auto_limit=Decimal("1"),
                approval_limit=Decimal("2"),
                autonomy_level="bad",  # type: ignore[arg-type]
            )
        # 校验失败不得改动已保存策略，也不产生新版本。
        assert service.overview()["modules"][0]["policy"]["version"] == "v2"
        assert service.overview()["modules"][0]["policy"]["auto_limit"] == "5000"
        assert [item.version for item in service.list_policy_versions()] == ["v2", "v1"]


def test_delete_policy_version_guards_active_and_missing(session_factory):
    with session_factory() as session:
        service = _service(session)
        service.update_policy(
            auto_limit=Decimal("5000"),
            approval_limit=Decimal("100000"),
            autonomy_level=AutonomyLevel.ASSISTED,
            actor="planner",
        )
        with pytest.raises(PolicyVersionInUseError):
            service.delete_policy_version("v2")
        service.update_policy(
            auto_limit=Decimal("6000"),
            approval_limit=Decimal("100000"),
            autonomy_level=AutonomyLevel.ASSISTED,
            actor="planner",
        )
        service.delete_policy_version("v2")
        assert [item.version for item in service.list_policy_versions()] == ["v3", "v1"]
        with pytest.raises(PolicyVersionNotFoundError):
            service.delete_policy_version("v2")
