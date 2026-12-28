"""利润与对账 ERP 只读 HTTP 适配器离线测试（httpx.MockTransport 桩）。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import httpx
import pytest

from contexts.profit_recon.domain.models import AccountingPeriod, AccountReceivable
from contexts.profit_recon.domain.ports import ProfitErpReadPort
from contexts.profit_recon.infrastructure.erp_adapter import (
    ProfitErpConfigurationError,
    ProfitErpLimitError,
    ProfitErpResponseError,
    ProfitReconErpAdapter,
)
from contexts.profit_recon.infrastructure.fake_data_adapter import FakeProfitErpAdapter

TOKEN_PATH = "/api/auth-server/oauth/access-token"


def _paged(items: list[dict[str, Any]]) -> dict[str, Any]:
    def handler(request: httpx.Request) -> httpx.Response:
        limit = int(request.url.params.get("limit", "100"))
        offset = int(request.url.params.get("offset", "0"))
        return httpx.Response(
            200,
            json={
                "items": items[offset : offset + limit],
                "total": len(items),
                "limit": limit,
                "offset": offset,
                "page": 1,
                "pages": max(1, (len(items) + limit - 1) // limit),
            },
        )

    return handler


def _make_adapter(handler, **kwargs):
    calls: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path.endswith(TOKEN_PATH):
            return httpx.Response(
                200, json={"code": 0, "data": {"access_token": "test-token", "expires_in": 7200}}
            )
        return handler(request)

    client = httpx.Client(transport=httpx.MockTransport(wrapped))
    adapter = ProfitReconErpAdapter(
        "https://erp.example.test",
        "test-app",
        "test-secret",
        client=client,
        tls_verify=False,
        **kwargs,
    )
    return adapter, calls, client


ORDER_ROW = {
    "id": 501,
    "order_sn": "SO-2026-0501",
    "order_time": "2026-01-05 10:20:30",
    "currency": "USD",
    "amount": 20.56,
    "item_list": [{"sku": "SKU-A", "quantity": 2, "unit_price": 10.28}],
    "economics": {
        "gross_cents": 2056,
        "fee_cents": 308,
        "refund_cents": 0,
        "settlement_cents": 1748,
        "cogs_cny_cents": 7000,
        "fx_cny_per_usd": 7,
    },
}

AR_ROW = {
    "id": 9001,
    "source_resource": "sales-orders",
    "order_sn": "SO-2026-0501",
    "counterparty": "Buyer",
    "currency": "USD",
    "ordered_amount": "20.56",
    "due_amount": "20.50",
    "recorded_paid": "0.00",
    "reversed_amount": "0.00",
    "balance": "20.50",
    "evidence_status": "mismatch",
    "voucher_ids": [77, 78],
    "order_status": "已支付",
}


def test_adapter_caches_token_and_does_not_leak_credentials_in_errors() -> None:
    """令牌只取一次；异常消息不包含 appSecret、令牌或响应体。"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="secret server body")

    adapter, calls, client = _make_adapter(handler)
    try:
        for _ in range(2):
            with pytest.raises(ProfitErpResponseError) as exc_info:
                adapter.fetch_sales_report(kind="profit", granularity="month")
        assert sum(1 for c in calls if c.url.path.endswith(TOKEN_PATH)) == 1
        text = str(exc_info.value)
        assert (
            "test-secret" not in text
            and "test-token" not in text
            and "secret server body" not in text
        )
    finally:
        adapter.close()
        client.close()


def test_missing_configuration_fails_before_request() -> None:
    adapter, _, client = _make_adapter(
        _paged([]),
    )
    raw = ProfitReconErpAdapter("https://erp.example.test", " ", " ", client=client)
    try:
        with pytest.raises(ProfitErpConfigurationError):
            raw.fetch_exchange_rates()
    finally:
        adapter.close()
        raw.close()
        client.close()


