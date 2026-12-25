"""利润与对账 P1 HTTP 契约测试（FR-046/047/051/052/053，离线）。"""

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from contexts.profit_recon.domain.evidence import SalesReturn
from contexts.profit_recon.domain.models import HistoricalFx, OrderEconomics, SalesOrder
from contexts.profit_recon.infrastructure.fake_data_adapter import FakeProfitErpAdapter
from contexts.profit_recon.interface.dependencies import ProfitReconContainer
from tests.api.api_support import ApiHarness

BASE = "/api/v1/profit-recon/analyses"
BODY = {
    "analysisType": "sensitivity",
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


@pytest.fixture
def p1_api(api: ApiHarness):
    """装配 Fake ERP（含报表与退货证据）与无模型解释模式。"""
    day = date(2026, 1, 5)
    orders = [
        SalesOrder(
            "501", "SO-1", "USD", day, OrderEconomics(2056, 308, 0, 1748, 7000), sku="SKU-A"
        ),
        SalesOrder(
            "502", "SO-2", "USD", day, OrderEconomics(10000, 1000, 0, 9000, 7000), sku="SKU-B"
        ),
    ]
    fx = HistoricalFx(Decimal("7"), day, "order_economics")
    erp = FakeProfitErpAdapter(
        orders=orders,
        fx_by_order={"501": fx, "502": fx},
        sales_report={"source_count": 2, "metrics": [], "summary": {"headers": [], "rows": []}},
        return_evidence=[
            SalesReturn(
                return_no="R-1",
                order_ref="SO-1",
                refund_amount=Decimal("15.00"),
                currency="USD",
                state="completed",
                requested="15.00",
                authorized="15.00",
                actual="15.00",
                evidence_status="matched",
            )
        ],
    )
    container = ProfitReconContainer(
        api.settings, api.session_factory, erp=erp, today=lambda: date(2026, 1, 31)
    )
    with TestClient(
        create_app(api.settings, session_factory=api.session_factory, profit_recon=container)
    ) as client:
        yield client, erp


def test_bridge_response_includes_p1_blocks(p1_api, api: ApiHarness) -> None:
    """利润桥响应包含多 SKU 合计、报表穿透、费用争议与退款证据区块。"""
    client, erp = p1_api
    body = {
        "analysisType": "profit_bridge",
        "skus": ["SKU-A", "SKU-B"],
        "start": "2026-01-01",
        "end": "2026-01-31",
    }
    response = client.post(BASE, json=body, headers=api.login_headers("finance"))
    assert response.status_code == 200, response.text
    result = response.json()["data"]["result"]
    assert [row["sku"] for row in result["perSku"]] == ["SKU-A", "SKU-B"]
    assert result["total"]["netSales"] == "120.56"
    assert result["total"]["contributionProfit"] == "87.48"
    assert result["reportPenetration"]["available"] is True
    assert result["reportPenetration"]["report"]["sourceCount"] == 2
    assert result["feeDisputeEvidence"]["status"] == "pending_verification"
    assert result["refundCostEvidence"]["status"] == "needs_evidence"
    assert result["refundCostEvidence"]["autoReversedCost"] is False
    single = {**body, "skus": ["SKU-A"]}
    single_result = client.post(BASE, json=single, headers=api.login_headers("planner")).json()[
        "data"
    ]["result"]
    assert len(single_result["perSku"]) == 1
    report_calls = [call for call in erp.calls if call[0] == "fetch_sales_report"]
    assert report_calls[-1][2]["sku"] == "SKU-A"


def test_sensitivity_api_defaults_custom_history_and_refresh(p1_api, api: ApiHarness) -> None:
    """敏感性默认三因素、自定义调整、历史过滤、解释与回刷。"""
    client, _ = p1_api
    finance = api.login_headers("finance")
    buyer = api.login_headers("buyer")
    created = client.post(BASE, json={**BODY, "skus": ["SKU-A"]}, headers=buyer)
    assert created.status_code == 200, created.text
    data = created.json()["data"]
    assert data["analysisType"] == "sensitivity"
    assert data["caliberVersion"] == "sensitivity-v1"
    assert data["result"]["baseline"]["contributionProfit"] == "7.48"
    assert [row["factor"] for row in data["result"]["rows"]] == [
        "advertising",
        "refund",
        "cost",
    ]
    assert data["params"]["start"] == "2026-01-01" and data["params"]["end"] == "2026-01-31"
    assert len(data["params"]["adjustments"]) == 3

    custom_body = {
        **BODY,
        "skus": ["SKU-A"],
        "adjustments": [{"factor": "refund", "delta": "-20"}],
    }
    custom = client.post(BASE, json=custom_body, headers=finance)
    assert custom.status_code == 200, custom.text
    row = custom.json()["data"]["result"]["rows"][0]
    assert (row["factor"], row["delta"], row["direction"]) == ("refund", "-20", "decrease")
    assert row["adjustedProfit"] == "27.48"
    assert custom.json()["data"]["params"]["adjustments"] == [{"factor": "refund", "delta": "-20"}]

    detail = f"{BASE}/{data['id']}"
    explained = client.post(f"{detail}/explain", headers=buyer)
    assert explained.status_code == 200
    assert explained.json()["data"]["result"]["explanation"]["mode"] == "deterministic"
    assert "敏感性" in explained.json()["data"]["result"]["explanation"]["text"]
    page = client.get(BASE, params={"analysisType": "sensitivity"}, headers=finance)
    assert page.json()["data"]["total"] == 2
    refreshed = client.post(f"{detail}/refresh", headers=finance)
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.json()["data"]["versionNo"] == 2
    assert refreshed.json()["data"]["parentId"] == data["id"]
    forbidden = client.post(
        BASE, json={**BODY, "skus": ["SKU-A"]}, headers=api.login_headers("viewer")
    )
    assert forbidden.status_code == 403 and forbidden.json()["code"] == 40300


def test_sensitivity_validation_errors_before_fetch(p1_api, api: ApiHarness) -> None:
    """未知因素、非法数值、多余字段与无效类型均返回 400，且不调用 ERP。"""
    client, erp = p1_api
    headers = api.login_headers("planner")
    for body in (
        {**BODY, "adjustments": [{"factor": "unknown", "delta": "50"}]},
        {**BODY, "adjustments": [{"factor": "refund", "delta": "abc"}]},
        {**BODY, "adjustments": [{"factor": "refund", "delta": "NaN"}]},
        {**BODY, "adjustments": [{"factor": "refund", "delta": "1", "extra": 1}]},
        {**BODY, "adjustments": "refund"},
        {**BODY, "adjustments": [{"factor": "refund"}]},
        {**BODY, "start": None},
        {**BODY, "adjustments": [{"factor": "refund", "delta": "1"}] * 21},
    ):
        response = client.post(BASE, json=body, headers=headers)
        assert response.status_code == 400, body
        assert response.json()["code"] == 40000
    assert not erp.calls
    listed = client.get(BASE, params={"analysisType": "invalid"}, headers=headers)
    assert listed.status_code == 400
