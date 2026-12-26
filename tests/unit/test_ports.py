"""阶段 4.1 第 6 步：领域端口（Protocol）定义测试。"""

import inspect
from datetime import date
from decimal import Decimal

from contexts.supply_chain.domain.models import (
    ERPReceipt,
    InTransitItem,
    InventorySnapshot,
    PurchaseOrder,
    PurchaseOrderRequest,
    ReplenishmentRule,
    SupplierQuote,
)
from contexts.supply_chain.domain.ports import (
    ERPPort,
    InTransitRepository,
    InventoryRepository,
    ReplenishmentRecommendationRepository,
    RuleRepository,
    SalesRepository,
    SupplierRepository,
)

EXPECTED_METHODS = {
    SalesRepository: ["daily_avg"],
    InventoryRepository: ["get_inventory"],
    InTransitRepository: ["list_transfers"],
    RuleRepository: ["get_rule"],
    SupplierRepository: ["list_suppliers"],
    ReplenishmentRecommendationRepository: ["list_replenishment_items"],
    ERPPort: [
        "get_purchase_order",
        "list_purchase_orders",
        "create_purchase_order",
        "submit_purchase_order",
        "place_purchase_order",
    ],
}


def test_ports_are_protocols_with_expected_methods():
    """§4.1 只读端口与 §4.2 ERP 写端口均以 Protocol 暴露约定方法。"""
    for protocol, methods in EXPECTED_METHODS.items():
        assert getattr(protocol, "_is_protocol", False), protocol.__name__
        for method in methods:
            assert callable(getattr(protocol, method)), f"{protocol.__name__}.{method}"


def test_readonly_port_signatures():
    """只读端口方法签名与架构草案一致。"""
    assert list(inspect.signature(SalesRepository.daily_avg).parameters) == ["self", "sku", "as_of"]
    assert list(inspect.signature(InventoryRepository.get_inventory).parameters) == ["self", "sku"]
    assert list(inspect.signature(InTransitRepository.list_transfers).parameters) == [
        "self",
        "sku",
    ]
    assert list(inspect.signature(RuleRepository.get_rule).parameters) == ["self", "sku"]
    assert list(inspect.signature(SupplierRepository.list_suppliers).parameters) == ["self", "sku"]
    assert list(
        inspect.signature(
            ReplenishmentRecommendationRepository.list_replenishment_items
        ).parameters
    ) == [
        "self",
        "limit",
    ]


def test_erp_port_signatures():
    """ERP 端口读写方法签名与架构草案一致。"""
    assert list(inspect.signature(ERPPort.get_purchase_order).parameters) == ["self", "po_no"]
    assert list(inspect.signature(ERPPort.list_purchase_orders).parameters) == ["self", "sku"]
    assert list(inspect.signature(ERPPort.create_purchase_order).parameters) == ["self", "request"]
    assert list(inspect.signature(ERPPort.submit_purchase_order).parameters) == ["self", "po_no"]
    assert list(inspect.signature(ERPPort.place_purchase_order).parameters) == ["self", "po_no"]


class _FakeSales:
    """测试用内存实现：满足 SalesRepository 结构约定。"""

    def daily_avg(self, sku: str, as_of: date) -> Decimal | None:
        return Decimal("4")


class _FakeInventory:
    """测试用内存实现：满足 InventoryRepository 结构约定。"""

    def get_inventory(self, sku: str) -> InventorySnapshot:
        return InventorySnapshot(on_hand_available=15, fba_available=70)


class _FakeInTransit:
    """测试用内存实现：满足 InTransitRepository 结构约定。"""

    def list_transfers(self, sku: str) -> list[InTransitItem]:
        return []


class _FakeRule:
    """测试用内存实现：满足 RuleRepository 结构约定。"""

    def get_rule(self, sku: str) -> ReplenishmentRule:
        return ReplenishmentRule(
            lead_time_days=20,
            safety_days=14,
            moq=24,
            carton_qty=24,
            unit_cost=Decimal("39"),
        )


class _FakeSupplier:
    """测试用内存实现：满足 SupplierRepository 结构约定。"""

    def list_suppliers(self, sku: str) -> list[SupplierQuote]:
        return []


class _FakeReplenishmentSource:
    """测试用内存实现：满足 ReplenishmentRecommendationRepository 结构约定。"""

    def list_replenishment_items(self, limit: int | None = None) -> list:
        return []


class _FakeErp:
    """测试用内存实现：满足 ERPPort 结构约定。"""

    def get_purchase_order(self, po_no: str) -> PurchaseOrder | None:
        return None

    def list_purchase_orders(self, sku: str) -> list[PurchaseOrder]:
        return []

    def create_purchase_order(self, request: PurchaseOrderRequest) -> ERPReceipt:
        return ERPReceipt(po_no="PO-2026-0001", status="confirmed")

    def submit_purchase_order(self, po_no: str) -> ERPReceipt:
        return ERPReceipt(po_no=po_no, status="confirmed")

    def place_purchase_order(self, po_no: str) -> ERPReceipt:
        return ERPReceipt(po_no=po_no, status="confirmed")


def test_runtime_checkable_protocols_accept_conforming_fakes():
    """@runtime_checkable：结构匹配的假实现可被 isinstance 认可。"""
    assert isinstance(_FakeSales(), SalesRepository)
    assert isinstance(_FakeInventory(), InventoryRepository)
    assert isinstance(_FakeInTransit(), InTransitRepository)
    assert isinstance(_FakeRule(), RuleRepository)
    assert isinstance(_FakeSupplier(), SupplierRepository)
    assert isinstance(_FakeReplenishmentSource(), ReplenishmentRecommendationRepository)
    assert isinstance(_FakeErp(), ERPPort)


def test_non_conforming_object_rejected():
    """缺少端口方法的对象不满足协议。"""

    class _IncompleteErp:
        def get_purchase_order(self, po_no: str) -> PurchaseOrder | None:
            return None

    assert not isinstance(_IncompleteErp(), ERPPort)


def test_purchase_order_request_and_erp_receipt_defaults():
    """ERP 写请求与回执的数据结构默认值。"""
    request = PurchaseOrderRequest(
        sku="TEE-RD-S",
        supplier_id="SUP-B",
        quantity=240,
        unit_cost=Decimal("39"),
        idempotency_key="key-1",
    )
    assert request.currency == "CNY"

    receipt = ERPReceipt(po_no="PO-2026-0001", status="confirmed", message="ok")
    assert receipt.po_no == "PO-2026-0001"
    assert receipt.status == "confirmed"
    assert receipt.message == "ok"

    rejected = ERPReceipt(po_no=None, status="rejected", message="supplier not found")
    assert rejected.po_no is None
