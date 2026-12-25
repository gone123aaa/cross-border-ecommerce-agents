"""利润与对账 HTTP 契约、权限与快照生命周期的离线验收。"""

from datetime import date
from decimal import Decimal
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from contexts.profit_recon.domain.models import HistoricalFx, OrderEconomics, SalesOrder
from contexts.profit_recon.infrastructure.erp_adapter import ProfitErpResponseError
from contexts.profit_recon.infrastructure.fake_data_adapter import FakeProfitErpAdapter
from contexts.profit_recon.interface.dependencies import ProfitReconContainer
from tests.api.api_support import ApiHarness

BASE = "/api/v1/profit-recon/analyses"
BODY = {
    "analysisType": "reconciliation",
    "skus": ["SKU"],
    "start": "2026-01-01",
    "end": "2026-01-31",
}


@pytest.fixture
def api(tmp_path):
    """用临时目录建立独立账号库，禁用本地配置与模型。"""
    harness = ApiHarness(tmp_path, _env_file=None, llm_api_key="", llm_model="")
    try:
        yield harness
    finally:
        harness.close()


@pytest.mark.parametrize(
    ("kind", "start", "end"),
    [
        ("profit_bridge", "2024-01-31", "2024-02-29"),
        ("reconciliation", "2024-02-01", "2024-02-29"),
    ],
)
def test_default_period(profit_api, api, kind, start, end):
    """闰月默认日期包含首尾，实际取数和持久化参数一致。"""
    client, erp = profit_api
    erp.orders = [SalesOrder("2", "SO-2", "USD", date(2024, 2, 18))]
    body = {"analysisType": kind, "skus": ["SKU"]}
    response = client.post(BASE, json=body, headers=api.login_headers("finance"))
    assert response.status_code == 200, response.text
    assert response.json()["traceId"] == response.headers["X-Trace-Id"]
    data = response.json()["data"]
    assert data["params"] == {"skus": ["SKU"], "start": start, "end": end}
    assert erp.calls[0][1][1:] == (date.fromisoformat(start), date.fromisoformat(end))
    if kind == "profit_bridge":
        assert data["result"]["contributionProfit"] is None
        assert data["result"]["issues"][0]["code"] == "missing_economics"
    else:
        assert "订单集合之外" in data["result"]["coverageNote"]


def test_bridge_amounts_and_history(profit_api, api):
    """金额不转浮点，缺汇率阻断完整口径；历史支持类型与分页。"""
    client, erp = profit_api
    headers = api.login_headers("planner")
    day = date(2026, 1, 20)
    erp.orders = [SalesOrder("7", "SO-7", "USD", day, OrderEconomics(12345, 100, 0, 12245, 700))]
    body = {**BODY, "analysisType": "profit_bridge"}
    result = client.post(BASE, json=body, headers=headers).json()["data"]["result"]
    assert result["contributionProfit"] is None
    assert "missing_fx" in {issue["code"] for issue in result["issues"]}
    erp.fx_by_order["7"] = HistoricalFx(Decimal("7"), day, "test")
    result = client.post(BASE, json=body, headers=headers).json()["data"]["result"]
    assert result["orderAmount"] == "123.45"
    assert isinstance(result["contributionProfit"], str)
    assert client.post(BASE, json=BODY, headers=headers).status_code == 200
    for role in ("planner", "finance", "buyer", "viewer"):
        auth = api.login_headers(role)
        page = client.get(BASE, headers=auth).json()["data"]
        assert (page["page"], page["pageSize"], page["total"]) == (1, 20, 3)
        assert client.get(f"{BASE}/{page['items'][0]['id']}", headers=auth).status_code == 200
    params = {"analysisType": "profit_bridge", "page": 2, "pageSize": 1}
    page = client.get(BASE, headers=headers, params=params).json()["data"]
    assert page["total"] == 2 and len(page["items"]) == 1
    assert page["items"][0]["analysisType"] == "profit_bridge"


