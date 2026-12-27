"""待补货 SKU 推荐集成测试：读取最近一次成功扫描批次的成功建议，不实时调用 ERP。"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from contexts.supply_chain.domain.models import (
    DataSourceError,
    ReplenishmentItemStatus,
    ReplenishmentReferenceItem,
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
        result = harness.service().list_replenishment_candidates(limit=10)
        assert result.scan is None
        assert result.items == []
        assert result.limit == 10
        assert master.scan_context_calls == 0
    finally:
        harness.close()


def test_candidates_return_latest_completed_suggested_items_only(tmp_path: Path) -> None:
    """推荐列表只返回最近成功批次的 suggested 明细，保留参考字段且限制条数。"""
    master = FakeMasterData()
    master.sales[("SKU-2", AS_OF)] = Decimal("4")
    master.inventory["SKU-2"] = master.inventory[SKU]
    master.rules["SKU-2"] = tee_rule()
    master.suppliers["SKU-2"] = default_suppliers()
    master.inventory["SKU-NOSUP"] = master.inventory[SKU]
    master.sales[("SKU-NOSUP", AS_OF)] = Decimal("4")
    master.rules["SKU-NOSUP"] = tee_rule()
    master.suppliers["SKU-NOSUP"] = [
        SupplierQuote("SUP-X", "inactive", Decimal("39"), 18, None, 24)
    ]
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
            sku="SKU-NOSUP", suggested_qty=Decimal("10"), suggested_purchase_date=AS_OF
        ),
    ]
    harness = Harness(tmp_path, master=master)
    try:
        scan = harness.service().run_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        assert scan.status is ReplenishmentScanStatus.COMPLETED
        assert scan.suggested_count == 2
        assert scan.stopped_count == 1

        # 写入后主数据不可用也不影响读库。
        master.errors["load_scan_context"] = DataSourceError("erp down")
        master.errors["daily_avg"] = DataSourceError("erp down")

        result = harness.service().list_replenishment_candidates(limit=10)
        assert result.scan is not None
        assert result.scan.scan_id == scan.scan_id
        assert [item.sku for item in result.items] == [SKU, "SKU-2"]
        assert all(item.status is ReplenishmentItemStatus.SUGGESTED for item in result.items)
        first = result.items[0]
        assert first.suggested_qty == 72
        assert first.recommended_supplier == "SUP-B"
        assert first.urgency == "高"
        assert first.status_text == "待处理"
        assert first.suggested_purchase_date == AS_OF
        assert first.reference_suggested_qty == Decimal("72")
        assert first.reference_daily_sales == Decimal("4")

        limited = harness.service().list_replenishment_candidates(limit=1)
        assert limited.limit == 1
        assert [item.sku for item in limited.items] == [SKU]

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

        result = harness.service().list_replenishment_candidates(limit=10)
        assert result.scan is not None and result.scan.scan_id == first.scan_id
        assert [item.sku for item in result.items] == [SKU]
    finally:
        harness.close()