def test_fetch_sales_orders_maps_economics_and_uses_filters() -> None:
    rows = [
        ORDER_ROW,
        {
            **ORDER_ROW,
            "id": 502,
            "order_sn": "SO-2",
            "economics": None,
            "item_list": [{"sku": "SKU-B", "quantity": 1}],
        },
    ]
    adapter, calls, client = _make_adapter(_paged(rows))
    period = AccountingPeriod(date(2026, 1, 1), date(2026, 1, 31))
    try:
        orders = adapter.fetch_sales_orders(["SKU-A", "SKU-A", "SKU-B"], period.start, period.end)
    finally:
        adapter.close()
        client.close()
    business = [c for c in calls if not c.url.path.endswith(TOKEN_PATH)]
    assert [c.url.params["q"] for c in business] == ["SKU-A", "SKU-B"]
    assert all(
        c.url.params["date_from"] == "2026-01-01" and c.url.params["date_to"] == "2026-01-31"
        for c in business
    )
    assert all(c.url.params["view"] == "full" for c in business)
    assert [o.record_id for o in orders] == ["501", "502"]
    assert orders[0].economics.gross_minor == 2056 and orders[0].economics.cogs_cny_minor == 7000
    assert orders[0].economics.fx_cny_per_usd == Decimal("7")
    assert orders[1].economics is None


def test_fetch_sales_orders_filters_unrelated_skus_and_dedupes() -> None:
    rows = [ORDER_ROW, {**ORDER_ROW, "id": 502, "item_list": [{"sku": "OTHER"}]}]
    adapter, _, client = _make_adapter(_paged(rows))
    try:
        orders = adapter.fetch_sales_orders(["SKU-A"], date(2026, 1, 1), date(2026, 1, 31))
    finally:
        adapter.close()
        client.close()
    assert [o.record_id for o in orders] == ["501"]


def test_fetch_receivables_parses_decimals_unknowns_and_filters() -> None:
    rows = [
        AR_ROW,
        {
            **AR_ROW,
            "id": 9002,
            "order_sn": None,
            "due_amount": None,
            "recorded_paid": None,
            "currency": None,
            "voucher_ids": [],
        },
    ]
    adapter, calls, client = _make_adapter(_paged(rows))
    period = AccountingPeriod(date(2026, 1, 1), date(2026, 1, 31))
    try:
        result = adapter.fetch_receivables(period)
        result_by_sn = adapter.fetch_receivables(period, order_sn="SO-2026-0501")
    finally:
        adapter.close()
        client.close()
    params = [c.url.params for c in calls if not c.url.path.endswith(TOKEN_PATH)]
    assert any(p.get("order_sn") == "SO-2026-0501" for p in params)
    assert all("date_from" not in p and "date_to" not in p for p in params)
    assert result[0].record_id == "9001" and result[0].order_sn == "SO-2026-0501"
    assert result[0].currency == "USD" and result[0].due_amount == Decimal("20.50")
    assert result[0].recorded_paid == Decimal("0.00") and result[0].balance == Decimal("20.50")
    assert result[0].voucher_ids == ("77", "78") and result[0].source_resource == "sales-orders"
    assert (
        result[1].order_sn is None
        and result[1].due_amount is None
        and result[1].recorded_paid is None
    )
    assert len(result_by_sn) == 2


def test_fetch_order_fx_parses_history_and_returns_none_when_rate_missing() -> None:
    fx_rows = [
        {
            "order_id": 1,
            "order_sn": "SO-1",
            "date": "2026-01-05",
            "base_currency": "USD",
            "quote_currency": "CNY",
            "rate": "7.0",
            "source": "order_economics",
            "evidence_status": "matched",
        },
        {
            "order_id": 2,
            "order_sn": "SO-2",
            "date": "2026-01-05",
            "base_currency": "USD",
            "quote_currency": "CNY",
            "rate": None,
            "source": "order_economics",
            "evidence_status": "matched",
        },
    ]
    adapter, calls, client = _make_adapter(_paged(fx_rows))
    try:
        fx1 = adapter.fetch_order_fx("1", "SO-1")
        fx2 = adapter.fetch_order_fx("2", "SO-2")
    finally:
        adapter.close()
        client.close()
    assert fx1.rate == Decimal("7.0") and fx1.fx_date == date(2026, 1, 5)
    assert (
        fx1.source == "order_economics"
        and fx1.base_currency == "USD"
        and fx1.quote_currency == "CNY"
    )
    assert fx2 is None
    assert any(
        c.url.params.get("order_sn") == "SO-1" for c in calls if not c.url.path.endswith(TOKEN_PATH)
    )


