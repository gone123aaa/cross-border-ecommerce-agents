"""ERP 广告只读适配器离线测试：ad-traffic 分页/筛选/截断与 ad-report 汇总解析。"""

from __future__ import annotations

from datetime import date

import httpx
import pytest

from contexts.ads_operations.domain.models import AdDimension, AdTrafficQuery
from contexts.ads_operations.infrastructure.erp_ad_adapter import (
    AdErpResponseError,
    ErpAdTrafficAdapter,
)

BASE_URL = "https://erp.test"


def _server(routes):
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
                        "expires_in": 7200,
                    },
                },
            )
        assert request.headers.get("Authorization") == f"Bearer tok-{len(token_calls)}"
        route = routes.get(request.url.path)
        if route is None:
            return httpx.Response(404, json={"code": 404, "message": "not found"})
        return route(request)

    return handler, calls, token_calls


def _adapter(handler, **kwargs) -> ErpAdTrafficAdapter:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return ErpAdTrafficAdapter(
        BASE_URL, "admin", "test-secret", client=client, **kwargs
    )


def _row(**overrides):
    row = {
        "campaign_id": 18224,
        "campaign_name": "2025-11-TEE-关键词推广",
        "keyword_text": "casual clothing",
        "match_type": "EXACT",
        "currency": "USD",
        "attribution_window_days": 7,
        "impressions": 10000,
        "clicks": 200,
        "attributed_orders": 20,
        "spend_cents": 10000,
        "attributed_sales_cents": 80000,
        "fact_count": 3,
    }
    row.update(overrides)
    return row


def test_fetch_traffic_sends_only_supported_params_filters_locally_and_truncates():
    """仅发送 ERP 支持的参数；currency/window 本地过滤；达到最大页数标记截断。"""
    pages = {
        0: [
            _row(keyword_text="usd7-a", currency="USD", attribution_window_days=7),
            _row(keyword_text="usd14-b", currency="USD", attribution_window_days=14),
        ],
        2: [
            _row(keyword_text="usd7-c", currency="USD", attribution_window_days=7),
            _row(keyword_text="cny7-d", currency="CNY", attribution_window_days=7),
        ],
    }

    def traffic(request: httpx.Request) -> httpx.Response:
        offset = int(request.url.params.get("offset", "0"))
        return httpx.Response(
            200,
            json={
                "dimension": request.url.params.get("dimension"),
                "view": "summary",
                "items": pages.get(offset, []),
                "total": 5,
                "limit": 2,
                "offset": offset,
            },
        )

    handler, calls, _ = _server({"/api/v1/ad-traffic": traffic})
    adapter = _adapter(handler, page_size=2, max_pages=2)
    query = AdTrafficQuery(
        dimension=AdDimension.SEARCH_TERMS,
        date_from=date(2025, 11, 1),
        date_to=date(2025, 11, 30),
        store_id="1",
        campaign_id="18224",
        sku="TEE-1",
        currency="usd",
        attribution_window_days=7,
    )

    result = adapter.fetch_traffic(query)

    assert [row.keyword_text for row in result.rows] == ["usd7-a", "usd7-c"]
    assert result.total == 5
    assert result.fetched == 4
    assert result.truncated is True
    traffic_calls = [
        call for call in calls if call["path"] == "/api/v1/ad-traffic"
    ]
    assert len(traffic_calls) == 2
    for call in traffic_calls:
        assert set(call["params"]) == {
            "dimension",
            "limit",
            "offset",
            "date_from",
            "date_to",
            "store_id",
            "campaign_id",
            "sku",
        }
        assert call["params"]["dimension"] == "search-terms"
        assert call["params"]["date_from"] == "2025-11-01"
        assert call["params"]["date_to"] == "2025-11-30"
        assert "currency" not in call["params"]
        assert "attribution_window_days" not in call["params"]
        assert "view" not in call["params"]


def test_fetch_traffic_currency_filter_is_case_insensitive():
    """B1：本地币种过滤对行值大小写/空白不敏感（与分组层 upper 口径一致）。"""
    rows = [
        _row(keyword_text="lower-usd", currency="usd", attribution_window_days=7),
        _row(keyword_text="mixed-usd", currency="Usd", attribution_window_days=7),
        _row(keyword_text="padded-usd", currency=" usd ", attribution_window_days=7),
        _row(keyword_text="upper-usd", currency="USD", attribution_window_days=7),
        _row(keyword_text="cny", currency="cny", attribution_window_days=7),
        _row(keyword_text="missing", currency=None, attribution_window_days=7),
    ]

    def traffic(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "dimension": request.url.params.get("dimension"),
                "view": "summary",
                "items": rows,
                "total": len(rows),
                "limit": 100,
                "offset": 0,
            },
        )

    handler, _, _ = _server({"/api/v1/ad-traffic": traffic})
    adapter = _adapter(handler)
    query = AdTrafficQuery(
        dimension=AdDimension.KEYWORDS,
        currency="USD",
        attribution_window_days=7,
    )

    result = adapter.fetch_traffic(query)

    assert [row.keyword_text for row in result.rows] == [
        "lower-usd",
        "mixed-usd",
        "padded-usd",
        "upper-usd",
    ]


