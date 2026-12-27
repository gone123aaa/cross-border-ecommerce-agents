"""阶段 4.3：ERP 只读适配器离线测试（HTTP 桩，不触真实网络与真实 ERP）。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import httpx
import pytest

from contexts.supply_chain.domain.models import (
    InTransitItem,
    InventorySnapshot,
    PurchaseOrderStatus,
    ReplenishmentRule,
)
from contexts.supply_chain.domain.rules import effective_in_transit, filter_compliant_suppliers
from contexts.supply_chain.infrastructure.erp_read_adapter import (
    ErpConfigurationError,
    ErpHttpClient,
    ErpReadAdapter,
    ErpResponseError,
)

BASE_URL = "https://erp.test"


class _DummyClient:
    """仅用于捕获 httpx.Client 构造参数的桩，不发起网络请求。"""

    def close(self) -> None:
        return None


def test_http_client_tls_verify_defaults_true_and_can_disable(monkeypatch):
    """未显式传入 tls_verify 时校验证书；传入 False 时透传 verify=False。"""
    captured: list[dict] = []

    def fake_client(*args, **kwargs):
        captured.append(kwargs)
        return _DummyClient()

    monkeypatch.setattr(httpx, "Client", fake_client)

    default_http = ErpHttpClient(BASE_URL, "admin", "secret")
    disabled_http = ErpHttpClient(BASE_URL, "admin", "secret", tls_verify=False)
    adapter = ErpReadAdapter(BASE_URL, "admin", "secret", tls_verify=False)
    default_http.close()
    disabled_http.close()
    adapter.close()

    assert captured[0]["verify"] is True
    assert captured[1]["verify"] is False
    assert captured[2]["verify"] is False


def _make_server(routes, *, expires_in=7200):
    """构造离线 ERP 桩：处理 token 与业务路由并记录全部请求。"""
    calls: list[dict] = []
    token_calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = request.content.decode("utf-8") if request.content else ""
        record = {
            "method": request.method,
            "path": request.url.path,
            "params": dict(request.url.params),
            "headers": dict(request.headers),
            "body": body,
        }
        calls.append(record)
        if request.url.path == "/api/auth-server/oauth/access-token":
            token_calls.append(record)
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "message": "ok",
                    "data": {
                        "access_token": f"tok-{len(token_calls)}",
                        "expires_in": expires_in,
                        "token_type": "Bearer",
                    },
                },
            )
        expected_token = f"tok-{len(token_calls)}"
        assert request.headers.get("Authorization") == f"Bearer {expected_token}"
        route = routes.get(request.url.path)
        if route is None:
            return httpx.Response(404, json={"code": 404, "message": "not found"})
        return route(request)

    return handler, calls, token_calls


def _adapter(handler, **kwargs) -> ErpReadAdapter:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return ErpReadAdapter(
        BASE_URL,
        "admin",
        "test-secret",
        client=client,
        **kwargs,
    )


def _paginated(items):
    """按 limit/offset 返回内存列表，模拟 ERP 通用分页。"""

    def route(request: httpx.Request) -> httpx.Response:
        limit = int(request.url.params.get("limit", "20"))
        offset = int(request.url.params.get("offset", "0"))
        return httpx.Response(
            200,
            json={
                "items": items[offset : offset + limit],
                "total": len(items),
                "limit": limit,
                "offset": offset,
            },
        )

    return route


def test_auth_token_cached_and_sent_as_bearer():
    """token 只获取一次并缓存，后续请求携带 Bearer。"""
    routes = {
        "/api/v1/inventory": _paginated([]),
        "/api/v1/stock/balances": _paginated([]),
    }
    handler, calls, token_calls = _make_server(routes)
    adapter = _adapter(handler)

    adapter.get_inventory("TEE-RD-S")
    adapter.get_inventory("TEE-RD-S")

    assert len(token_calls) == 1
    assert '"appId":"admin"' in token_calls[0]["body"]
    assert '"appSecret":"test-secret"' in token_calls[0]["body"]
    business_calls = [
        call for call in calls if call["path"] != "/api/auth-server/oauth/access-token"
    ]
    assert len(business_calls) == 6
    assert all(call["headers"]["authorization"] == "Bearer tok-1" for call in business_calls)


def test_token_refreshes_after_expiry():
    """超过有效期（扣除刷新余量）后重新获取 token。"""
    now = [0.0]
    routes = {
        "/api/v1/inventory": _paginated([]),
        "/api/v1/stock/balances": _paginated([]),
    }
    handler, _calls, token_calls = _make_server(routes)
    adapter = _adapter(handler, clock=lambda: now[0])

    adapter.get_inventory("TEE-RD-S")
    now[0] = 7139.0
    adapter.get_inventory("TEE-RD-S")
    assert len(token_calls) == 1

    now[0] = 7140.0
    adapter.get_inventory("TEE-RD-S")
    assert len(token_calls) == 2


def test_missing_credentials_rejected_without_network():
    """缺少 ERP 凭据时在发起请求前报配置错误。"""
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"items": []})

    adapter = ErpReadAdapter(
        BASE_URL,
        "",
        "",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    with pytest.raises(ErpConfigurationError):
        adapter.get_inventory("TEE-RD-S")
    assert calls == []


def test_inventory_maps_available_reserved_unavailable_and_paginates():
    """库存按 scope 取 available 回退 quantity；reserved 两 scope 求和；不可用取 balances。"""
    local_rows = [
        {"sku": "TEE-RD-S", "quantity": 20, "available": 15},
        {"sku": "TEE-RD-S", "quantity": 10},
        {"sku": "OTHER", "quantity": 99, "available": 99},
    ]
    fba_rows = [{"sku": "TEE-RD-S", "quantity": 80, "available": 70}]
    balance_rows = [
        {"sku": "TEE-RD-S", "defective": 4, "unavailable_other": 110},
        {"sku": "OTHER", "defective": 999, "unavailable_other": 1},
    ]
    routes = {
        "/api/v1/inventory": lambda request: _paginated(
            local_rows if request.url.params.get("inventory_scope") == "local" else fba_rows
        )(request),
        "/api/v1/stock/balances": _paginated(balance_rows),
    }
    handler, calls, _token_calls = _make_server(routes)
    adapter = _adapter(handler, page_size=2)

    snapshot = adapter.get_inventory("TEE-RD-S")

    assert snapshot == InventorySnapshot(
        on_hand_available=25, fba_available=70, reserved=15, unavailable=114
    )
    offsets = [
        call["params"].get("offset", "0")
        for call in calls
        if call["path"] == "/api/v1/inventory"
    ]
    assert offsets == ["0", "2", "0"]
    balance_calls = [call for call in calls if call["path"] == "/api/v1/stock/balances"]
    assert "sku" not in balance_calls[0]["params"]


def test_sales_daily_avg_aggregates_30d_window_excluding_cancelled_and_other_skus():
    """销量窗口 30 天（含观察日），仅累计目标 SKU 的非取消订单。"""
    orders = [
        {
            "order_sn": "O1",
            "order_time": "2026-03-30T10:00:00",
            "status_text": "已完成",
            "item_list": [{"sku": "TEE-RD-S", "quantity": 48}],
        },
        {
            "order_sn": "O2",
            "order_time": "2026-03-01T08:00:00",
            "status_text": "已取消",
            "item_list": [{"sku": "TEE-RD-S", "quantity": 100}],
        },
        {
            "order_sn": "O3",
            "order_time": "2026-03-15T08:00:00",
            "status": "completed",
            "item_list": [
                {"sku": "OTHER", "quantity": 50},
                {"sku": "TEE-RD-S", "quantity": 72},
            ],
        },
        {
            "order_sn": "O4",
            "order_time": "2026-02-28T08:00:00",
            "status_text": "已完成",
            "item_list": [{"sku": "TEE-RD-S", "quantity": 200}],
        },
        {
            "order_sn": "O5",
            "order_time": "2026-03-20T08:00:00",
            "status": "cancelled",
            "item_list": [{"sku": "TEE-RD-S", "quantity": 999}],
        },
    ]
    routes = {"/api/v1/sales-orders": _paginated(orders)}
    handler, calls, _token_calls = _make_server(routes)
    adapter = _adapter(handler)

    daily = adapter.daily_avg("TEE-RD-S", date(2026, 3, 31))

    assert daily == Decimal("4")
    sales_call = next(call for call in calls if call["path"] == "/api/v1/sales-orders")
    assert sales_call["params"]["q"] == "TEE-RD-S"
    assert sales_call["params"]["date_from"] == "2026-03-02"
    assert sales_call["params"]["date_to"] == "2026-03-31"


def test_sales_daily_avg_returns_none_without_matching_sales():
    """窗口内无目标 SKU 有效销量时返回 None（触发 missing_sales）。"""
    orders = [
        {
            "order_sn": "O1",
            "order_time": "2026-03-30T10:00:00",
            "status_text": "已完成",
            "item_list": [{"sku": "OTHER", "quantity": 10}],
        }
    ]
    routes = {"/api/v1/sales-orders": _paginated(orders)}
    handler, _calls, _token_calls = _make_server(routes)
    adapter = _adapter(handler)

    assert adapter.daily_avg("TEE-RD-S", date(2026, 3, 31)) is None


def test_transfers_map_matching_sku_with_shipment_eta_and_status_normalization():
    """调拨在途关联货件 ETA、按明细匹配 SKU，并归一状态供领域规则抵扣。"""
    transfers = [
        {
            "order_sn": "SHIP-1",
            "state": "在途",
            "item_list": [
                {"sku": "TEE-RD-S", "quantity": 30, "in_transit_quantity": 24},
                {"sku": "OTHER", "quantity": 5},
            ],
        },
        {
            "order_sn": "SHIP-2",
            "state": "confirmed",
            "sku": "TEE-RD-S",
            "quantity": 12,
            "in_transit_quantity": 12,
        },
        {
            "order_sn": "SHIP-3",
            "state": "已接收",
            "item_list": [{"sku": "TEE-RD-S", "quantity": 9}],
        },
        {
            "order_sn": "SHIP-4",
            "state": "在途",
            "item_list": [{"sku": "OTHER", "quantity": 7}],
        },
    ]
    shipments = [
        {"shipment_id": "SHIP-1", "expected_arrival_date": "2026-04-10"},
        {"shipment_id": "SHIP-2", "expected_arrival_date": "2026-04-12"},
    ]
    routes = {
        "/api/v1/stock/transfers": _paginated(transfers),
        "/api/v1/shipments": _paginated(shipments),
    }
    handler, _calls, _token_calls = _make_server(routes)
    adapter = _adapter(handler)

    items = adapter.list_transfers("TEE-RD-S")

    assert items == [
        InTransitItem("SHIP-1", "confirmed", date(2026, 4, 10), 24),
        InTransitItem("SHIP-2", "confirmed", date(2026, 4, 12), 12),
        InTransitItem("SHIP-3", "received", date.max, 9),
    ]
    assert effective_in_transit(items, date(2026, 4, 20)) == 36


def test_rule_reads_products_and_replenishment_safety_days():
    """补货规则：交期/MOQ/箱规/成本取 products，安全天数优先取 replenishment。"""
    products = [
        {
            "sku": "OTHER",
            "procurement_lead_days": 5,
            "moq": 1,
            "default_carton_qty": 1,
            "cost": "1",
        },
        {
            "sku": "TEE-RD-S",
            "procurement_lead_days": 20,
            "moq": 24,
            "default_carton_qty": 24,
            "cost": 39,
        },
    ]
    replenishment = [{"sku": "TEE-RD-S", "safety_days": 14}]
    routes = {
        "/api/v1/products": _paginated(products),
        "/api/v1/replenishment": _paginated(replenishment),
    }
    handler, calls, _token_calls = _make_server(routes)
    adapter = _adapter(handler)

    rule = adapter.get_rule("TEE-RD-S")

    assert rule == ReplenishmentRule(
        lead_time_days=20,
        safety_days=14,
        moq=24,
        carton_qty=24,
        unit_cost=Decimal("39"),
    )
    product_call = next(call for call in calls if call["path"] == "/api/v1/products")
    assert product_call["params"]["sku"] == "TEE-RD-S"


def test_rule_falls_back_to_configured_safety_days():
    """replenishment 无匹配安全天数时回退配置项。"""
    products = [
        {
            "sku": "TEE-RD-S",
            "procurement_lead_days": 20,
            "moq": 24,
            "default_carton_qty": 24,
            "cost": "39",
        }
    ]
    routes = {
        "/api/v1/products": _paginated(products),
        "/api/v1/replenishment": _paginated([{"sku": "OTHER", "safety_days": 3}]),
    }
    handler, _calls, _token_calls = _make_server(routes)
    adapter = _adapter(handler, safety_days=21)

    assert adapter.get_rule("TEE-RD-S").safety_days == 21


def test_rule_missing_product_raises():
    """产品主数据缺失时报错，不编造规则。"""
    routes = {
        "/api/v1/products": _paginated([]),
        "/api/v1/replenishment": _paginated([]),
    }
    handler, _calls, _token_calls = _make_server(routes)
    adapter = _adapter(handler)

    with pytest.raises(ErpResponseError):
        adapter.get_rule("TEE-RD-S")


def test_list_replenishment_items_filters_positive_dedups_and_honors_limit():
    """补货参考清单：仅取 suggested_qty > 0 的条目，解析销量/紧急度/状态并去重、limit 截断。"""
    rows = [
        {
            "sku": "SKU-A",
            "suggested_qty": 5,
            "daily_sales": "2.5",
            "urgency": "高",
            "status_text": "待处理",
            "suggested_purchase_date": "2026-01-31",
        },
        {"sku": "SKU-ZERO", "suggested_qty": 0, "status_text": "待处理"},
        {"sku": "SKU-STR", "suggested_qty": "3", "status_text": "待处理"},
        {"sku": "  ", "suggested_qty": 2, "status_text": "待处理"},
        {"sku": "SKU-A", "suggested_qty": 4, "status_text": "待处理"},
        {"sku": "SKU-BAD", "suggested_qty": "abc", "status_text": "待处理"},
        {"sku": "SKU-C", "suggested_qty": 1, "daily_sales": "bad", "status_text": "待处理"},
    ]
    routes = {"/api/v1/replenishment": _paginated(rows)}
    handler, calls, _token_calls = _make_server(routes)
    adapter = _adapter(handler, page_size=2)

    items = adapter.list_replenishment_items()
    assert [item.sku for item in items] == ["SKU-A", "SKU-STR", "SKU-C"]
    assert items[0].suggested_qty == Decimal("5")
    assert items[0].daily_sales == Decimal("2.5")
    assert items[0].urgency == "高"
    assert items[0].status_text == "待处理"
    assert items[0].suggested_purchase_date == date(2026, 1, 31)
    assert items[1].daily_sales is None
    assert items[1].suggested_purchase_date is None
    assert items[2].daily_sales is None
    replenishment_calls = [
        call for call in calls if call["path"] == "/api/v1/replenishment"
    ]
    assert len(replenishment_calls) == 4
    assert all("sku" not in call["params"] for call in replenishment_calls)

    handler2, calls2, _token_calls2 = _make_server(routes)
    adapter2 = _adapter(handler2, page_size=2)
    assert [item.sku for item in adapter2.list_replenishment_items(limit=2)] == [
        "SKU-A",
        "SKU-STR",
    ]
    replenishment_calls2 = [
        call for call in calls2 if call["path"] == "/api/v1/replenishment"
    ]
    assert len(replenishment_calls2) == 2


def test_suppliers_selects_latest_enabled_quote_and_compliance():
    """报价取每个供应商最新 enabled 版本；供应商停用标记为非 ok 合规状态。"""
    quotes = [
        {
            "sku": "TEE-RD-S",
            "supplier_code": "SUP-A",
            "version": 1,
            "enabled": True,
            "unit_price": "38.00",
            "lead_days": 25,
            "minimum_quantity": 24,
            "status": "effective",
        },
        {
            "sku": "TEE-RD-S",
            "supplier_code": "SUP-A",
            "version": 2,
            "enabled": True,
            "unit_price": "36.50",
            "lead_days": 22,
            "minimum_quantity": 24,
            "status": "effective",
        },
        {
            "sku": "TEE-RD-S",
            "supplier_code": "SUP-A",
            "version": 3,
            "enabled": False,
            "unit_price": "30.00",
            "lead_days": 18,
            "minimum_quantity": 24,
            "status": "effective",
        },
        {
            "sku": "TEE-RD-S",
            "supplier_code": "SUP-B",
            "version": 1,
            "enabled": True,
            "unit_price": "39.00",
            "lead_days": 20,
            "minimum_quantity": 24,
            "status": "effective",
        },
        {
            "sku": "TEE-RD-S",
            "supplier_code": "SUP-C",
            "version": 1,
            "enabled": True,
            "unit_price": "35.00",
            "lead_days": 20,
            "minimum_quantity": 24,
            "status": "effective",
        },
        {
            "sku": "OTHER",
            "supplier_code": "SUP-A",
            "version": 9,
            "enabled": True,
            "unit_price": "1.00",
            "lead_days": 1,
            "minimum_quantity": 1,
            "status": "effective",
        },
    ]
    suppliers = [
        {"supplier_code": "SUP-A", "name": "A", "status_text": "正常"},
        {"supplier_code": "SUP-B", "name": "B", "status_text": "合作中"},
        {"supplier_code": "SUP-C", "name": "C", "status_text": "停用"},
    ]
    routes = {
        "/api/v1/supplier-quotes": _paginated(quotes),
        "/api/v1/suppliers": _paginated(suppliers),
    }
    handler, calls, _token_calls = _make_server(routes)
    adapter = _adapter(handler)

    result = adapter.list_suppliers("TEE-RD-S")

    by_id = {quote.supplier_id: quote for quote in result}
    assert set(by_id) == {"SUP-A", "SUP-B", "SUP-C"}
    assert by_id["SUP-A"].unit_price == Decimal("36.50")
    assert by_id["SUP-A"].lead_time_days == 22
    assert by_id["SUP-A"].moq == 24
    assert by_id["SUP-A"].compliance == "ok"
    assert by_id["SUP-B"].compliance == "ok"
    assert by_id["SUP-B"].quality_note is None
    assert by_id["SUP-C"].compliance != "ok"
    assert [quote.supplier_id for quote in filter_compliant_suppliers(result)] == [
        "SUP-A",
        "SUP-B",
    ]
    quote_call = next(call for call in calls if call["path"] == "/api/v1/supplier-quotes")
    assert quote_call["params"]["sku"] == "TEE-RD-S"


def test_default_page_size_stays_within_supplier_quotes_limit():
    """真实 ERP 报价接口 limit 上限为 100，默认分页大小不得越界触发 400。"""
    quotes = [
        {
            "sku": "TEE-RD-S",
            "supplier_code": "SUP-A",
            "version": 1,
            "enabled": True,
            "unit_price": "36.50",
            "lead_days": 22,
            "minimum_quantity": 24,
            "status": "effective",
        }
    ]
    suppliers = [{"supplier_code": "SUP-A", "name": "A", "status_text": "正常"}]

    def limited_quotes_route(request: httpx.Request) -> httpx.Response:
        limit = int(request.url.params.get("limit", "20"))
        if limit > 100:
            return httpx.Response(400, json={"code": 400, "message": "分页参数越界"})
        return _paginated(quotes)(request)

    routes = {
        "/api/v1/supplier-quotes": limited_quotes_route,
        "/api/v1/suppliers": _paginated(suppliers),
    }
    handler, calls, _token_calls = _make_server(routes)
    adapter = _adapter(handler)

    result = adapter.list_suppliers("TEE-RD-S")

    assert [quote.supplier_id for quote in result] == ["SUP-A"]
    business_calls = [
        call for call in calls if call["path"] != "/api/auth-server/oauth/access-token"
    ]
    assert all(int(call["params"]["limit"]) <= 100 for call in business_calls)


def test_purchase_order_readback_and_list_mapping():
    """ERP 采购单回读映射为领域 PurchaseOrder，并支持按 SKU 精确筛选。"""
    rows = [
        {
            "id": 101,
            "order_sn": "PO-2026-0001",
            "custom_order_sn": "idem-1",
            "supplier_id": 7,
            "supplier_name": "SUP-B",
            "status_text": "待提交",
            "order_time": "2026-03-31 09:00:00",
            "purchase_currency": "CNY",
            "amount": 2808,
            "planned_arrival": "2026-04-20",
            "item_list": [{"sku": "TEE-RD-S", "quantity": 72, "unit_price": "39"}],
        },
        {
            "id": 102,
            "order_sn": "PO-2026-0002",
            "custom_order_sn": "idem-2",
            "supplier_id": 7,
            "status_text": "已确认",
            "order_time": "2026-03-31 10:00:00",
            "purchase_currency": "CNY",
            "amount": 390,
            "item_list": [{"sku": "OTHER", "quantity": 10, "unit_price": "39"}],
        },
    ]
    routes = {"/api/v1/purchase-orders": _paginated(rows)}
    handler, calls, _token_calls = _make_server(routes)
    adapter = _adapter(handler)

    order = adapter.get_purchase_order("PO-2026-0001")

    assert order is not None
    assert order.po_id == "101"
    assert order.po_no == "PO-2026-0001"
    assert order.sku == "TEE-RD-S"
    assert order.supplier_id == "7"
    assert order.quantity == 72
    assert order.unit_cost == Decimal("39")
    assert order.cargo_value == Decimal("2808")
    assert order.currency == "CNY"
    assert order.status is PurchaseOrderStatus.PENDING_APPROVAL
    assert order.idempotency_key == "idem-1"
    assert order.order_date == date(2026, 3, 31)
    assert order.eta == date(2026, 4, 20)
    assert adapter.get_purchase_order("MISSING") is None

    listed = adapter.list_purchase_orders("TEE-RD-S")
    assert [item.po_no for item in listed] == ["PO-2026-0001"]
    list_call = [call for call in calls if call["path"] == "/api/v1/purchase-orders"][-1]
    assert list_call["params"]["q"] == "TEE-RD-S"


def test_purchase_order_status_mapping_confirmed_and_rejected():
    """ERP 状态文本映射为领域采购单状态 confirmed/rejected。"""
    rows = [
        {
            "id": 1,
            "order_sn": "PO-C",
            "supplier_id": 7,
            "status_text": "已确认",
            "order_time": "2026-03-31",
            "purchase_currency": "CNY",
            "amount": 100,
            "item_list": [{"sku": "TEE-RD-S", "quantity": 1}],
        },
        {
            "id": 2,
            "order_sn": "PO-R",
            "supplier_id": 7,
            "status_text": "已拒绝",
            "order_time": "2026-03-31",
            "purchase_currency": "CNY",
            "amount": 100,
            "item_list": [{"sku": "TEE-RD-S", "quantity": 1}],
        },
    ]
    routes = {"/api/v1/purchase-orders": _paginated(rows)}
    handler, _calls, _token_calls = _make_server(routes)
    adapter = _adapter(handler)

    confirmed = adapter.get_purchase_order("PO-C")
    rejected = adapter.get_purchase_order("PO-R")

    assert confirmed is not None and confirmed.status is PurchaseOrderStatus.CONFIRMED
    assert rejected is not None and rejected.status is PurchaseOrderStatus.REJECTED


def test_http_error_does_not_leak_credentials_or_token():
    """HTTP 失败抛出适配器异常，消息不包含凭据与 token。"""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/auth-server/oauth/access-token":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "message": "ok",
                    "data": {"access_token": "tok-secret", "expires_in": 7200},
                },
            )
        return httpx.Response(500, json={"code": 500, "message": "boom"})

    adapter = ErpReadAdapter(
        BASE_URL,
        "admin",
        "super-secret-password",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    with pytest.raises(ErpResponseError) as excinfo:
        adapter.get_rule("TEE-RD-S")
    message = str(excinfo.value)
    assert "super-secret-password" not in message
    assert "tok-secret" not in message


def test_list_replenishment_items_parses_safety_days():
    """补货参考条目解析 safety_days；缺失或非法时保持 None。"""
    rows = [
        {"sku": "SKU-A", "suggested_qty": 5, "safety_days": 14},
        {"sku": "SKU-B", "suggested_qty": 3, "safety_days": "bad"},
        {"sku": "SKU-C", "suggested_qty": 2},
    ]
    routes = {"/api/v1/replenishment": _paginated(rows)}
    handler, _calls, _token_calls = _make_server(routes)
    adapter = _adapter(handler)

    items = adapter.list_replenishment_items()

    assert [item.safety_days for item in items] == [14, None, None]


def test_load_scan_context_preloads_all_master_data_once():
    """批量扫描预读：每个接口整表分页读取一次，按 SKU 组装规则/库存/在途/供应商。"""
    replenishment = [
        {
            "sku": "SKU-A",
            "suggested_qty": 5,
            "safety_days": 14,
            "daily_sales": "2.5",
            "urgency": "高",
            "status_text": "待处理",
            "suggested_purchase_date": "2026-01-31",
        },
        {"sku": "SKU-ZERO", "suggested_qty": 0, "safety_days": 7},
        {"sku": "SKU-B", "suggested_qty": "3", "status_text": "待采购"},
        {"sku": "SKU-A", "suggested_qty": 4, "safety_days": 14},
    ]
    products = [
        {
            "sku": "SKU-A",
            "procurement_lead_days": 20,
            "moq": 24,
            "default_carton_qty": 24,
            "cost": 39,
        },
        {
            "sku": "SKU-B",
            "procurement_lead_days": 10,
            "moq": 1,
            "default_carton_qty": 1,
            "cost": "2",
        },
        {
            "sku": "SKU-ZERO",
            "procurement_lead_days": 30,
            "moq": 2,
            "default_carton_qty": 2,
            "cost": "5",
        },
        {
            "sku": "SKU-INVALID",
            "procurement_lead_days": "bad",
            "moq": 1,
            "default_carton_qty": 1,
            "cost": 1,
        },
    ]
    # 真实 ERP 库存行不携带 inventory_scope 字段，范围由请求参数决定。
    local_inventory = [
        {"sku": "SKU-A", "quantity": 20, "available": 15},
        {"sku": "SKU-A", "quantity": 10},
        {"sku": "SKU-B", "quantity": 5, "available": 5},
    ]
    fba_inventory = [{"sku": "SKU-A", "quantity": 80, "available": 70}]

    def inventory_route(request: httpx.Request) -> httpx.Response:
        scope = request.url.params.get("inventory_scope")
        rows = local_inventory if scope == "local" else fba_inventory if scope == "fba" else []
        return _paginated(rows)(request)

    balance_rows = [
        {"sku": "SKU-A", "defective": 4, "unavailable_other": 110},
        {"sku": "SKU-B", "defective": 1, "unavailable_other": 2},
    ]
    transfers = [
        {
            "order_sn": "SHIP-1",
            "state": "在途",
            "item_list": [
                {"sku": "SKU-A", "quantity": 30, "in_transit_quantity": 24},
                {"sku": "OTHER", "quantity": 5},
            ],
        },
        {
            "order_sn": "SHIP-2",
            "state": "confirmed",
            "sku": "SKU-B",
            "quantity": 12,
            "in_transit_quantity": 12,
        },
    ]
    shipments = [
        {"shipment_id": "SHIP-1", "expected_arrival_date": "2026-04-10"},
        {"shipment_id": "SHIP-2", "expected_arrival_date": "2026-04-12"},
    ]
    suppliers = [
        {"supplier_code": "SUP-A", "status_text": "正常"},
        {"supplier_code": "SUP-B", "status_text": "停用"},
    ]
    quotes = [
        {
            "sku": "SKU-A",
            "supplier_code": "SUP-A",
            "version": 1,
            "enabled": True,
            "unit_price": "38.00",
            "lead_days": 25,
            "minimum_quantity": 24,
            "status": "effective",
        },
        {
            "sku": "SKU-A",
            "supplier_code": "SUP-A",
            "version": 2,
            "enabled": True,
            "unit_price": "36.50",
            "lead_days": 22,
            "minimum_quantity": 24,
            "status": "effective",
        },
        {
            "sku": "SKU-A",
            "supplier_code": "SUP-B",
            "version": 1,
            "enabled": True,
            "unit_price": "30.00",
            "lead_days": 18,
            "minimum_quantity": 24,
            "status": "effective",
        },
        {
            "sku": "SKU-B",
            "supplier_code": "SUP-A",
            "version": 1,
            "enabled": True,
            "unit_price": "2.00",
            "lead_days": 5,
            "minimum_quantity": 1,
            "status": "effective",
        },
    ]
    routes = {
        "/api/v1/replenishment": _paginated(replenishment),
        "/api/v1/products": _paginated(products),
        "/api/v1/inventory": inventory_route,
        "/api/v1/stock/balances": _paginated(balance_rows),
        "/api/v1/stock/transfers": _paginated(transfers),
        "/api/v1/shipments": _paginated(shipments),
        "/api/v1/suppliers": _paginated(suppliers),
        "/api/v1/supplier-quotes": _paginated(quotes),
    }
    handler, calls, _token_calls = _make_server(routes)
    adapter = _adapter(handler, page_size=100, safety_days=21)

    context = adapter.load_scan_context()

    assert [item.sku for item in context.reference_items] == ["SKU-A", "SKU-B"]
    assert context.reference_items[0].suggested_qty == Decimal("5")
    assert context.reference_items[0].daily_sales == Decimal("2.5")
    assert context.reference_items[0].urgency == "高"
    assert context.reference_items[0].status_text == "待处理"
    assert context.reference_items[0].suggested_purchase_date == date(2026, 1, 31)
    assert context.reference_items[0].safety_days == 14
    assert context.reference_items[1].suggested_qty == Decimal("3")
    assert context.reference_items[1].safety_days is None

    assert context.rules["SKU-A"] == ReplenishmentRule(
        lead_time_days=20,
        safety_days=14,
        moq=24,
        carton_qty=24,
        unit_cost=Decimal("39"),
    )
    assert context.rules["SKU-B"] == ReplenishmentRule(
        lead_time_days=10,
        safety_days=21,
        moq=1,
        carton_qty=1,
        unit_cost=Decimal("2"),
    )
    assert "SKU-INVALID" not in context.rules
    assert "SKU-ZERO" in context.rules and context.rules["SKU-ZERO"].safety_days == 7

    assert context.inventories["SKU-A"] == InventorySnapshot(
        on_hand_available=25, fba_available=70, reserved=15, unavailable=114
    )
    assert context.inventories["SKU-B"] == InventorySnapshot(
        on_hand_available=5, fba_available=0, reserved=0, unavailable=3
    )
    assert context.transfers["SKU-A"] == [
        InTransitItem("SHIP-1", "confirmed", date(2026, 4, 10), 24)
    ]
    assert context.transfers["SKU-B"] == [
        InTransitItem("SHIP-2", "confirmed", date(2026, 4, 12), 12)
    ]
    assert [quote.supplier_id for quote in context.suppliers["SKU-A"]] == ["SUP-A", "SUP-B"]
    by_id = {quote.supplier_id: quote for quote in context.suppliers["SKU-A"]}
    assert by_id["SUP-A"].unit_price == Decimal("36.50")
    assert by_id["SUP-A"].compliance == "ok"
    assert by_id["SUP-B"].compliance == "inactive"
    assert [quote.supplier_id for quote in context.suppliers["SKU-B"]] == ["SUP-A"]

    # 每个整表接口只读取一次（不逐 SKU 携带 sku 参数）。
    bulk_paths = {
        "/api/v1/replenishment",
        "/api/v1/products",
        "/api/v1/inventory",
        "/api/v1/stock/balances",
        "/api/v1/stock/transfers",
        "/api/v1/shipments",
        "/api/v1/suppliers",
        "/api/v1/supplier-quotes",
    }
    business_calls = [call for call in calls if call["path"] in bulk_paths]
    assert {call["path"] for call in business_calls} == bulk_paths
    # 库存需分别按 local / fba scope 读取一次，其余整表接口各一次。
    assert len(business_calls) == len(bulk_paths) + 1
    inventory_calls = [call for call in calls if call["path"] == "/api/v1/inventory"]
    assert [call["params"].get("inventory_scope") for call in inventory_calls] == [
        "local",
        "fba",
    ]
    assert all("sku" not in call["params"] for call in business_calls)


def test_load_scan_context_raises_on_data_source_failure():
    """任一主数据接口失败时抛出适配器异常，不返回残缺快照。"""
    routes = {
        "/api/v1/replenishment": _paginated([{"sku": "SKU-A", "suggested_qty": 5}]),
        "/api/v1/products": lambda request: httpx.Response(
            500, json={"code": 500, "message": "boom"}
        ),
        "/api/v1/inventory": _paginated([]),
        "/api/v1/stock/balances": _paginated([]),
        "/api/v1/stock/transfers": _paginated([]),
        "/api/v1/shipments": _paginated([]),
        "/api/v1/suppliers": _paginated([]),
        "/api/v1/supplier-quotes": _paginated([]),
    }
    handler, _calls, _token_calls = _make_server(routes)
    adapter = _adapter(handler)

    with pytest.raises(ErpResponseError):
        adapter.load_scan_context()
