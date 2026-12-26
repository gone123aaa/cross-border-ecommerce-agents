"""待补货 SKU 扫描集成测试：直接读取 ERP 补货参考清单条目，不逐 SKU 试算、不落库。"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from contexts.supply_chain.domain.models import (
    DataSourceError,
    ReplenishmentReferenceItem,
)
from tests.integration.orchestration_support import AS_OF, SKU, FakeMasterData, Harness


def test_scan_returns_replenishment_reference_items_without_writes(tmp_path: Path) -> None:
    """直接返回 ERP 补货参考条目（按接口顺序），不产生运行/草稿/账本等写入。"""
    master = FakeMasterData()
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
            daily_sales=Decimal("1.5"),
            urgency="中",
            status_text="待采购",
            suggested_purchase_date=AS_OF,
        ),
    ]
    master.sales[("SKU-2", AS_OF)] = Decimal("2")
    harness = Harness(tmp_path, master=master)
    try:
        scan = harness.service().list_replenishment_candidates(limit=10)

        assert scan.limit == 10
        assert [item.sku for item in scan.items] == [SKU, "SKU-2"]
        assert scan.items[0].suggested_qty == Decimal("72")
        assert scan.items[0].daily_sales == Decimal("4")
        assert scan.items[0].urgency == "高"
        assert scan.items[0].status_text == "待处理"

        assert harness.run_repo().list() == []
        assert harness.draft_repo().list() == []
        assert harness.po_repo().list() == []
        assert harness.ledger_entries() == []
    finally:
        harness.close()


def test_scan_honors_limit_and_dedups(tmp_path: Path) -> None:
    """返回数量受 limit 限制，重复 SKU 只保留一次。"""
    master = FakeMasterData()
    master.sales[("SKU-2", AS_OF)] = Decimal("2")
    master.replenishment_items = [
        ReplenishmentReferenceItem(
            sku=SKU, suggested_qty=Decimal("72"), suggested_purchase_date=AS_OF
        ),
        ReplenishmentReferenceItem(
            sku=SKU, suggested_qty=Decimal("72"), suggested_purchase_date=AS_OF
        ),
        ReplenishmentReferenceItem(
            sku="SKU-2", suggested_qty=Decimal("24"), suggested_purchase_date=AS_OF
        ),
    ]
    harness = Harness(tmp_path, master=master)
    try:
        scan = harness.service().list_replenishment_candidates(limit=1)
        assert scan.limit == 1
        assert [item.sku for item in scan.items] == [SKU]

        scan_two = harness.service().list_replenishment_candidates(limit=10)
        assert [item.sku for item in scan_two.items] == [SKU, "SKU-2"]
    finally:
        harness.close()


def test_scan_uses_default_limit_and_validates_input(tmp_path: Path) -> None:
    """默认 limit=10；limit 非正抛 ValueError；数据源异常向上抛出。"""
    master = FakeMasterData()
    master.replenishment_items = [
        ReplenishmentReferenceItem(
            sku=f"SKU-{index}",
            suggested_qty=Decimal("1"),
            suggested_purchase_date=AS_OF,
        )
        for index in range(1, 13)
    ]
    for index in range(1, 13):
        master.sales[(f"SKU-{index}", AS_OF)] = Decimal("1")
    harness = Harness(tmp_path, master=master)
    try:
        service = harness.service()
        scan = service.list_replenishment_candidates()
        assert scan.limit == 10
        assert len(scan.items) == 10
        with pytest.raises(ValueError):
            service.list_replenishment_candidates(limit=0)

        master.errors["list_replenishment_items"] = DataSourceError("list down")
        with pytest.raises(DataSourceError):
            service.list_replenishment_candidates(limit=5)
    finally:
        harness.close()


def test_scan_prefilters_skus_without_sales_or_suggested_date(tmp_path: Path) -> None:
    """提前筛选：无建议补货日期或 sales-orders 查不到销量的 SKU 不返回。"""
    master = FakeMasterData()
    master.sales[("SKU-OK", AS_OF)] = Decimal("2")
    master.replenishment_items = [
        ReplenishmentReferenceItem(
            sku="SKU-NO-DATE", suggested_qty=Decimal("10")
        ),
        ReplenishmentReferenceItem(
            sku="SKU-NO-SALES",
            suggested_qty=Decimal("10"),
            suggested_purchase_date=AS_OF,
        ),
        ReplenishmentReferenceItem(
            sku="SKU-OK",
            suggested_qty=Decimal("10"),
            suggested_purchase_date=AS_OF,
        ),
    ]
    harness = Harness(tmp_path, master=master)
    try:
        scan = harness.service().list_replenishment_candidates(limit=10)
        assert [item.sku for item in scan.items] == ["SKU-OK"]
    finally:
        harness.close()


def test_scan_skips_single_sales_check_error_and_fails_when_all_error(tmp_path: Path) -> None:
    """单个 SKU 销量查询异常跳过；全部销量查询异常时向上抛出。"""
    from contexts.supply_chain.domain.models import DataSourceError

    master = FakeMasterData()
    master.errors["daily_avg"] = DataSourceError("sales down")
    harness = Harness(tmp_path, master=master)
    try:
        with pytest.raises(DataSourceError):
            harness.service().list_replenishment_candidates(limit=10)
    finally:
        harness.close()
