"""利润与对账 P2 HTTP 契约测试（FR-054/055/056，离线）。"""

from datetime import date
from decimal import Decimal
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from contexts.profit_recon.domain.models import (
    AccountReceivable,
    HistoricalFx,
    OrderEconomics,
    SalesOrder,
)
from contexts.profit_recon.infrastructure.fake_data_adapter import FakeProfitErpAdapter
from contexts.profit_recon.interface.dependencies import ProfitReconContainer
from tests.api.api_support import ApiHarness

BASE = "/api/v1/profit-recon/analyses"
BODY = {
    "analysisType": "reconciliation",
    "skus": ["SKU-A"],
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


def _erp() -> FakeProfitErpAdapter:
    day = date(2026, 1, 5)
    return FakeProfitErpAdapter(
        orders=[
            SalesOrder(
                "501", "SO-1", "USD", day, OrderEconomics(2056, 308, 0, 1748, 7000), sku="SKU-A"
            )
        ],
        fx_by_order={"501": HistoricalFx(Decimal("7"), day, "order_economics")},
        receivables=[AccountReceivable("9001", "SO-1", "USD", Decimal("20.50"), "sales-orders")],
    )


@pytest.fixture
def p2_api(api: ApiHarness):
    """装配 Fake ERP 与无模型确定性解释模式。"""
    erp = _erp()
    container = ProfitReconContainer(
        api.settings, api.session_factory, erp=erp, today=lambda: date(2026, 1, 31)
    )
    with TestClient(
        create_app(api.settings, session_factory=api.session_factory, profit_recon=container)
    ) as client:
        yield client, erp


def test_p2_result_confirm_and_refresh_flow(p2_api, api: ApiHarness) -> None:
    """对账结果带假设与模型边界；按假设键确认；回刷返回详细变化。"""
    client, erp = p2_api
    finance = api.login_headers("finance")
    buyer = api.login_headers("buyer")
    created = client.post(BASE, json=BODY, headers=finance)
    assert created.status_code == 200, created.text
    data = created.json()["data"]
    result = data["result"]
    assert result["modelBoundary"]["readOnly"] is True
    assert result["modelBoundary"]["canModifyRefund"] is False
    assert "statement" in result["modelBoundary"]
    assert len(result["assumptions"]) == 1
    key = result["assumptions"][0]["assumptionKey"]
    detail = f"{BASE}/{data['id']}"

    unknown = client.post(
        f"{detail}/confirm",
        json={"confirmedHypothesisKeys": [key, "missing"]},
        headers=finance,
    )
    assert unknown.status_code == 400 and unknown.json()["code"] == 40000
    forbidden = client.post(
        f"{detail}/confirm", json={"confirmedHypothesisKeys": [key]}, headers=buyer
    )
    assert forbidden.status_code == 403
    confirmed = client.post(
        f"{detail}/confirm",
        json={"note": "已核实", "confirmedHypothesisKeys": [key]},
        headers=finance,
    )
    assert confirmed.status_code == 200, confirmed.text
    confirmed_result = confirmed.json()["data"]["result"]
    assert confirmed_result["assumptions"][0]["status"] == "confirmed"
    assert confirmed_result["confirmation"]["confirmedHypothesisKeys"] == [key]

    explained = client.post(f"{detail}/explain", headers=buyer)
    assert explained.status_code == 200
    explanation = explained.json()["data"]["result"]["explanation"]
    assert explanation["mode"] == "deterministic"
    assert explanation["guarded"] is False
    assert "orderSn:SO-1" in explanation["evidenceRefs"]
    assert explanation["assumptionKeys"] == [key]
    assert "待验证假设" in explanation["text"]

    erp.receivables = [AccountReceivable("9001", "SO-1", "USD", Decimal("20.56"), "sales-orders")]
    refreshed = client.post(f"{detail}/refresh", headers=finance)
    assert refreshed.status_code == 200, refreshed.text
    comparison = refreshed.json()["data"]["result"]["refreshComparison"]
    assert comparison["caliberVersion"] == "recon-v1"
    assert comparison["rowsChanged"][0]["orderSn"] == "SO-1"
    assert {item["key"]: item for item in comparison["changes"]}["difference"]["delta"] == "-1"


def test_explain_guard_via_api_and_confirm_validation(api: ApiHarness) -> None:
    """模型解释经守卫替换；确认请求未知字段/非法类型返回 400。"""
    erp = _erp()
    llm = Mock()
    llm.chat.return_value = "差异 0.06 美元。由于平台错误导致应收偏低，平台多收费。"
    container = ProfitReconContainer(api.settings, api.session_factory, erp=erp, llm=llm)
    with TestClient(
        create_app(api.settings, session_factory=api.session_factory, profit_recon=container)
    ) as client:
        headers = api.login_headers("finance")
        data = client.post(BASE, json=BODY, headers=headers).json()["data"]
        path = f"{BASE}/{data['id']}"
        assert (
            client.post(f"{path}/confirm", json={"actor": "x"}, headers=headers).status_code == 400
        )
        bad_type = client.post(
            f"{path}/confirm", json={"confirmedHypothesisKeys": "not-a-list"}, headers=headers
        )
        assert bad_type.status_code == 400
        explained = client.post(f"{path}/explain", headers=headers)
        assert explained.status_code == 200
        explanation = explained.json()["data"]["result"]["explanation"]
        assert explanation["mode"] == "llm" and explanation["guarded"] is True
        assert "平台错误" in explanation["replacedClaims"]
        assert "平台错误" not in explanation["text"] and "平台多收费" not in explanation["text"]
        assert "待验证假设" in explanation["text"]
        llm.chat.assert_called_once()
