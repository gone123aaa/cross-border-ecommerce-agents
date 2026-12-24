"""真实 ERP 写适配器（HTTP 骨架）：默认禁用，仅在 ERP_WRITE_ENABLED=true 时允许写操作。

说明：
- 写接口路径来自接口设计记录，未经真实 ERP 写验证；默认关闭以避免触碰共享 ERP；
- 只读方法直接复用 ErpReadAdapter；
- 写方法在未启用时立即抛出 ErpWriteDisabledError，不发起任何网络请求。
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import quote

import httpx

from contexts.supply_chain.domain.models import (
    ERPReceipt,
    PurchaseOrder,
    PurchaseOrderRequest,
)
from contexts.supply_chain.infrastructure.erp_read_adapter import (
    ErpError,
    ErpHttpClient,
    ErpReadAdapter,
)

PURCHASE_ORDERS_PATH = "/api/v1/purchase-orders"


class ErpWriteDisabledError(ErpError):
    """ERP 写开关未开启时拒绝写操作。"""


def _parse_receipt(payload: Any, *, default_po_no: str | None = None) -> ERPReceipt:
    """解析 ERP 写操作返回的 {code,data} 回执，映射为领域 ERPReceipt。"""
    data: Mapping[str, Any] = {}
    if isinstance(payload, Mapping):
        raw_data = payload.get("data")
        if isinstance(raw_data, Mapping):
            data = raw_data
        else:
            data = payload
    po_value = data.get("order_sn") or data.get("po_no") or default_po_no
    po_no = str(po_value).strip() if po_value else None
    raw_status = str(data.get("status") or data.get("status_text") or "").strip()
    low_status = raw_status.lower()
    if any(keyword in raw_status for keyword in ("拒绝", "驳回")) or "reject" in low_status:
        status = "rejected"
    elif not raw_status or raw_status in {"已确认", "已下单", "已完成", "已审核", "已通过"} or any(
        keyword in low_status for keyword in ("confirmed", "placed", "completed", "approved")
    ):
        status = "confirmed"
    else:
        status = low_status
    message = str(data.get("message") or "").strip()
    if not message and isinstance(payload, Mapping):
        top_message = str(payload.get("message") or "").strip()
        if top_message and top_message.lower() != "ok":
            message = top_message
    return ERPReceipt(po_no=po_no, status=status, message=message)


class ErpWriteAdapter:
    """真实 ERP 读写适配器：读委托 ErpReadAdapter，写受 ERP_WRITE_ENABLED 保护。"""

    def __init__(
        self,
        base_url: str,
        app_id: str,
        app_secret: str,
        *,
        write_enabled: bool = False,
        safety_days: int = 14,
        page_size: int = 100,
        timeout: float = 10.0,
        tls_verify: bool = True,
        client: httpx.Client | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._write_enabled = bool(write_enabled)
        self._http = ErpHttpClient(
            base_url,
            app_id,
            app_secret,
            client=client,
            clock=clock,
            page_size=page_size,
            timeout=timeout,
            tls_verify=tls_verify,
        )
        self._reads = ErpReadAdapter(
            base_url,
            app_id,
            app_secret,
            safety_days=safety_days,
            http=self._http,
        )

    def close(self) -> None:
        """关闭底层 HTTP 客户端。"""
        self._http.close()

    def _ensure_write_enabled(self) -> None:
        """写操作前检查开关；未开启直接拒绝，不触网。"""
        if not self._write_enabled:
            raise ErpWriteDisabledError("ERP write is disabled (ERP_WRITE_ENABLED=false)")

    def create_purchase_order(self, request: PurchaseOrderRequest) -> ERPReceipt:
        """创建 ERP 采购单；请求携带幂等键与明细行。"""
        self._ensure_write_enabled()
        body = {
            "custom_order_sn": request.idempotency_key,
            "supplier_id": request.supplier_id,
            "purchase_currency": request.currency,
            "currency": request.currency,
            "item_list": [
                {
                    "sku": request.sku,
                    "quantity": request.quantity,
                    "unit_price": str(request.unit_cost),
                }
            ],
        }
        payload = self._http.post_json(PURCHASE_ORDERS_PATH, body)
        return _parse_receipt(payload)

    def submit_purchase_order(self, po_no: str) -> ERPReceipt:
        """提交 ERP 采购单（POST /purchase-orders/{po_no}/submit）。"""
        self._ensure_write_enabled()
        path = f"{PURCHASE_ORDERS_PATH}/{quote(po_no, safe='')}/submit"
        payload = self._http.post_json(path, {})
        return _parse_receipt(payload, default_po_no=po_no)

    def place_purchase_order(self, po_no: str) -> ERPReceipt:
        """向 ERP 下单（POST /purchase-orders/{po_no}/place-order）。"""
        self._ensure_write_enabled()
        path = f"{PURCHASE_ORDERS_PATH}/{quote(po_no, safe='')}/place-order"
        payload = self._http.post_json(path, {})
        return _parse_receipt(payload, default_po_no=po_no)

    def get_purchase_order(self, po_no: str) -> PurchaseOrder | None:
        """回读 ERP 采购单（只读，不受写开关限制）。"""
        return self._reads.get_purchase_order(po_no)

    def list_purchase_orders(self, sku: str) -> list[PurchaseOrder]:
        """按 SKU 列出 ERP 采购单（只读，不受写开关限制）。"""
        return self._reads.list_purchase_orders(sku)
