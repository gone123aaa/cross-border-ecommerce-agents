"""阶段 4.3：真实 ERP 写适配器默认禁用保护与 HTTP 调用骨架离线测试。"""

from __future__ import annotations

from decimal import Decimal

import httpx
import pytest

from contexts.supply_chain.domain.models import ERPReceipt, PurchaseOrderRequest
from contexts.supply_chain.domain.ports import ERPPort
from contexts.supply_chain.infrastructure.erp_read_adapter import ErpResponseError
from contexts.supply_chain.infrastructure.erp_write_adapter import (
    ErpWriteAdapter,
    ErpWriteDisabledError,
)

BASE_URL = "https://erp.test"


class _DummyClient:
    """仅用于捕获 httpx.Client 构造参数的桩，不发起网络请求。"""

    def close(self) -> None:
        return None


def _request() -> PurchaseOrderRequest:
    """构造一次采购写请求。"""
    return PurchaseOrderRequest(
        sku="TEE-RD-S",
        supplier_id="SUP-B",
        quantity=72,
        unit_cost=Decimal("39"),
        idempotency_key="idem-1",
    )


def _server(routes):
    """构造离线桩：token 请求与业务路由，并记录请求。"""
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = request.content.decode("utf-8") if request.content else ""
        calls.append(
            {
                "method": request.method,
                "path": request.url.path,
                "headers": dict(request.headers),
                "body": body,
            }
        )
        if request.url.path == "/api/auth-server/oauth/access-token":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {"access_token": "tok-1", "expires_in": 7200},
                },
            )
        assert request.headers.get("Authorization") == "Bearer tok-1"
        route = routes.get((request.method, request.url.path))
        if route is None:
            return httpx.Response(404, json={"code": 404, "message": "not found"})
        return route(request)

    return handler, calls


def test_erp_write_adapter_is_disabled_by_default_and_never_touches_network():
    """默认 ERP_WRITE_ENABLED=false：写方法直接拒绝且不发起任何 HTTP 请求。"""
    handler, calls = _server({})
    adapter = ErpWriteAdapter(
        BASE_URL,
        "admin",
        "secret",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert isinstance(adapter, ERPPort)

    with pytest.raises(ErpWriteDisabledError):
        adapter.create_purchase_order(_request())
    with pytest.raises(ErpWriteDisabledError):
        adapter.submit_purchase_order("PO-2026-0001")
    with pytest.raises(ErpWriteDisabledError):
        adapter.place_purchase_order("PO-2026-0001")
    assert calls == []


def test_erp_write_adapter_enabled_create_posts_and_parses_receipt():
    """显式开启后 create 以 POST 发送幂等键与明细，并解析 ERP 回执。"""

    def create_route(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer tok-1"
        assert '"custom_order_sn":"idem-1"' in request.content.decode("utf-8")
        assert '"sku":"TEE-RD-S"' in request.content.decode("utf-8")
        assert '"quantity":72' in request.content.decode("utf-8")
        return httpx.Response(
            200,
            json={
                "code": 0,
                "message": "ok",
                "data": {
                    "order_sn": "PO-2026-0001",
                    "status": "confirmed",
                    "message": "created",
                },
            },
        )

    handler, calls = _server({("POST", "/api/v1/purchase-orders"): create_route})
    adapter = ErpWriteAdapter(
        BASE_URL,
        "admin",
        "secret",
        write_enabled=True,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    receipt = adapter.create_purchase_order(_request())

    assert receipt == ERPReceipt(po_no="PO-2026-0001", status="confirmed", message="created")
    assert any(
        call["method"] == "POST" and call["path"] == "/api/v1/purchase-orders"
        for call in calls
    )


def test_erp_write_adapter_enabled_submit_and_place_paths():
    """显式开启后 submit/place 调用对应 POST 路径并返回回执。"""

    def ok_route(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"code": 0, "data": {"order_sn": "PO-2026-0001", "status": "confirmed"}},
        )

    handler, calls = _server(
        {
            ("POST", "/api/v1/purchase-orders/PO-2026-0001/submit"): ok_route,
            ("POST", "/api/v1/purchase-orders/PO-2026-0001/place-order"): ok_route,
        }
    )
    adapter = ErpWriteAdapter(
        BASE_URL,
        "admin",
        "secret",
        write_enabled=True,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )

    submitted = adapter.submit_purchase_order("PO-2026-0001")
    placed = adapter.place_purchase_order("PO-2026-0001")

    assert submitted.status == "confirmed"
    assert placed.status == "confirmed"
    paths = [call["path"] for call in calls]
    assert "/api/v1/purchase-orders/PO-2026-0001/submit" in paths
    assert "/api/v1/purchase-orders/PO-2026-0001/place-order" in paths


def test_erp_write_adapter_passes_tls_verify(monkeypatch):
    """写适配器的 tls_verify 参数透传到内部 HTTP 客户端构造。"""
    captured: list[dict] = []

    def fake_client(*args, **kwargs):
        captured.append(kwargs)
        return _DummyClient()

    monkeypatch.setattr(httpx, "Client", fake_client)

    adapter = ErpWriteAdapter(BASE_URL, "admin", "secret", tls_verify=False)
    adapter.close()

    assert captured[0]["verify"] is False


def test_erp_write_adapter_maps_rejected_payload_and_http_error():
    """ERP 业务拒绝映射为 rejected 回执；HTTP 错误抛出响应异常。"""

    def reject_route(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {"status": "rejected", "message": "supplier not found"},
            },
        )

    def error_route(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"code": 500, "message": "boom"})

    handler, _calls = _server({("POST", "/api/v1/purchase-orders"): reject_route})
    adapter = ErpWriteAdapter(
        BASE_URL,
        "admin",
        "secret",
        write_enabled=True,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    receipt = adapter.create_purchase_order(_request())
    assert receipt.status == "rejected"
    assert receipt.message == "supplier not found"

    error_handler, _calls = _server(
        {("POST", "/api/v1/purchase-orders/PO-1/submit"): error_route}
    )
    error_adapter = ErpWriteAdapter(
        BASE_URL,
        "admin",
        "secret",
        write_enabled=True,
        client=httpx.Client(transport=httpx.MockTransport(error_handler)),
    )
    with pytest.raises(ErpResponseError):
        error_adapter.submit_purchase_order("PO-1")