def test_invalid_inputs_before_fetch(profit_api, api):
    """日期必须成对，超限、未知查询字段和 P1 类型在取数前拒绝。"""
    client, erp = profit_api
    headers = api.login_headers("planner")
    for body in (
        {k: v for k, v in BODY.items() if k != "start"},
        {k: v for k, v in BODY.items() if k != "end"},
        {**BODY, "end": "2026-04-03"},
        {
            **BODY,
            "analysisType": "sensitivity",
            "adjustments": [{"factor": "unknown", "delta": "50"}],
        },
        {**BODY, "skus": [str(i) for i in range(21)]},
        {**BODY, "skus": []},
    ):
        response = client.post(BASE, json=body, headers=headers)
        assert response.status_code == 400 and response.json()["code"] == 40000
    for query in ({"pageSize": 101}, {"page": 0}, {"page_size": 1}, {"analysisType": "other"}):
        assert client.get(BASE, params=query, headers=headers).status_code == 400
    for action in ("refresh", "explain", "confirm"):
        path = f"{BASE}/missing/{action}"
        assert client.post(path, json={"actor": "other"}, headers=headers).status_code == 400
        assert client.post(path, headers=headers).status_code == 404
    assert not erp.calls


def test_reconciliation_limit_and_scope(profit_api, api):
    """超过百单不查询应收或保存，重复订单号只查一次。"""
    client, erp = profit_api
    headers = api.login_headers("buyer")
    erp.orders = [SalesOrder(str(i), f"SO-{i}", "USD", date(2026, 1, 5)) for i in range(101)]
    response = client.post(BASE, json=BODY, headers=headers)
    assert response.status_code == 400 and "100" in response.json()["message"]
    assert len(erp.calls) == 1 and client.get(BASE, headers=headers).json()["data"]["total"] == 0
    erp.orders = erp.orders[:99] + [SalesOrder("new", "SO-0", "USD", date(2026, 1, 5))]
    assert client.post(BASE, json=BODY, headers=headers).status_code == 200
    assert [args[1] for name, args, _ in erp.calls if name == "fetch_receivables"] == [
        f"SO-{i}" for i in range(99)
    ]


def test_write_roles_and_preserved_snapshot(profit_api, api):
    """已有记录越权不改快照；授权解释、确认及回刷保留旧版本。"""
    client, erp = profit_api
    planner = api.login_headers("planner")
    data = client.post(BASE, json=BODY, headers=planner).json()["data"]
    path = f"{BASE}/{data['id']}"
    erp.calls.clear()
    for role, action in (
        ("viewer", "explain"),
        ("viewer", "confirm"),
        ("viewer", "refresh"),
        ("buyer", "confirm"),
        ("buyer", "refresh"),
    ):
        assert client.post(f"{path}/{action}", headers=api.login_headers(role)).status_code == 403
    assert not erp.calls and client.get(path, headers=planner).json()["data"] == data
    for role in ("finance", "planner"):
        explained = client.post(f"{path}/explain", headers=api.login_headers(role)).json()["data"]
        assert explained["result"]["explanation"]["requestedBy"] == role
    old = client.post(f"{path}/confirm", headers=planner).json()["data"]
    new = client.post(f"{path}/refresh", headers=planner).json()["data"]
    assert new["result"]["refreshComparison"]["previousAnalysisId"] == data["id"]
    assert new["params"] == data["params"] and new["id"] != data["id"]
    assert client.get(path, headers=planner).json()["data"] == old


