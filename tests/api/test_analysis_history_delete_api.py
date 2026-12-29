"""分析历史删除 API 测试：广告与利润分析历史逐条删除、级联与权限（不触网）。"""

from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from contexts.ads_operations.infrastructure.fake_ad_adapter import sample_ad_rows
from contexts.profit_recon.domain.models import SalesOrder
from contexts.profit_recon.infrastructure.fake_data_adapter import FakeProfitErpAdapter
from contexts.profit_recon.interface.dependencies import ProfitReconContainer
from tests.api.api_support import ApiHarness

ADS_BASE = "/api/v1/ads-operations"
PROFIT_BASE = "/api/v1/profit-recon/analyses"
PROFIT_BODY = {
    "analysisType": "profit_bridge",
    "skus": ["SKU"],
    "start": "2026-01-01",
    "end": "2026-01-31",
}


@pytest.fixture
def api(tmp_path) -> ApiHarness:
    harness = ApiHarness(tmp_path, _env_file=None, llm_api_key="", llm_model="")
    harness.ads_traffic.rows = sample_ad_rows()
    try:
        yield harness
    finally:
        harness.close()


@pytest.fixture
def planner(api: ApiHarness) -> dict[str, str]:
    return api.login_headers("planner")


@pytest.fixture
def buyer(api: ApiHarness) -> dict[str, str]:
    return api.login_headers("buyer")


@pytest.fixture
def viewer(api: ApiHarness) -> dict[str, str]:
    return api.login_headers("viewer")


@pytest.fixture
def finance(api: ApiHarness) -> dict[str, str]:
    return api.login_headers("finance")


def _experiment_payload() -> dict:
    """构造最小合法实验单载荷（用于验证分析删除不影响实验单）。"""
    return {
        "objectType": "keyword",
        "objectKey": "casual clothing",
        "campaignId": "18224",
        "currentState": "ACOS 24%",
        "changeFactor": "bid",
        "primaryChange": "仅下调关键词竞价 10%",
        "primaryMetric": "acos",
        "guardrailMetrics": ["clicks"],
        "budgetCapCents": 30000,
        "stopLine": "点击连续 3 天下降 30%",
        "owner": "广告运营",
        "rollbackAction": "恢复原竞价",
        "reason": "降低无效花费，提升 ACOS 表现",
        "observationWindow": "观察 7 天，期间不做其他改动",
        "interferenceNotes": ["大促"],
    }


def _create_ads_analysis(api: ApiHarness, headers: dict[str, str]) -> str:
    resp = api.client.post(f"{ADS_BASE}/analyses", json={}, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]["analysisId"]


def test_ads_delete_analysis_cascades_children_and_keeps_experiment(
    api: ApiHarness,
    planner: dict[str, str],
    buyer: dict[str, str],
    viewer: dict[str, str],
    finance: dict[str, str],
) -> None:
    """广告分析删除：仅 planner；级联下钻/决策子记录；实验单与其他分析保留；404/401/403。"""
    root_id = _create_ads_analysis(api, planner)
    drill = api.client.post(
        f"{ADS_BASE}/analyses/{root_id}/drilldown",
        json={"dimension": "search-terms"},
        headers=planner,
    )
    assert drill.status_code == 200, drill.text
    drill_id = drill.json()["data"]["analysisId"]
    decision = api.client.post(
        f"{ADS_BASE}/analyses/{root_id}/decision", json={}, headers=planner
    )
    assert decision.status_code == 200, decision.text
    decision_id = decision.json()["data"]["analysisId"]
    other_id = _create_ads_analysis(api, planner)
    experiment = api.client.post(
        f"{ADS_BASE}/experiments", json=_experiment_payload(), headers=planner
    )
    assert experiment.status_code == 200, experiment.text

    assert api.client.delete(f"{ADS_BASE}/analyses/{root_id}").status_code == 401
    for headers in (buyer, viewer, finance):
        denied = api.client.delete(f"{ADS_BASE}/analyses/{root_id}", headers=headers)
        assert denied.status_code == 403, denied.text
        assert denied.json()["code"] == 40300
    # 越权请求不改变记录
    assert (
        api.client.get(f"{ADS_BASE}/analyses/{root_id}", headers=planner).status_code
        == 200
    )
    missing = api.client.delete(f"{ADS_BASE}/analyses/analysis-missing", headers=planner)
    assert missing.status_code == 404 and missing.json()["code"] == 40400

    deleted = api.client.delete(f"{ADS_BASE}/analyses/{root_id}", headers=planner)
    assert deleted.status_code == 200, deleted.text
    data = deleted.json()["data"]
    assert data["analysisId"] == root_id
    assert data["deleted"] is True
    assert set(data["deletedIds"]) == {root_id, drill_id, decision_id}
    assert data["deletedCount"] == 3
    for removed in (root_id, drill_id, decision_id):
        assert (
            api.client.get(f"{ADS_BASE}/analyses/{removed}", headers=planner).status_code
            == 404
        )
    assert (
        api.client.get(f"{ADS_BASE}/analyses/{other_id}", headers=planner).status_code
        == 200
    )
    history = api.client.get(f"{ADS_BASE}/analyses", headers=planner).json()["data"]
    assert history["total"] == 1
    assert history["items"][0]["analysisId"] == other_id
    experiments = api.client.get(f"{ADS_BASE}/experiments", headers=planner).json()["data"]
    assert experiments["total"] == 1
    again = api.client.delete(f"{ADS_BASE}/analyses/{root_id}", headers=planner)
    assert again.status_code == 404

    # 删除子记录只删子树：重建父+子后删子，父仍在
    parent_id = _create_ads_analysis(api, planner)
    child = api.client.post(
        f"{ADS_BASE}/analyses/{parent_id}/decision", json={}, headers=planner
    ).json()["data"]["analysisId"]
    child_delete = api.client.delete(f"{ADS_BASE}/analyses/{child}", headers=planner)
    assert child_delete.status_code == 200, child_delete.text
    assert child_delete.json()["data"]["deletedIds"] == [child]
    assert (
        api.client.get(f"{ADS_BASE}/analyses/{parent_id}", headers=planner).status_code
        == 200
    )


