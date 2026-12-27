"""补货扫描应用服务集成测试：批量扫描规则试算、状态分类、批次统计与读库推荐。"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from contexts.supply_chain.domain.models import (
    ApprovalRoute,
    DataSourceError,
    InventorySnapshot,
    PermissionDenied,
    PolicyDecision,
    ReplenishmentItemStatus,
    ReplenishmentReferenceItem,
    ReplenishmentRule,
    ReplenishmentScan,
    ReplenishmentScanItem,
    ReplenishmentScanStatus,
    RiskLevel,
    Role,
    ScanInProgressError,
    ScanTrigger,
    StopReason,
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


def _add_sku(
    master: FakeMasterData,
    sku: str,
    *,
    sales: Decimal | None,
    inventory: InventorySnapshot | None = None,
    rule: ReplenishmentRule | None = None,
    suppliers: list[SupplierQuote] | None = None,
) -> None:
    """向假主数据补充一个 SKU 的销量/库存/规则/供应商配置。"""
    if sales is not None:
        master.sales[(sku, AS_OF)] = sales
    master.inventory[sku] = inventory or InventorySnapshot(
        on_hand_available=15, fba_available=70, reserved=0, unavailable=0
    )
    if rule is not None:
        master.rules[sku] = rule
    if suppliers is not None:
        master.suppliers[sku] = suppliers


def _ref(
    sku: str,
    *,
    suggested_qty: Decimal = Decimal("10"),
    daily_sales: Decimal | None = Decimal("2"),
    urgency: str = "中",
    status_text: str = "待处理",
    suggested_purchase_date: date | None = AS_OF,
) -> ReplenishmentReferenceItem:
    """构造补货参考清单条目。"""
    return ReplenishmentReferenceItem(
        sku=sku,
        suggested_qty=suggested_qty,
        daily_sales=daily_sales,
        urgency=urgency,
        status_text=status_text,
        suggested_purchase_date=suggested_purchase_date,
    )


def test_scan_classifies_items_and_persists_without_other_writes(tmp_path: Path) -> None:
    """扫描按规则逐 SKU 分类落库，不写运行/草稿/账本，并记录参考字段与失败原因。"""
    master = FakeMasterData()
    # 无需补货：销量 1，库存充足，净缺口 0。
    _add_sku(
        master,
        "SKU-NO",
        sales=Decimal("1"),
        inventory=InventorySnapshot(on_hand_available=1000, fba_available=0),
        rule=ReplenishmentRule(20, 14, 24, 24, Decimal("10")),
        suppliers=default_suppliers(),
    )
    # 无合规供应商：规则计算有建议量但只有停用供应商。
    _add_sku(
        master,
        "SKU-NOSUP",
        sales=Decimal("4"),
        rule=tee_rule(),
        suppliers=[
            SupplierQuote(
                supplier_id="SUP-X",
                compliance="inactive",
                unit_price=Decimal("39"),
                lead_time_days=18,
                quality_note=None,
                moq=24,
            )
        ],
    )
    # 无销量：daily_avg 返回 None → missing_sales。
    _add_sku(master, "SKU-NOSALES", sales=None, rule=tee_rule(), suppliers=default_suppliers())
    # 单 SKU 销量查询异常 → failed。
    _add_sku(master, "SKU-FAIL", sales=Decimal("2"), rule=tee_rule(), suppliers=default_suppliers())
    master.sku_errors[("daily_avg", "SKU-FAIL")] = DataSourceError("sales timeout")
    # 商品主数据缺失 → failed。
    _add_sku(master, "SKU-NORULE", sales=Decimal("2"), suppliers=default_suppliers())
    master.replenishment_items = [
        _ref(SKU, suggested_qty=Decimal("72"), daily_sales=Decimal("4"), status_text="待处理"),
        _ref("SKU-NO"),
        _ref("SKU-NOSUP", urgency="高"),
        _ref("SKU-NOSALES", urgency="低", status_text="待采购"),
        _ref("SKU-FAIL"),
        _ref("SKU-NORULE"),
    ]
    harness = Harness(tmp_path, master=master)
    try:
        scan = harness.service().run_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)

        assert scan.status is ReplenishmentScanStatus.COMPLETED
        assert scan.as_of == AS_OF
        assert scan.trigger is ScanTrigger.MANUAL
        assert scan.triggered_by == "planner"
        assert scan.scanned_count == 6
        assert scan.suggested_count == 1
        assert scan.no_replenishment_count == 1
        assert scan.stopped_count == 2
        assert scan.failed_count == 2
        assert scan.finished_at is not None
        assert master.scan_context_calls == 1

        items = {item.sku: item for item in harness.scan_repo().list_items(scan.scan_id)}
        assert set(items) == {SKU, "SKU-NO", "SKU-NOSUP", "SKU-NOSALES", "SKU-FAIL", "SKU-NORULE"}

        suggested = items[SKU]
        assert suggested.status is ReplenishmentItemStatus.SUGGESTED
        assert suggested.suggested_qty == 72
        assert suggested.risk_level is RiskLevel.LOW
        assert suggested.approval_route is ApprovalRoute.AUTO
        assert suggested.recommended_supplier == "SUP-B"
        assert suggested.policy_decision is PolicyDecision.AUTO
        assert suggested.policy_version == "v1"
        assert suggested.reference_suggested_qty == Decimal("72")
        assert suggested.reference_daily_sales == Decimal("4")
        assert suggested.urgency == "中"
        assert suggested.status_text == "待处理"
        assert suggested.suggested_purchase_date == AS_OF
        assert suggested.decision_json is not None
        assert json.loads(suggested.decision_json)["suggested_qty"] == 72
        assert suggested.supplier_json is not None
        assert json.loads(suggested.supplier_json)["recommended"] == "SUP-B"
        assert "SUP-B" in suggested.explanation
        assert suggested.stop_reason is None

        no_repl = items["SKU-NO"]
        assert no_repl.status is ReplenishmentItemStatus.NO_REPLENISHMENT
        assert no_repl.suggested_qty == 0
        assert no_repl.stop_reason is None
        assert no_repl.recommended_supplier is None
        assert no_repl.policy_decision is None
        assert no_repl.decision_json is not None
        assert json.loads(no_repl.decision_json)["suggested_qty"] == 0

        no_sup = items["SKU-NOSUP"]
        assert no_sup.status is ReplenishmentItemStatus.STOPPED
        assert no_sup.stop_reason is StopReason.NO_COMPLIANT_SUPPLIER
        assert no_sup.recommended_supplier is None
        assert no_sup.approval_route is None
        assert no_sup.explanation
        assert no_sup.urgency == "高"
        assert no_sup.decision_json is not None
        assert json.loads(no_sup.decision_json)["suggested_qty"] == 72

        no_sales = items["SKU-NOSALES"]
        assert no_sales.status is ReplenishmentItemStatus.STOPPED
        assert no_sales.stop_reason is StopReason.MISSING_SALES
        assert no_sales.decision_json is None
        assert no_sales.status_text == "待采购"
        assert "missing_sales" in no_sales.explanation

        failed = items["SKU-FAIL"]
        assert failed.status is ReplenishmentItemStatus.FAILED
        assert failed.error_message is not None and "sales timeout" in failed.error_message
        assert failed.decision_json is None

        no_rule = items["SKU-NORULE"]
        assert no_rule.status is ReplenishmentItemStatus.FAILED
        assert no_rule.error_message is not None and "商品主数据缺失" in no_rule.error_message

        # 不写其它控制面表。
        assert harness.run_repo().list() == []
        assert harness.draft_repo().list() == []
        assert harness.po_repo().list() == []
        assert harness.approval_repo().list() == []
        assert harness.ledger_entries() == []
    finally:
        harness.close()


def test_candidates_read_latest_completed_scan_without_erp_calls(tmp_path: Path) -> None:
    """待补货推荐改为读最近成功批次的建议，返回上限生效且不调用 ERP 端口。"""
    master = FakeMasterData()
    _add_sku(master, "SKU-2", sales=Decimal("4"), rule=tee_rule(), suppliers=default_suppliers())
    master.replenishment_items = [_ref(SKU), _ref("SKU-2"), _ref("SKU-NOSALES")]
    harness = Harness(tmp_path, master=master)
    try:
        service = harness.service()
        empty = service.list_replenishment_candidates()
        assert empty.scan is None
        assert empty.items == []
        assert empty.total == 0
        assert empty.page == 1
        assert empty.page_size == 50

        scan = service.run_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        # 后续任何 ERP 读取失败都不影响读库接口。
        master.errors["load_scan_context"] = DataSourceError("erp down")
        master.errors["daily_avg"] = DataSourceError("erp down")

        result = harness.service().list_replenishment_candidates(page_size=1)
        assert result.scan is not None and result.scan.scan_id == scan.scan_id
        assert result.scan.as_of == AS_OF
        assert result.scan.status is ReplenishmentScanStatus.COMPLETED
        assert result.scan.suggested_count == 2
        assert result.page_size == 1
        assert result.total == 2
        assert [item.sku for item in result.items] == [SKU]
        assert result.items[0].status is ReplenishmentItemStatus.SUGGESTED

        result_two = harness.service().list_replenishment_candidates()
        assert [item.sku for item in result_two.items] == [SKU, "SKU-2"]
        with pytest.raises(ValueError):
            service.list_replenishment_candidates(page=0)
        with pytest.raises(ValueError):
            service.list_replenishment_candidates(page_size=201)
    finally:
        harness.close()


def test_scan_honors_limit_explicit_skus_and_pool_filter(tmp_path: Path) -> None:
    """扫描范围：只扫补货清单内 SKU，支持 limit 截断与指定 SKU 过滤。"""
    master = FakeMasterData()
    for sku in ("SKU-2", "SKU-3"):
        _add_sku(master, sku, sales=Decimal("4"), rule=tee_rule(), suppliers=default_suppliers())
    master.replenishment_items = [
        _ref(SKU, urgency="中"),
        _ref("SKU-2", urgency="高"),
        _ref("SKU-3", urgency="低"),
    ]
    harness = Harness(tmp_path, master=master)
    try:
        service = harness.service()
        limited = service.run_replenishment_scan(as_of=AS_OF, limit=2, role=Role.PLANNER)
        assert limited.scanned_count == 2
        assert [item.sku for item in harness.scan_repo().list_items(limited.scan_id)] == [
            SKU,
            "SKU-2",
        ]
        assert json.loads(limited.params_json or "{}") == {"limit": 2}

        selected = service.run_replenishment_scan(
            as_of=AS_OF,
            skus=["SKU-3", "SKU-3", "NOT-IN-POOL"],
            role=Role.BUYER,
            trigger=ScanTrigger.SCRIPT,
            triggered_by="script",
        )
        assert selected.scanned_count == 1
        assert [item.sku for item in harness.scan_repo().list_items(selected.scan_id)] == [
            "SKU-3"
        ]
        assert selected.trigger is ScanTrigger.SCRIPT
        assert selected.triggered_by == "script"
        assert json.loads(selected.params_json or "{}") == {"skus": ["SKU-3", "NOT-IN-POOL"]}

        missing = service.run_replenishment_scan(
            as_of=AS_OF, skus=["NOT-IN-POOL"], role=Role.PLANNER
        )
        assert missing.status is ReplenishmentScanStatus.FAILED
        assert missing.error_message is not None and "指定的 SKU" in missing.error_message
    finally:
        harness.close()


def test_scan_validates_permissions_and_parameters(tmp_path: Path) -> None:
    """扫描权限与参数校验：viewer 越权；limit/skus 越界抛出 ValueError。"""
    master = FakeMasterData()
    master.replenishment_items = [_ref(SKU)]
    harness = Harness(tmp_path, master=master)
    try:
        service = harness.service()
        with pytest.raises(PermissionDenied):
            service.run_replenishment_scan(as_of=AS_OF, role=Role.VIEWER)
        with pytest.raises(ValueError):
            service.run_replenishment_scan(as_of=AS_OF, limit=0, role=Role.PLANNER)
        with pytest.raises(ValueError):
            service.run_replenishment_scan(as_of=AS_OF, limit=501, role=Role.PLANNER)
        with pytest.raises(ValueError):
            service.run_replenishment_scan(as_of=AS_OF, skus=["  "], role=Role.PLANNER)
        with pytest.raises(ValueError):
            service.run_replenishment_scan(
                as_of=AS_OF, skus=[f"SKU-{i}" for i in range(101)], role=Role.PLANNER
            )
    finally:
        harness.close()


def test_scan_uses_default_as_of_and_marks_all_failed_batch_failed(tmp_path: Path) -> None:
    """未传观察日取默认观察日；全部 SKU 失败或数据源整体失败则批次 failed。"""
    master = FakeMasterData()
    master.replenishment_items = [_ref(SKU)]
    harness = Harness(tmp_path, master=master)
    try:
        service = harness.service()
        first = service.run_replenishment_scan(role=Role.PLANNER)
        assert first.as_of == AS_OF
        assert first.status is ReplenishmentScanStatus.COMPLETED

        # 全部 SKU 失败 → 批次 failed，仍保留失败明细。
        master.sku_errors[("daily_avg", SKU)] = DataSourceError("sales down")
        all_failed = harness.service().run_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        assert all_failed.status is ReplenishmentScanStatus.FAILED
        assert all_failed.scanned_count == 1
        assert all_failed.failed_count == 1
        assert all_failed.error_message is not None
        assert "全部 SKU 扫描失败" in all_failed.error_message
        failed_items = harness.scan_repo().list_items(all_failed.scan_id)
        assert failed_items[0].status is ReplenishmentItemStatus.FAILED

        # 主数据整体读取失败 → 批次 failed，无明细。
        master.sku_errors.clear()
        master.errors["load_scan_context"] = DataSourceError("erp down")
        fatal = harness.service().run_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        assert fatal.status is ReplenishmentScanStatus.FAILED
        assert fatal.error_message is not None and "外部 ERP 数据读取失败" in fatal.error_message
        assert harness.scan_repo().list_items(fatal.scan_id) == []

        # 推荐列表仍读取最近一次成功批次（first），不受失败批次影响。
        candidates = harness.service().list_replenishment_candidates()
        assert candidates.scan is not None
        assert candidates.scan.scan_id == first.scan_id
        assert [item.sku for item in candidates.items] == [SKU]
    finally:
        harness.close()


def test_scan_start_blocks_concurrent_and_mark_interrupted_failed(tmp_path: Path) -> None:
    """手动触发先创建 running 批次并阻止并发；遗留 running 可清理为 failed 后重新扫描。"""
    from contexts.supply_chain.domain.models import ScanInProgressError

    master = FakeMasterData()
    master.replenishment_items = [_ref(SKU)]
    harness = Harness(tmp_path, master=master)
    try:
        service = harness.service()
        started = service.start_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        assert started.status is ReplenishmentScanStatus.RUNNING
        assert started.finished_at is None
        # 运行中批次不作为成功结果返回。
        assert harness.service().list_replenishment_candidates().scan is None
        with pytest.raises(ScanInProgressError):
            harness.service().start_replenishment_scan(as_of=AS_OF, role=Role.BUYER)

        assert service.mark_interrupted_scans_failed() == 1
        cleaned = harness.scan_repo().get_scan(started.scan_id)
        assert cleaned is not None and cleaned.status is ReplenishmentScanStatus.FAILED
        assert cleaned.error_message

        restarted = harness.service().start_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        finished = harness.service().execute_replenishment_scan(restarted.scan_id)
        assert finished.status is ReplenishmentScanStatus.COMPLETED
        assert finished.suggested_count == 1
        with pytest.raises(ValueError):
            harness.service().execute_replenishment_scan(restarted.scan_id)
        with pytest.raises(ValueError):
            harness.service().execute_replenishment_scan("scan-missing")
    finally:
        harness.close()


def test_scan_empty_pool_completes_with_zero_counts(tmp_path: Path) -> None:
    """补货清单没有正数建议条目时批次成功完成且计数为 0。"""
    master = FakeMasterData()
    master.replenishment_items = []
    harness = Harness(tmp_path, master=master)
    try:
        scan = harness.service().run_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        assert scan.status is ReplenishmentScanStatus.COMPLETED
        assert scan.scanned_count == 0
        assert scan.suggested_count == 0
        assert harness.scan_repo().list_items(scan.scan_id) == []
    finally:
        harness.close()


def test_list_scans_and_items_history_pagination(tmp_path: Path) -> None:
    """扫描历史与明细分页：按开始时间倒序、状态过滤、批次不存在返回 None、分页边界校验。"""
    master = FakeMasterData()
    _add_sku(
        master,
        "SKU-OK",
        sales=Decimal("1"),
        inventory=InventorySnapshot(on_hand_available=1000, fba_available=0),
        rule=ReplenishmentRule(20, 14, 24, 24, Decimal("10")),
        suppliers=default_suppliers(),
    )
    _add_sku(master, "SKU-FAIL", sales=Decimal("2"), rule=tee_rule(), suppliers=default_suppliers())
    master.sku_errors[("daily_avg", "SKU-FAIL")] = DataSourceError("sales timeout")
    master.replenishment_items = [_ref("SKU-OK"), _ref("SKU-FAIL")]
    harness = Harness(tmp_path, master=master)
    try:
        first = harness.service().run_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        second = harness.service().run_replenishment_scan(
            as_of=AS_OF, skus=["SKU-OK"], role=Role.PLANNER
        )
        assert first.failed_count == 1

        page = harness.service().list_replenishment_scans(page=1, page_size=1)
        assert page["total"] == 2
        assert page["page"] == 1
        assert page["pageSize"] == 1
        assert [scan.scan_id for scan in page["items"]] == [second.scan_id]
        page2 = harness.service().list_replenishment_scans(page=2, page_size=1)
        assert [scan.scan_id for scan in page2["items"]] == [first.scan_id]
        with pytest.raises(ValueError):
            harness.service().list_replenishment_scans(page=0)
        with pytest.raises(ValueError):
            harness.service().list_replenishment_scans(page_size=101)

        items_page = harness.service().list_replenishment_scan_items(
            first.scan_id, page=1, page_size=1
        )
        assert items_page is not None
        assert items_page["total"] == 2
        assert len(items_page["items"]) == 1
        items_page2 = harness.service().list_replenishment_scan_items(
            first.scan_id, page=2, page_size=1
        )
        assert len(items_page2["items"]) == 1
        failed_page = harness.service().list_replenishment_scan_items(
            first.scan_id, status=ReplenishmentItemStatus.FAILED
        )
        assert failed_page is not None
        assert failed_page["total"] == 1
        assert [item.sku for item in failed_page["items"]] == ["SKU-FAIL"]
        assert harness.service().list_replenishment_scan_items("scan-missing") is None
        with pytest.raises(ValueError):
            harness.service().list_replenishment_scan_items(first.scan_id, page_size=201)
        with pytest.raises(ValueError):
            harness.service().list_replenishment_scan_items(first.scan_id, page=0)
    finally:
        harness.close()


def test_retry_failed_scan_creates_new_batch_with_failed_skus(tmp_path: Path) -> None:
    """失败重试：仅取 failed SKU 新建 retry 批次（同观察日、保留源批次），权限与冲突校验。"""
    master = FakeMasterData()
    _add_sku(
        master,
        "SKU-OK",
        sales=Decimal("1"),
        inventory=InventorySnapshot(on_hand_available=1000, fba_available=0),
        rule=ReplenishmentRule(20, 14, 24, 24, Decimal("10")),
        suppliers=default_suppliers(),
    )
    _add_sku(master, "SKU-FAIL", sales=Decimal("2"), rule=tee_rule(), suppliers=default_suppliers())
    master.sku_errors[("daily_avg", "SKU-FAIL")] = DataSourceError("sales timeout")
    master.replenishment_items = [_ref("SKU-OK"), _ref("SKU-FAIL")]
    harness = Harness(tmp_path, master=master)
    try:
        source = harness.service().run_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        assert source.failed_count == 1

        with pytest.raises(PermissionDenied):
            harness.service().retry_failed_scan(source.scan_id, role=Role.VIEWER)
        assert harness.service().retry_failed_scan("scan-missing", role=Role.PLANNER) is None

        master.sku_errors.pop(("daily_avg", "SKU-FAIL"), None)
        retried = harness.service().retry_failed_scan(source.scan_id, role=Role.BUYER)
        assert retried is not None
        assert retried.status is ReplenishmentScanStatus.RUNNING
        assert retried.trigger is ScanTrigger.RETRY
        assert retried.triggered_by == "buyer"
        assert retried.as_of == source.as_of
        assert json.loads(retried.params_json or "{}") == {
            "skus": ["SKU-FAIL"],
            "retryOf": source.scan_id,
        }
        with pytest.raises(ScanInProgressError):
            harness.service().retry_failed_scan(source.scan_id, role=Role.PLANNER)

        finished = harness.service().execute_replenishment_scan(retried.scan_id)
        assert finished.status is ReplenishmentScanStatus.COMPLETED
        assert finished.scanned_count == 1
        items = harness.scan_repo().list_items(retried.scan_id)
        assert [item.sku for item in items] == ["SKU-FAIL"]
        assert harness.scan_repo().get_scan(source.scan_id).failed_count == 1

        no_failed = harness.service().run_replenishment_scan(
            as_of=AS_OF, skus=["SKU-OK"], role=Role.PLANNER
        )
        with pytest.raises(ValueError):
            harness.service().retry_failed_scan(no_failed.scan_id, role=Role.PLANNER)
    finally:
        harness.close()


def test_retry_failed_scan_allows_up_to_500_skus(tmp_path: Path) -> None:
    """重试失败项支持最多 500 个 SKU；超过 500 个拒绝。"""
    harness = Harness(tmp_path)
    try:
        repo = harness.scan_repo()
        repo.save_scan(
            ReplenishmentScan(
                scan_id="scan-101",
                as_of=AS_OF,
                status=ReplenishmentScanStatus.COMPLETED,
                trigger=ScanTrigger.MANUAL,
            )
        )
        repo.save_items(
            [
                ReplenishmentScanItem(
                    scan_id="scan-101",
                    sku=f"SKU-{index}",
                    as_of=AS_OF,
                    status=ReplenishmentItemStatus.FAILED,
                    error_message="HTTP 503",
                )
                for index in range(101)
            ]
        )
        retried = harness.service().retry_failed_scan("scan-101", role=Role.PLANNER)
        assert retried is not None
        params = json.loads(retried.params_json or "{}")
        assert len(params["skus"]) == 101
        assert params["retryOf"] == "scan-101"

        repo.save_scan(
            ReplenishmentScan(
                scan_id="scan-501",
                as_of=AS_OF,
                status=ReplenishmentScanStatus.FAILED,
                trigger=ScanTrigger.MANUAL,
            )
        )
        repo.save_items(
            [
                ReplenishmentScanItem(
                    scan_id="scan-501",
                    sku=f"BIG-{index}",
                    as_of=AS_OF,
                    status=ReplenishmentItemStatus.FAILED,
                )
                for index in range(501)
            ]
        )
        harness.service().mark_interrupted_scans_failed()
        with pytest.raises(ValueError):
            harness.service().retry_failed_scan("scan-501", role=Role.PLANNER)
    finally:
        harness.close()


def test_scan_schedule_defaults_update_permissions_and_validation(tmp_path: Path) -> None:
    """定时配置：默认暂停 08:00；仅 planner 可改；启用计算下次执行时间；暂停为 None。"""
    harness = Harness(tmp_path)
    now = datetime(2026, 12, 27, 1, 0, tzinfo=UTC)  # 上海 09:00
    try:
        default_view = harness.service().get_replenishment_scan_schedule(
            role=Role.VIEWER, now=now
        )
        assert default_view.schedule.enabled is False
        assert default_view.schedule.daily_time == "08:00"
        assert default_view.schedule.as_of is None
        assert default_view.schedule.updated_by == "system"
        assert default_view.next_run_at is None

        for role in (Role.BUYER, Role.VIEWER, Role.FINANCE):
            with pytest.raises(PermissionDenied):
                harness.service().update_replenishment_scan_schedule(
                    enabled=True,
                    daily_time="09:30",
                    as_of=None,
                    role=role,
                    now=now,
                )
        with pytest.raises(PermissionDenied):
            harness.service().get_replenishment_scan_schedule(
                role=Role.FINANCE, now=now
            )
        with pytest.raises(ValueError):
            harness.service().update_replenishment_scan_schedule(
                enabled=True,
                daily_time="25:00",
                as_of=None,
                role=Role.PLANNER,
                now=now,
            )

        updated = harness.service().update_replenishment_scan_schedule(
            enabled=True,
            daily_time="09:30",
            as_of=date(2026, 11, 19),
            role=Role.PLANNER,
            now=now,
        )
        assert updated.schedule.enabled is True
        assert updated.schedule.daily_time == "09:30"
        assert updated.schedule.as_of == date(2026, 11, 19)
        assert updated.schedule.updated_by == "planner"
        assert updated.next_run_at == datetime(2026, 12, 27, 1, 30, tzinfo=UTC)

        fetched = harness.service().get_replenishment_scan_schedule(
            role=Role.VIEWER, now=now
        )
        assert fetched.schedule.enabled is True
        assert fetched.schedule.as_of == date(2026, 11, 19)

        paused = harness.service().update_replenishment_scan_schedule(
            enabled=False,
            daily_time="09:30",
            as_of=None,
            role=Role.PLANNER,
            now=now,
        )
        assert paused.schedule.enabled is False
        assert paused.schedule.as_of is None
        assert paused.next_run_at is None
    finally:
        harness.close()


def test_run_scheduled_scan_skips_paused_or_running_and_uses_as_of(tmp_path: Path) -> None:
    """定时执行：暂停跳过不读 ERP；观察日取配置或回退默认；已有扫描运行时跳过。"""
    master = FakeMasterData()
    master.replenishment_items = [_ref(SKU)]
    harness = Harness(tmp_path, master=master)
    now = datetime(2026, 12, 27, 1, 0, tzinfo=UTC)
    try:
        assert harness.service().run_scheduled_scan() is None
        assert master.scan_context_calls == 0

        harness.service().update_replenishment_scan_schedule(
            enabled=True,
            daily_time="08:00",
            as_of=date(2026, 11, 19),
            role=Role.PLANNER,
            now=now,
        )
        scan = harness.service().run_scheduled_scan()
        assert scan is not None
        assert scan.trigger is ScanTrigger.SCHEDULE
        assert scan.triggered_by == "scheduler"
        assert scan.as_of == date(2026, 11, 19)
        assert scan.status is ReplenishmentScanStatus.COMPLETED

        harness.service().update_replenishment_scan_schedule(
            enabled=True,
            daily_time="08:00",
            as_of=None,
            role=Role.PLANNER,
            now=now,
        )
        fallback = harness.service().run_scheduled_scan()
        assert fallback is not None
        assert fallback.as_of == AS_OF

        harness.service().start_replenishment_scan(as_of=AS_OF, role=Role.PLANNER)
        before = len(harness.scan_repo().list_scans(limit=100))
        assert harness.service().run_scheduled_scan() is None
        assert len(harness.scan_repo().list_scans(limit=100)) == before

        harness.service().mark_interrupted_scans_failed()
        harness.service().update_replenishment_scan_schedule(
            enabled=False,
            daily_time="08:00",
            as_of=None,
            role=Role.PLANNER,
            now=now,
        )
        assert harness.service().run_scheduled_scan() is None
    finally:
        harness.close()
