"""本地 Fake/Stub ERP 写适配器：默认启用，不触网，模拟采购写与回读行为。

说明：
- 用于本地演示与 ACC-015 验收，不触碰共享真实 ERP；
- 幂等键保证同一请求只生成一次采购单号，重复调用返回相同回执；
- 支持注入本地供应商主数据集合与日期函数，便于测试复现。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from contexts.supply_chain.domain.models import (
    ApprovalRoute,
    ERPReceipt,
    PurchaseOrder,
    PurchaseOrderRequest,
    PurchaseOrderStatus,
)

DEFAULT_SUPPLIER_IDS = ("SUP-A", "SUP-B")


@dataclass(frozen=True)
class _StoredOrder:
    """Fake ERP 内部保存的采购单记录。"""

    po_no: str
    request: PurchaseOrderRequest
    order_date: date


def _fingerprint(request: PurchaseOrderRequest) -> tuple[object, ...]:
    """提取幂等校验所需的请求载荷指纹。"""
    return (
        request.sku,
        request.supplier_id,
        request.quantity,
        request.unit_cost,
        request.currency,
    )


class FakeErpWriteAdapter:
    """本地采购写 Stub：实现 ERPPort 全部读写方法，行为确定性可复现。"""

    def __init__(
        self,
        supplier_ids: Iterable[str] = DEFAULT_SUPPLIER_IDS,
        po_prefix: str = "PO-2026-",
        today: Callable[[], date] | None = None,
        supplier_resolver: Callable[[str], Iterable[str]] | None = None,
        existing_po_nos: Iterable[str] = (),
    ) -> None:
        """初始化本地 Fake 写适配器。

        Args:
            supplier_ids: 静态供应商主数据集合（默认 SUP-A/SUP-B）。
            po_prefix: 本地采购单号前缀。
            today: 下单日期函数（测试可注入固定日期）。
            supplier_resolver: 可选的按 SKU 查询供应商 ID 的解析器；用于对齐真实 ERP
                只读主数据，解析失败时拒绝写入而不是伪造成功。
            existing_po_nos: 本地库已存在的采购单号；用于重启后延续序号避免重复单号。
        """
        self._supplier_ids = frozenset(str(item) for item in supplier_ids)
        self._po_prefix = po_prefix
        self._today = today or date.today
        self._supplier_resolver = supplier_resolver
        self._used_po_nos = {str(item).strip() for item in existing_po_nos if str(item).strip()}
        max_sequence = 0
        for po_no in self._used_po_nos:
            if po_no.startswith(self._po_prefix):
                suffix = po_no[len(self._po_prefix):]
                if suffix.isdigit():
                    max_sequence = max(max_sequence, int(suffix))
        self._sequence = max_sequence
        self._orders: dict[str, _StoredOrder] = {}
        self._idempotency: dict[str, tuple[tuple[object, ...], ERPReceipt]] = {}
        self._submitted: set[str] = set()
        self._placed: set[str] = set()

    def reset_state(self) -> None:
        """复位本地内存状态：采购单序号、已用单号、幂等缓存与提交/下单记录全部清空。"""
        self._used_po_nos.clear()
        self._sequence = 0
        self._orders.clear()
        self._idempotency.clear()
        self._submitted.clear()
        self._placed.clear()

    def _rejected(self, message: str) -> ERPReceipt:
        """构造拒绝回执（无采购单号）。"""
        return ERPReceipt(po_no=None, status="rejected", message=message)

    def create_purchase_order(self, request: PurchaseOrderRequest) -> ERPReceipt:
        """幂等创建采购单并返回回执；校验供应商主数据、数量与单价。"""
        fingerprint = _fingerprint(request)
        existing = self._idempotency.get(request.idempotency_key)
        if existing is not None:
            stored_fingerprint, receipt = existing
            if stored_fingerprint == fingerprint:
                return receipt
            return self._rejected("idempotency key conflict with different payload")
        if request.supplier_id not in self._supplier_ids:
            # 静态主数据未命中时，按 SKU 向解析器（真实 ERP 只读）查询供应商主数据。
            if self._supplier_resolver is None:
                return self._rejected(f"supplier not in ERP master data: {request.supplier_id}")
            try:
                resolved = {
                    str(item) for item in self._supplier_resolver(request.sku)
                }
            except Exception:
                return self._rejected("supplier master lookup failed")
            if request.supplier_id not in resolved:
                return self._rejected(f"supplier not in ERP master data: {request.supplier_id}")
        if request.quantity <= 0:
            return self._rejected("quantity must be positive")
        if request.unit_cost < Decimal("0"):
            return self._rejected("unit_cost must not be negative")
        if not request.sku.strip():
            return self._rejected("sku is required")

        self._sequence += 1
        po_no = f"{self._po_prefix}{self._sequence:04d}"
        while po_no in self._used_po_nos:
            self._sequence += 1
            po_no = f"{self._po_prefix}{self._sequence:04d}"
        self._used_po_nos.add(po_no)
        receipt = ERPReceipt(po_no=po_no, status="confirmed", message="created")
        self._orders[po_no] = _StoredOrder(
            po_no=po_no,
            request=request,
            order_date=self._today(),
        )
        self._idempotency[request.idempotency_key] = (fingerprint, receipt)
        return receipt

    def submit_purchase_order(self, po_no: str) -> ERPReceipt:
        """提交采购单；未知单号拒绝，重复提交返回相同回执。"""
        if po_no not in self._orders:
            return self._rejected(f"purchase order not found: {po_no}")
        self._submitted.add(po_no)
        return ERPReceipt(po_no=po_no, status="confirmed", message="submitted")

    def place_purchase_order(self, po_no: str) -> ERPReceipt:
        """向 ERP 下单；未知单号拒绝，重复下单返回相同回执。"""
        if po_no not in self._orders:
            return self._rejected(f"purchase order not found: {po_no}")
        self._placed.add(po_no)
        return ERPReceipt(po_no=po_no, status="confirmed", message="placed")

    def _to_purchase_order(self, stored: _StoredOrder) -> PurchaseOrder:
        """将内部记录映射为领域 PurchaseOrder（写后状态为已确认）。"""
        request = stored.request
        return PurchaseOrder(
            po_id=stored.po_no,
            sku=request.sku,
            supplier_id=request.supplier_id,
            quantity=request.quantity,
            unit_cost=request.unit_cost,
            cargo_value=request.unit_cost * Decimal(request.quantity),
            currency=request.currency,
            approval_route=ApprovalRoute.AUTO,
            policy_version="v1",
            idempotency_key=request.idempotency_key,
            order_date=stored.order_date,
            status=PurchaseOrderStatus.CONFIRMED,
            po_no=stored.po_no,
        )

    def get_purchase_order(self, po_no: str) -> PurchaseOrder | None:
        """按采购单号回读本地 Fake 采购单。"""
        stored = self._orders.get(po_no)
        if stored is None:
            return None
        return self._to_purchase_order(stored)

    def list_purchase_orders(self, sku: str) -> list[PurchaseOrder]:
        """按 SKU 列出本地 Fake 采购单（保持创建顺序）。"""
        return [
            self._to_purchase_order(stored)
            for stored in self._orders.values()
            if stored.request.sku == sku
        ]