@pytest.fixture
def profit_api(api: ApiHarness):
    """装配临时库、Fake ERP 与无模型解释模式。"""
    erp = FakeProfitErpAdapter(
        orders=[SalesOrder("1", "SO-1", "USD", date(2026, 1, 6))]
    )
    container = ProfitReconContainer(
        api.settings, api.session_factory, erp=erp, today=lambda: date(2024, 2, 29)
    )
    with TestClient(
        create_app(
            api.settings, session_factory=api.session_factory, profit_recon=container
        )
    ) as client:
        yield client


def test_profit_delete_analysis_cascades_version_chain_and_permissions(
    profit_api: TestClient,
    api: ApiHarness,
    planner: dict[str, str],
    buyer: dict[str, str],
    viewer: dict[str, str],
    finance: dict[str, str],
) -> None:
    """利润分析删除：仅 planner；删除任一版本级联整条回刷版本链；其他链保留；404/401/403。"""
    client = profit_api
    root = client.post(PROFIT_BASE, json=PROFIT_BODY, headers=planner)
    assert root.status_code == 200, root.text
    root_id = root.json()["data"]["id"]
    v2_id = client.post(f"{PROFIT_BASE}/{root_id}/refresh", headers=planner).json()[
        "data"
    ]["id"]
    v3_id = client.post(f"{PROFIT_BASE}/{v2_id}/refresh", headers=planner).json()[
        "data"
    ]["id"]
    other = client.post(PROFIT_BASE, json=PROFIT_BODY, headers=planner).json()["data"]["id"]

    assert client.delete(f"{PROFIT_BASE}/{root_id}").status_code == 401
    for headers in (buyer, viewer, finance):
        denied = client.delete(f"{PROFIT_BASE}/{root_id}", headers=headers)
        assert denied.status_code == 403, denied.text
        assert denied.json()["code"] == 40300
    assert client.get(f"{PROFIT_BASE}/{root_id}", headers=planner).status_code == 200
    missing = client.delete(f"{PROFIT_BASE}/missing", headers=planner)
    assert missing.status_code == 404 and missing.json()["code"] == 40400

    # 删除中间版本 v2：整条链（root/v2/v3）一并删除
    deleted = client.delete(f"{PROFIT_BASE}/{v2_id}", headers=planner)
    assert deleted.status_code == 200, deleted.text
    data = deleted.json()["data"]
    assert data["analysisId"] == v2_id
    assert data["deleted"] is True
    assert set(data["deletedIds"]) == {root_id, v2_id, v3_id}
    assert data["deletedCount"] == 3
    for removed in (root_id, v2_id, v3_id):
        assert client.get(f"{PROFIT_BASE}/{removed}", headers=planner).status_code == 404
    assert client.get(f"{PROFIT_BASE}/{other}", headers=planner).status_code == 200
    history = client.get(PROFIT_BASE, headers=planner).json()["data"]
    assert history["total"] == 1 and history["items"][0]["id"] == other
    again = client.delete(f"{PROFIT_BASE}/{v2_id}", headers=planner)
    assert again.status_code == 404