def test_adapter_failures_are_safe(api):
    """离线模拟模型与 ERP 报错，检查降级持久化与错误脱敏。"""
    erp = FakeProfitErpAdapter()
    llm = Mock()
    llm.chat.side_effect = RuntimeError("private-model-detail")
    container = ProfitReconContainer(api.settings, api.session_factory, erp=erp, llm=llm)
    headers = api.login_headers("finance")
    with TestClient(
        create_app(api.settings, session_factory=api.session_factory, profit_recon=container)
    ) as client:
        data = client.post(BASE, json=BODY, headers=headers).json()["data"]
        path = f"{BASE}/{data['id']}"
        assert client.post(f"{path}/explain", headers=headers).status_code == 200
        llm.chat.assert_called_once()
        detail = client.get(path, headers=headers)
        assert detail.json()["data"]["result"]["explanation"]["mode"] == "deterministic"
        assert "private-model-detail" not in detail.text
        erp.fetch_sales_orders = Mock(side_effect=ProfitErpResponseError("private-erp-detail"))
        error = client.post(BASE, json=BODY, headers=headers)
        assert error.status_code == 500 and "private-erp-detail" not in error.text
        assert error.json()["traceId"] == error.headers["X-Trace-Id"]


@pytest.fixture
def profit_api(api: ApiHarness):
    """装配临时库、Fake ERP 与无模型解释模式。"""
    erp = FakeProfitErpAdapter(orders=[SalesOrder("1", "SO-1", "USD", date(2026, 1, 6))])
    container = ProfitReconContainer(
        api.settings, api.session_factory, erp=erp, today=lambda: date(2024, 2, 29)
    )
    with TestClient(
        create_app(api.settings, session_factory=api.session_factory, profit_recon=container)
    ) as client:
        yield client, erp


def test_profit_api_lifecycle(profit_api, api: ApiHarness) -> None:
    """买家发起分析和解释，查看者读取，财务确认并回刷。"""
    client, _ = profit_api
    buyer = api.login_headers("buyer")
    viewer = api.login_headers("viewer")
    finance = api.login_headers("finance")
    response = client.post(BASE, json=BODY, headers=buyer)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    detail = f"{BASE}/{data['id']}"
    assert data["analysisType"] == "reconciliation" and data["versionNo"] == 1
    assert data["createdBy"] == "buyer"
    assert data["result"]["summary"]["incomplete"] == 1
    page = client.get(
        BASE, params={"analysisType": "reconciliation", "pageSize": 1}, headers=viewer
    )
    assert page.json()["data"]["total"] == 1 and page.json()["data"]["pageSize"] == 1
    assert client.get(detail, headers=viewer).json()["data"] == data
    explanation = client.post(f"{detail}/explain", headers=buyer)
    assert explanation.json()["data"]["result"]["explanation"]["mode"] == "deterministic"
    confirmed = client.post(f"{detail}/confirm", json={"note": "已核实"}, headers=finance)
    assert confirmed.json()["data"]["result"]["confirmation"]["confirmedBy"] == "finance"
    refresh = client.post(f"{detail}/refresh", headers=finance)
    assert refresh.status_code == 200, refresh.text
    assert refresh.json()["data"]["parentId"] == data["id"]
    assert refresh.json()["data"]["versionNo"] == 2
    assert client.get(detail, headers=viewer).json()["data"]["versionNo"] == 1


@pytest.mark.parametrize(
    ("role", "suffix"),
    [
        ("viewer", ""),
        ("viewer", "/missing/explain"),
        ("buyer", "/missing/confirm"),
        ("buyer", "/missing/refresh"),
    ],
)
def test_profit_api_denies_writes_before_service(profit_api, api: ApiHarness, role, suffix) -> None:
    """越权操作返回 403，ERP 不被调用。"""
    client, erp = profit_api
    response = client.post(
        BASE + suffix, headers=api.login_headers(role), json=BODY if not suffix else None
    )
    assert response.status_code == 403 and response.json()["code"] == 40300
    assert not erp.calls


def test_profit_api_validation_and_missing_record(profit_api, api: ApiHarness) -> None:
    """匿名、未知字段、非法区间及不存在的记录返回统一错误。"""
    client, erp = profit_api
    headers = api.login_headers("planner")
    assert client.get(BASE).status_code == 401
    assert client.post(BASE, json={**BODY, "actor": "finance"}, headers=headers).status_code == 400
    assert client.post(BASE, json={**BODY, "end": "2025-12-31"}, headers=headers).status_code == 400
    assert client.get(f"{BASE}/missing", headers=headers).status_code == 404
    assert not erp.calls