def test_fetch_traffic_parses_dimension_fields_and_missing_auto_keyword_stays_null():
    """自动投放关键词缺失时保持 None，不拿活动名填充；搜索词/广告位按维度字段解析。"""
    rows = [
        {"campaign_id": 1, "campaign_name": "C1", "keyword_text": "", "match_type": "AUTO",
         "currency": "USD", "attribution_window_days": 7, "impressions": 10, "clicks": 1,
         "attributed_orders": 0, "spend_cents": 100, "attributed_sales_cents": 0},
        {"campaign_id": 2, "campaign_name": "C2", "search_term": "white tee",
         "currency": "CNY", "attribution_window_days": 14, "impressions": 20, "clicks": 2,
         "attributed_orders": 1, "spend_cents": 200, "attributed_sales_cents": 500},
        {"campaign_id": 3, "campaign_name": "C3", "placement": "TOP_SEARCH"},
    ]

    def traffic(request: httpx.Request) -> httpx.Response:
        dimension = request.url.params.get("dimension")
        if dimension == "keywords":
            items = [rows[0]]
        elif dimension == "search-terms":
            items = [rows[1]]
        else:
            items = [rows[2]]
        return httpx.Response(
            200,
            json={
                "dimension": dimension,
                "items": items,
                "total": len(items),
                "limit": 100,
                "offset": 0,
            },
        )

    handler, _calls, _ = _server({"/api/v1/ad-traffic": traffic})
    adapter = _adapter(handler)

    keywords = adapter.fetch_traffic(AdTrafficQuery(dimension=AdDimension.KEYWORDS))
    assert keywords.rows[0].keyword_text is None
    assert keywords.rows[0].match_type == "AUTO"
    assert keywords.rows[0].campaign_name == "C1"
    assert keywords.truncated is False

    search_terms = adapter.fetch_traffic(AdTrafficQuery(dimension=AdDimension.SEARCH_TERMS))
    assert search_terms.rows[0].search_term == "white tee"
    assert search_terms.rows[0].keyword_text is None
    assert search_terms.rows[0].currency == "CNY"
    assert search_terms.rows[0].attribution_window_days == 14

    placement = adapter.fetch_traffic(AdTrafficQuery(dimension=AdDimension.PLACEMENT))
    assert placement.rows[0].placement == "TOP_SEARCH"
    # 缺失字段不伪造
    assert placement.rows[0].currency is None
    assert placement.rows[0].attribution_window_days is None
    assert placement.rows[0].business_date is None
    assert placement.rows[0].store_id is None
    assert placement.rows[0].sku is None


def test_fetch_report_parses_summary_and_rejects_unknown_granularity():
    """ad-report 解析 source_count / metrics / summary；仅允许 month/day。"""

    def report(request: httpx.Request) -> httpx.Response:
        assert request.url.params.get("granularity") == "month"
        return httpx.Response(
            200,
            json={
                "source_count": 22333,
                "metrics": [["广告花费", "USD", 100]],
                "summary": {
                    "headers": ["期间", "指标", "值", "币种"],
                    "rows": [["2026-11", "广告花费", 100, "USD"]],
                },
            },
        )

    handler, calls, _ = _server({"/api/v1/ad-report": report})
    adapter = _adapter(handler)

    result = adapter.fetch_report("month")

    assert result.granularity == "month"
    assert result.source_count == 22333
    assert result.metrics == [["广告花费", "USD", 100]]
    assert result.headers == ["期间", "指标", "值", "币种"]
    assert result.rows == [["2026-11", "广告花费", 100, "USD"]]
    report_calls = [call for call in calls if call["path"] == "/api/v1/ad-report"]
    assert report_calls[0]["params"] == {"granularity": "month"}
    with pytest.raises(ValueError):
        adapter.fetch_report("week")


def test_adapter_errors_are_sanitized_and_include_status_only():
    """ERP 失败只抛出路径与状态码，不泄露凭据或 token。"""

    def fail(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"code": 503, "message": "boom"})

    handler, _calls, _ = _server({"/api/v1/ad-traffic": fail})
    adapter = _adapter(handler)
    with pytest.raises(AdErpResponseError) as excinfo:
        adapter.fetch_traffic(AdTrafficQuery())
    message = str(excinfo.value)
    assert "/api/v1/ad-traffic" in message
    assert "503" in message
    assert "test-secret" not in message
    assert "tok-1" not in message


def test_g3_adapter_counts_locally_dropped_rows_by_currency_and_window():
    """G3：本地币种/窗口过滤丢弃行按原因计数（FR-070 反例三）。"""
    rows = [
        _row(keyword_text="usd7", currency="usd", attribution_window_days=7),
        _row(keyword_text="cny7", currency="CNY", attribution_window_days=7),
        _row(keyword_text="usd14", currency="USD", attribution_window_days=14),
        _row(keyword_text="missing-currency", currency=None, attribution_window_days=7),
        _row(keyword_text="missing-window", currency="usd", attribution_window_days=None),
    ]

    def traffic(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "dimension": request.url.params.get("dimension"),
                "view": "summary",
                "items": rows,
                "total": len(rows),
                "limit": 100,
                "offset": 0,
            },
        )

    handler, _, _ = _server({"/api/v1/ad-traffic": traffic})
    adapter = _adapter(handler)
    query = AdTrafficQuery(
        dimension=AdDimension.KEYWORDS,
        currency="USD",
        attribution_window_days=7,
    )

    result = adapter.fetch_traffic(query)

    assert [row.keyword_text for row in result.rows] == ["usd7"]
    assert result.dropped_by_currency == 2
    assert result.dropped_by_window == 2
