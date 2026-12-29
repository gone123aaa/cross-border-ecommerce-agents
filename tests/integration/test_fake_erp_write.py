"""阶段 4.3：本地 Fake/Stub ERP 写适配器测试（不触网，覆盖 ACC-015 与 FR-028）。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from contexts.supply_chain.domain.models import (
    ERPReceipt,
    PurchaseOrderRequest,
    PurchaseOrderStatus,
    SupplierQuote,
)
from contexts.supply_chain.domain.ports import ERPPort
from contexts.supply_chain.infrastructure.fake_erp_write import FakeErpWriteAdapter
from contexts.supply_chain.interface.dependencies import SupplyChainContainer
from shared.infrastructure.config import Settings


def _request(**overrides) -> PurchaseOrderRequest:
    """构造主场景采购写请求，支持字段覆盖。"""
    values = {
        "sku": "TEE-RD-S",
        "supplier_id": "SUP-B",
        "quantity": 72,
        "unit_cost": Decimal("39"),
        "idempotency_key": "idem-acc015",
        "currency": "CNY",
    }
    values.update(overrides)
    return PurchaseOrderRequest(**values)


def test_fake_erp_write_conforms_to_erp_port():
    """Fake 写适配器满足 ERPPort 读写端口协议。"""
    assert isinstance(FakeErpWriteAdapter(), ERPPort)


def test_acc015_idempotent_create_returns_po_2026_0001():
    """ACC-015：首次写入返回 PO-2026-0001，同幂等键重复调用返回同一回执。"""
    adapter = FakeErpWriteAdapter()
    request = _request()

    first = adapter.create_purchase_order(request)
    repeated = adapter.create_purchase_order(request)
    next_order = adapter.create_purchase_order(
        _request(idempotency_key="idem-next", quantity=48)
    )

    assert first == ERPReceipt(po_no="PO-2026-0001", status="confirmed", message="created")
    assert repeated == first
    assert next_order.po_no == "PO-2026-0002"


def test_fake_erp_reset_state_restores_initial_sequence_and_caches():
    """reset_state 清空序号与内存缓存：重置后首单重新从 PO-2026-0001 开始。"""
    adapter = FakeErpWriteAdapter()
    first = adapter.create_purchase_order(_request())
    assert first.po_no == "PO-2026-0001"
    assert adapter.submit_purchase_order("PO-2026-0001").status == "confirmed"

    adapter.reset_state()

    assert adapter.list_purchase_orders("TEE-RD-S") == []
    assert adapter.submit_purchase_order("PO-2026-0001").status == "rejected"
    # 重置后幂等缓存清空，同幂等键可重新创建并复用序号
    recreated = adapter.create_purchase_order(_request())
    assert recreated.po_no == "PO-2026-0001"


def test_fake_erp_rejects_supplier_not_in_master_data():
    """供应商不在 ERP 主数据时拒绝，且不占用 PO 序号。"""
    adapter = FakeErpWriteAdapter()

    rejected = adapter.create_purchase_order(_request(supplier_id="SUP-X"))
    accepted = adapter.create_purchase_order(_request())

    assert rejected.status == "rejected"
    assert rejected.po_no is None
    assert "supplier" in rejected.message.lower()
    assert accepted.po_no == "PO-2026-0001"


@pytest.mark.parametrize("quantity", [0, -1, -72])
def test_fake_erp_rejects_non_positive_quantity(quantity):
    """采购数量 ≤0 时拒绝。"""
    adapter = FakeErpWriteAdapter()

    receipt = adapter.create_purchase_order(_request(quantity=quantity))

    assert receipt.status == "rejected"
    assert receipt.po_no is None


def test_fake_erp_rejects_negative_unit_cost():
    """单价为负时拒绝。"""
    adapter = FakeErpWriteAdapter()

    receipt = adapter.create_purchase_order(_request(unit_cost=Decimal("-1")))

    assert receipt.status == "rejected"
    assert receipt.po_no is None


def test_fake_erp_same_idempotency_key_with_different_payload_rejected():
    """同幂等键换了数量/载荷时拒绝，不改写已生成订单。"""
    adapter = FakeErpWriteAdapter()
    first = adapter.create_purchase_order(_request())

    conflict = adapter.create_purchase_order(_request(quantity=48))

    assert conflict.status == "rejected"
    assert conflict.po_no is None
    stored = adapter.get_purchase_order("PO-2026-0001")
    assert stored is not None and stored.quantity == 72
    assert adapter.create_purchase_order(_request()) == first


def test_fake_erp_submit_and_place_are_idempotent():
    """提交与下单成功返回 confirmed，重复下单返回同一回执；未知 PO 拒绝。"""
    adapter = FakeErpWriteAdapter()
    created = adapter.create_purchase_order(_request())
    assert created.po_no is not None

    submitted = adapter.submit_purchase_order(created.po_no)
    assert submitted.status == "confirmed"
    assert submitted.po_no == created.po_no
    assert adapter.submit_purchase_order(created.po_no) == submitted

    placed = adapter.place_purchase_order(created.po_no)
    assert placed.status == "confirmed"
    assert placed.po_no == created.po_no
    assert adapter.place_purchase_order(created.po_no) == placed

    unknown = adapter.place_purchase_order("PO-9999-9999")
    assert unknown.status == "rejected"
    assert unknown.po_no is None


def test_fake_erp_readback_orders_and_custom_supplier_master():
    """Fake 写后可回读采购单；支持注入本地供应商主数据。"""
    adapter = FakeErpWriteAdapter(supplier_ids=("SUP-LOCAL",), today=lambda: date(2026, 3, 31))
    created = adapter.create_purchase_order(
        _request(supplier_id="SUP-LOCAL", idempotency_key="idem-local")
    )
    assert created.po_no == "PO-2026-0001"

    order = adapter.get_purchase_order("PO-2026-0001")
    assert order is not None
    assert order.sku == "TEE-RD-S"
    assert order.supplier_id == "SUP-LOCAL"
    assert order.status is PurchaseOrderStatus.CONFIRMED
    assert order.cargo_value == Decimal("2808")
    assert order.order_date == date(2026, 3, 31)
    assert [item.po_no for item in adapter.list_purchase_orders("TEE-RD-S")] == [
        "PO-2026-0001"
    ]
    assert adapter.list_purchase_orders("OTHER") == []
    assert adapter.get_purchase_order("MISSING") is None


def test_fake_erp_accepts_real_supplier_from_resolver():
    """注入供应商解析器后，真实 ERP 供应商 ID 可按 SKU 通过主数据校验。"""
    seen_skus: list[str] = []

    def _resolver(sku: str) -> tuple[str, ...]:
        seen_skus.append(sku)
        return ("HLX-S01-20261114-SUP",)

    adapter = FakeErpWriteAdapter(supplier_resolver=_resolver)

    accepted = adapter.create_purchase_order(_request(supplier_id="HLX-S01-20261114-SUP"))

    assert accepted == ERPReceipt(po_no="PO-2026-0001", status="confirmed", message="created")
    assert seen_skus == ["TEE-RD-S"]


def test_fake_erp_rejects_supplier_absent_from_resolver_and_static():
    """解析器与静态主数据都不包含的供应商仍被拒绝，不占用 PO 序号。"""
    adapter = FakeErpWriteAdapter(supplier_resolver=lambda _sku: ("HLX-OTHER",))

    rejected = adapter.create_purchase_order(_request(supplier_id="HLX-UNKNOWN"))
    accepted = adapter.create_purchase_order(_request())

    assert rejected.status == "rejected"
    assert rejected.po_no is None
    assert "supplier" in rejected.message.lower()
    assert accepted.po_no == "PO-2026-0001"


def test_fake_erp_resolver_failure_rejects_without_consuming_sequence():
    """解析器失败时返回拒绝回执且不泄露内部异常细节，不占用 PO 序号。"""
    adapter = FakeErpWriteAdapter(
        supplier_resolver=lambda sku: (_ for _ in ()).throw(RuntimeError("erp down"))
    )

    rejected = adapter.create_purchase_order(_request(supplier_id="HLX-S01-20261114-SUP"))
    static_accepted = adapter.create_purchase_order(_request())

    assert rejected.status == "rejected"
    assert rejected.po_no is None
    assert rejected.message == "supplier master lookup failed"
    assert static_accepted.po_no == "PO-2026-0001"


class _MasterWithSuppliers:
    """测试用只读主数据桩：仅提供按 SKU 的供应商报价列表。"""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def list_suppliers(self, sku: str) -> list[SupplierQuote]:
        """返回给定 SKU 的供应商报价。"""
        self.calls.append(sku)
        if sku != "TEE-RD-S":
            return []
        return [
            SupplierQuote(
                supplier_id="HLX-S01-20261114-SUP",
                compliance="ok",
                unit_price=Decimal("39"),
                lead_time_days=10,
                quality_note=None,
                moq=24,
            )
        ]


def test_container_default_fake_erp_uses_master_supplier_lookup():
    """容器默认装配的 Fake 写适配器按只读主数据校验真实供应商，不触真实写接口。"""
    master = _MasterWithSuppliers()
    settings = Settings(
        _env_file=None,
        database_url="sqlite:///:memory:",
        jwt_secret="unit-test-jwt-secret",
    )
    container = SupplyChainContainer(settings, None, master_data=master)  # type: ignore[arg-type]

    _master, erp = container._resolve_adapters()
    receipt = erp.create_purchase_order(  # type: ignore[attr-defined]
        _request(supplier_id="HLX-S01-20261114-SUP")
    )

    assert isinstance(erp, FakeErpWriteAdapter)
    assert receipt.status == "confirmed"
    assert receipt.po_no == "PO-2026-0001"
    assert master.calls == ["TEE-RD-S"]


def test_container_keeps_injected_erp_override():
    """显式注入的 ERP 适配器不被容器替换。"""
    injected = FakeErpWriteAdapter(supplier_ids=("SUP-INJECTED",))
    settings = Settings(
        _env_file=None,
        database_url="sqlite:///:memory:",
        jwt_secret="unit-test-jwt-secret",
    )
    container = SupplyChainContainer(
        settings,
        None,  # type: ignore[arg-type]
        master_data=_MasterWithSuppliers(),
        erp=injected,
    )

    _master, erp = container._resolve_adapters()

    assert erp is injected


def test_fake_erp_skips_existing_po_numbers_after_restart():
    """Fake ERP 适配器按本地已有采购单号延续序号，避免重启后生成重复 PO 号。"""
    adapter = FakeErpWriteAdapter(existing_po_nos=["PO-2026-0001", "PO-2026-0003"])
    receipt = adapter.create_purchase_order(
        _request(idempotency_key="idem-after-restart")
    )
    assert receipt.status == "confirmed"
    assert receipt.po_no == "PO-2026-0004"