def test_fetch_sales_report_and_other_endpoints_use_documented_paths() -> None:
    requested: list[tuple[str, dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append((request.url.path, dict(request.url.params)))
        if request.url.path.endswith("/sales-report"):
            return httpx.Response(
                200, json={"source_count": 1, "metrics": [], "summary": {"headers": [], "rows": []}}
            )
        return _paged([{"id": 1}])(request)

    adapter, _, client = _make_adapter(handler)
    try:
        report = adapter.fetch_sales_report(
            kind="profit",
            granularity="month",
            sku="SKU-A",
            date_from=date(2026, 1, 1),
            date_to=date(2026, 1, 31),
        )
        q = adapter.fetch_exchange_rates()
        invoices = adapter.fetch_commercial_invoices(date_from="2026-01-01")
        payables = adapter.fetch_payables(date_from="2026-01-01")
        ads = adapter.fetch_ad_traffic(date_from="2026-01-01")
        returns = adapter.fetch_sales_returns(date_from="2026-01-01")
    finally:
        adapter.close()
        client.close()
    assert report["source_count"] == 1 and "metrics" in report and "summary" in report
    assert q == [{"id": 1}] and invoices == [{"id": 1}] and payables == [{"id": 1}]
    assert ads == [{"id": 1}] and returns == [{"id": 1}]
    by_path = {p: params for p, params in requested}
    assert "/api/v1/sales-report" in by_path
    assert by_path["/api/v1/sales-report"].get("kind") == "profit"
    assert "limit" not in by_path["/api/v1/sales-report"]
    assert by_path["/api/v1/sales-report"].get("date_from") == "2026-01-01"
    for path in (
        "/api/v1/exchange-rates",
        "/api/v1/commercial-invoices",
        "/api/v1/accounts-payable",
        "/api/v1/ad-traffic",
        "/api/v1/sales-returns",
    ):
        assert path in by_path


def test_page_limit_stops_unbounded_pagination() -> None:
    adapter, calls, client = _make_adapter(
        _paged([{"id": 1}, {"id": 2}, {"id": 3}]), page_size=1, max_pages=2
    )
    try:
        with pytest.raises(ProfitErpLimitError):
            adapter.fetch_sales_returns(date_from="2026-01-01")
    finally:
        adapter.close()
        client.close()
    assert len([c for c in calls if not c.url.path.endswith(TOKEN_PATH)]) == 2


def test_fake_adapter_records_calls_and_satisfies_port() -> None:
    period = AccountingPeriod(date(2026, 1, 1), date(2026, 1, 31))
    ar = AccountReceivable("9001", "SO-2026-0501", "USD", Decimal("20.50"), "sales-orders")
    fake = FakeProfitErpAdapter(orders=[], receivables=[ar], fx_by_order={"501": None})
    assert isinstance(fake, ProfitErpReadPort)
    assert len(fake.fetch_receivables(period)) == 1
    assert fake.fetch_receivables(period, order_sn="OTHER") == []
    assert fake.fetch_receivables(period, order_sn="SO-2026-0501")[0].record_id == "9001"
    assert fake.calls[-1][0] == "fetch_receivables"
    assert fake.fetch_order_fx("501", "SO-1") is None
    assert fake.fetch_sales_report() == {
        "source_count": 0,
        "metrics": [],
        "summary": {"headers": [], "rows": []},
    }


def test_fetch_sales_orders_sets_sku_and_return_evidence_maps_refund_view() -> None:
    """P1：订单映射携带查询 SKU；退货单按 order_id 过滤并映射嵌套 refund_view。"""
    return_row = {
        "return_no": "R-2026-01",
        "order_id": 501,
        "reason": "damaged",
        "refund_amount": "15.00",
        "currency": "USD",
        "state": "completed",
        "refund_view": {
            "requested": {"amount": "15.00", "currency": "USD"},
            "authorized": {"amount": "15.00", "currency": "USD"},
            "actual": {"amount": 15, "currency": "USD"},
            "evidence_status": "matched",
            "order_sn": "SO-2026-0501",
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/sales-orders"):
            return _paged([ORDER_ROW])(request)
        if request.url.path.endswith("/sales-returns"):
            return _paged([return_row, {"reason": "no return no"}])(request)
        return _paged([])(request)

    adapter, calls, client = _make_adapter(handler)
    try:
        orders = adapter.fetch_sales_orders(["SKU-A"], date(2026, 1, 1), date(2026, 1, 31))
        returns = adapter.fetch_return_evidence(["501", "501"])
    finally:
        adapter.close()
        client.close()
    assert orders[0].sku == "SKU-A"
    assert len(returns) == 1
    item = returns[0]
    assert (item.return_no, item.order_ref, item.currency, item.state) == (
        "R-2026-01",
        "SO-2026-0501",
        "USD",
        "completed",
    )
    assert item.refund_amount == Decimal("15.00")
    assert (item.requested, item.authorized, item.actual, item.evidence_status) == (
        "15.00",
        "15.00",
        "15",
        "matched",
    )
    return_calls = [
        c for c in calls if c.url.path.endswith("/sales-returns")
    ]
    assert len(return_calls) == 1
    assert return_calls[0].url.params["order_id"] == "501"
    assert "date_from" not in return_calls[0].url.params


def test_fake_and_adapter_satisfy_profit_evidence_port() -> None:
    """P1 证据端口由真实适配器与 Fake 适配器共同满足。"""
    from contexts.profit_recon.domain.evidence import SalesReturn
    from contexts.profit_recon.domain.ports import ProfitEvidencePort

    adapter, _, client = _make_adapter(_paged([]))
    try:
        assert isinstance(adapter, ProfitEvidencePort)
    finally:
        adapter.close()
        client.close()
    fake = FakeProfitErpAdapter(
        return_evidence=[SalesReturn(return_no="R-1", order_ref="SO-1")]
    )
    assert isinstance(fake, ProfitEvidencePort)
    assert fake.fetch_return_evidence(["501"])[0].return_no == "R-1"


def test_adapter_uses_configured_sales_orders_page_size() -> None:
    """分页策略可配置：sales-orders 请求使用传入的 page_size。"""
    adapter, calls, client = _make_adapter(_paged([]), page_size=2)
    try:
        adapter.fetch_sales_orders(["SKU-A"], date(2026, 1, 1), date(2026, 1, 31))
    finally:
        adapter.close()
        client.close()
    business = [c for c in calls if not c.url.path.endswith(TOKEN_PATH)]
    assert business[0].url.params["limit"] == "2"


def test_fetch_commercial_invoices_page_size_override_and_default_unchanged() -> None:
    """第 200 轮：fetch_commercial_invoices 可选 page_size 覆盖单次 limit；默认行为不变。"""
    invoices = [{"id": i, "invoice_no": f"INV-{i}"} for i in range(1, 6)]
    adapter, calls, client = _make_adapter(_paged(invoices), page_size=2)
    try:
        default_rows = adapter.fetch_commercial_invoices()
        override_rows = adapter.fetch_commercial_invoices(page_size=4)
    finally:
        adapter.close()
        client.close()
    assert [row["id"] for row in default_rows] == [1, 2, 3, 4, 5]
    assert [row["id"] for row in override_rows] == [1, 2, 3, 4, 5]
    invoice_reqs = [c for c in calls if c.url.path.endswith("/commercial-invoices")]
    assert [int(req.url.params["limit"]) for req in invoice_reqs] == [2, 2, 2, 4, 4]
    for req in invoice_reqs:
        assert set(req.url.params) == {"limit", "offset"}
        for forbidden in ("direction", "date_from", "date_to", "page", "page_size"):
            assert forbidden not in req.url.params
