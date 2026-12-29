"""供应链演示数据一键重置集成测试（不触网，Fake ERP 写）。

覆盖：仅 planner 可重置；单事务清空运行链路数据并复位 Fake ERP 序号；
补货扫描批次/策略版本/定时配置不受影响；运行中扫描与真实 ERP 写开关下拒绝。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from contexts.supply_chain.domain.models import (
    DemoResetUnavailableError,
    PermissionDenied,
    ReplenishmentScanSchedule,
    Role,
    RunStatus,
    ScanInProgressError,
)
from contexts.supply_chain.infrastructure.repositories import (
    SqlApprovalRepository,
    SqlDraftRepository,
    SqlIdempotencyKeyRepository,
    SqlPurchaseOrderRepository,
    SqlReplenishmentScanScheduleRepository,
    SqlRunRepository,
)
from contexts.supply_chain.interface.dependencies import SupplyChainContainer
from tests.api.api_support import make_settings, prepare_session_factory
from tests.integration.orchestration_support import AS_OF, SKU, FakeMasterData, Harness


def test_reset_demo_data_clears_pipeline_and_resets_fake_erp(tmp_path: Path) -> None:
    """重置清空运行/检查点/草稿/审批/采购单/账本/幂等键并复位 Fake ERP 序号。"""
    harness = Harness(tmp_path)
    try:
        service = harness.service()
        run = service.run_replenishment(
            sku=SKU,
            as_of=AS_OF,
            idempotency_key="idem-reset",
            role=Role.PLANNER,
        )
        assert run.status is RunStatus.COMPLETED
        assert harness.po_repo().list()[0].po_no == "PO-2026-0001"

        # 保留数据：补货扫描批次与定时配置
        scan = service.run_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        schedule = SqlReplenishmentScanScheduleRepository(harness.session()).save_schedule(
            _default_schedule()
        )
        assert schedule.enabled is False

        for role in (Role.BUYER, Role.VIEWER, Role.FINANCE):
            with pytest.raises(PermissionDenied):
                service.reset_demo_data(role=role)
        assert len(harness.run_repo().list()) == 1

        counts = service.reset_demo_data(role=Role.PLANNER)
        assert counts["runs"] == 1
        assert counts["run_checkpoints"] >= 1
        assert counts["drafts"] == 1
        assert counts["approvals"] == 0
        assert counts["purchase_orders"] == 1
        assert counts["action_ledger"] >= 1
        assert counts["idempotency_keys"] == 1

        session = harness.session()
        assert SqlRunRepository(session).list() == []
        assert SqlDraftRepository(session).list() == []
        assert SqlApprovalRepository(session).list() == []
        assert SqlPurchaseOrderRepository(session).list() == []
        assert harness.ledger_entries() == []
        assert SqlIdempotencyKeyRepository(session).get("idem-reset") is None
        assert harness.scan_repo().get_scan(scan.scan_id) is not None
        kept_schedule = SqlReplenishmentScanScheduleRepository(session).get_schedule()
        assert kept_schedule is not None and kept_schedule.enabled is False
        # Fake ERP 内存状态复位
        assert harness.erp.list_purchase_orders(SKU) == []

        # 重置后首单重新从 PO-2026-0001 开始（同幂等键也可重新使用）
        recreated = harness.service().run_replenishment(
            sku=SKU,
            as_of=AS_OF,
            idempotency_key="idem-reset",
            role=Role.PLANNER,
        )
        assert recreated.status is RunStatus.COMPLETED
        assert "PO-2026-0001" in recreated.explanation
        assert harness.po_repo().list()[0].po_no == "PO-2026-0001"
    finally:
        harness.close()


def test_reset_demo_data_refuses_when_scan_running(tmp_path: Path) -> None:
    """存在运行中的补货扫描批次时拒绝重置，已有链路数据保持不变。"""
    harness = Harness(tmp_path)
    try:
        service = harness.service()
        service.run_replenishment(
            sku=SKU,
            as_of=AS_OF,
            idempotency_key="idem-busy",
            role=Role.PLANNER,
        )
        running = service.start_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        with pytest.raises(ScanInProgressError):
            service.reset_demo_data(role=Role.PLANNER)
        assert len(harness.run_repo().list()) == 1
        assert len(harness.po_repo().list()) == 1
        assert harness.scan_repo().get_scan(running.scan_id) is not None
    finally:
        harness.close()


def test_reset_demo_data_unavailable_when_real_erp_write_enabled(tmp_path: Path) -> None:
    """真实 ERP 写开启（非 Fake 写适配器）时拒绝重置演示数据。"""
    settings = make_settings(
        tmp_path,
        database_url=f"sqlite:///{tmp_path / 'real-erp.db'}",
        erp_write_enabled=True,
        erp_base_url="http://127.0.0.1:9",
        erp_app_id="test-app",
        erp_app_secret="test-secret",
    )
    engine, session_factory = prepare_session_factory(settings.database_url)
    try:
        container = SupplyChainContainer(
            settings,
            session_factory,
            master_data=FakeMasterData(),
        )
        with session_factory() as session:
            service = container.service(session)
            with pytest.raises(DemoResetUnavailableError):
                service.reset_demo_data(role=Role.PLANNER)
    finally:
        engine.dispose()


def _default_schedule() -> ReplenishmentScanSchedule:
    """构造默认暂停的补货定时扫描配置。"""
    return ReplenishmentScanSchedule(
        enabled=False,
        daily_time="08:00",
        as_of=None,
        updated_by="planner",
        updated_at=datetime(2026, 3, 31),
    )
