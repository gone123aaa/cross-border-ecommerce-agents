"""待补货 SKU 推荐集成测试：读取最近成功批次中有决策结果的明细，不实时调用 ERP。"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from contexts.supply_chain.domain.models import (
    DataSourceError,
    InventorySnapshot,
    ReplenishmentItemStatus,
    ReplenishmentReferenceItem,
    ReplenishmentRule,
    ReplenishmentScanStatus,
    Role,
    SupplierQuote,
)
from tests.integration.orchestration_support import (
    AS_OF,
    SKU,
    FakeMasterData,
    Harness,
    default_suppliers,
    tee_rule,
)


def _configure_mixed_master(master: FakeMasterData) -> None:
    """配置覆盖建议/无需补货/无合规供应商/缺销量/失败五类结果的扫描假数据。"""
    master.sales[("SKU-2", AS_OF)] = Decimal("4")
    master.inventory["SKU-2"] = master.inventory[SKU]
    master.rules["SKU-2"] = tee_rule()
    master.suppliers["SKU-2"] = default_suppliers()

    master.sales[("SKU-NO", AS_OF)] = Decimal("1")
    master.inventory["SKU-NO"] = InventorySnapshot(on_hand_available=1000, fba_available=0)
    master.rules["SKU-NO"] = ReplenishmentRule(20, 14, 24, 24, Decimal("10"))
    master.suppliers["SKU-NO"] = default_suppliers()

    master.inventory["SKU-NOSUP"] = master.inventory[SKU]
    master.sales[("SKU-NOSUP", AS_OF)] = Decimal("4")
    master.rules["SKU-NOSUP"] = tee_rule()
    master.suppliers["SKU-NOSUP"] = [
        SupplierQuote("SUP-X", "inactive", Decimal("39"), 18, None, 24)
    ]

    master.rules["SKU-NOSALES"] = tee_rule()
    master.suppliers["SKU-NOSALES"] = default_suppliers()

    master.sales[("SKU-FAIL", AS_OF)] = Decimal("2")
    master.rules["SKU-FAIL"] = tee_rule()
    master.suppliers["SKU-FAIL"] = default_suppliers()
    master.sku_errors[("daily_avg", "SKU-FAIL")] = DataSourceError("sales timeout")

    master.replenishment_items = [
        ReplenishmentReferenceItem(
            sku=SKU,
            suggested_qty=Decimal("72"),
            daily_sales=Decimal("4"),
            urgency="高",
            status_text="待处理",
            suggested_purchase_date=AS_OF,
        ),
        ReplenishmentReferenceItem(
            sku="SKU-2",
            suggested_qty=Decimal("24"),
            daily_sales=Decimal("2"),
            urgency="中",
            status_text="待采购",
            suggested_purchase_date=AS_OF,
        ),
        ReplenishmentReferenceItem(
            sku="SKU-NO",
            suggested_qty=Decimal("10"),
            suggested_purchase_date=AS_OF,
        ),
        ReplenishmentReferenceItem(
            sku="SKU-NOSUP",
            suggested_qty=Decimal("10"),
            suggested_purchase_date=AS_OF,
        ),
        ReplenishmentReferenceItem(
            sku="SKU-NOSALES",
            suggested_qty=Decimal("10"),
            suggested_purchase_date=AS_OF,
        ),
        ReplenishmentReferenceItem(
            sku="SKU-FAIL",
            suggested_qty=Decimal("10"),
            suggested_purchase_date=AS_OF,
        ),
    ]


def test_candidates_empty_before_any_completed_scan(tmp_path: Path) -> None:
    """尚未有成功扫描批次时返回空列表，且不调用 ERP 主数据端口。"""
    master = FakeMasterData()
    master.replenishment_items = [
        ReplenishmentReferenceItem(
            sku=SKU, suggested_qty=Decimal("72"), suggested_purchase_date=AS_OF
        )
    ]
    harness = Harness(tmp_path, master=master)
    try:
        result = harness.service().list_replenishment_candidates()
        assert result.scan is None
        assert result.items == []
        assert result.total == 0
        assert result.page == 1
        assert result.page_size == 50
        assert master.scan_context_calls == 0
    finally:
        harness.close()


def test_candidates_return_decision_result_items_with_filters_and_pagination(
    tmp_path: Path,
) -> None:
    """推荐列表返回最近成功批次中有决策结果的明细（含建议/无需补货/无合规供应商）。"""
    master = FakeMasterData()
    _configure_mixed_master(master)
    harness = Harness(tmp_path, master=master)
    try:
        scan = harness.service().run_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        assert scan.status is ReplenishmentScanStatus.COMPLETED
        assert scan.suggested_count == 2
        assert scan.no_replenishment_count == 1
        assert scan.stopped_count == 2
        assert scan.failed_count == 1

        # 写入后主数据不可用也不影响读库。
        master.errors["load_scan_context"] = DataSourceError("erp down")
        master.errors["daily_avg"] = DataSourceError("erp down")

        result = harness.service().list_replenishment_candidates()
        assert result.scan is not None
        assert result.scan.scan_id == scan.scan_id
        # 只包含有 decision_json 的 4 条：2 条建议、1 条无需补货、1 条无合规供应商；
        # missing_sales 与 failed 无决策结果不进入推荐列表。
        assert [item.sku for item in result.items] == [SKU, "SKU-2", "SKU-NO", "SKU-NOSUP"]
        assert result.total == 4
        assert result.page == 1
        assert result.page_size == 50
        assert [item.status for item in result.items] == [
            ReplenishmentItemStatus.SUGGESTED,
            ReplenishmentItemStatus.SUGGESTED,
            ReplenishmentItemStatus.NO_REPLENISHMENT,
            ReplenishmentItemStatus.STOPPED,
        ]
        first = result.items[0]
        assert first.suggested_qty == 72
        assert first.recommended_supplier == "SUP-B"
        assert first.urgency == "高"
        assert first.status_text == "待处理"
        assert first.suggested_purchase_date == AS_OF
        assert first.reference_suggested_qty == Decimal("72")
        assert first.reference_daily_sales == Decimal("4")
        stopped = result.items[3]
        assert stopped.stop_reason.value == "no_compliant_supplier"
        assert stopped.decision_json is not None

        suggested = harness.service().list_replenishment_candidates(
            status=ReplenishmentItemStatus.SUGGESTED
        )
        assert suggested.total == 2
        assert [item.sku for item in suggested.items] == [SKU, "SKU-2"]

        stopped_only = harness.service().list_replenishment_candidates(
            status=ReplenishmentItemStatus.STOPPED
        )
        assert stopped_only.total == 1
        assert [item.sku for item in stopped_only.items] == ["SKU-NOSUP"]

        no_replenishment = harness.service().list_replenishment_candidates(
            status=ReplenishmentItemStatus.NO_REPLENISHMENT
        )
        assert no_replenishment.total == 1
        assert [item.sku for item in no_replenishment.items] == ["SKU-NO"]

        failed_only = harness.service().list_replenishment_candidates(
            status=ReplenishmentItemStatus.FAILED
        )
        assert failed_only.total == 0
        assert failed_only.items == []

        page_one = harness.service().list_replenishment_candidates(page=1, page_size=2)
        assert page_one.total == 4
        assert page_one.page == 1
        assert page_one.page_size == 2
        assert [item.sku for item in page_one.items] == [SKU, "SKU-2"]
        page_two = harness.service().list_replenishment_candidates(page=2, page_size=2)
        assert [item.sku for item in page_two.items] == ["SKU-NO", "SKU-NOSUP"]

        service = harness.service()
        with pytest.raises(ValueError):
            service.list_replenishment_candidates(page=0)
        with pytest.raises(ValueError):
            service.list_replenishment_candidates(page_size=0)
        with pytest.raises(ValueError):
            service.list_replenishment_candidates(page_size=201)

        # 仍不产生运行/草稿/账本写入。
        assert harness.run_repo().list() == []
        assert harness.draft_repo().list() == []
        assert harness.ledger_entries() == []
    finally:
        harness.close()


def test_candidates_survive_failed_later_scan(tmp_path: Path) -> None:
    """后续扫描失败不覆盖上一成功批次，推荐列表继续返回上一成功结果。"""
    master = FakeMasterData()
    master.replenishment_items = [
        ReplenishmentReferenceItem(sku=SKU, suggested_qty=Decimal("72"))
    ]
    harness = Harness(tmp_path, master=master)
    try:
        first = harness.service().run_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        master.errors["load_scan_context"] = DataSourceError("erp down")
        failed = harness.service().run_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        assert failed.status is ReplenishmentScanStatus.FAILED

        result = harness.service().list_replenishment_candidates()
        assert result.scan is not None and result.scan.scan_id == first.scan_id
        assert [item.sku for item in result.items] == [SKU]
    finally:
        harness.close()
