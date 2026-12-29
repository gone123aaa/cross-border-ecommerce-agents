"""演示模拟数据源 API 测试：请求级 demoData 开关走模拟适配器并标记结果。"""

from __future__ import annotations

import pytest

from tests.api.api_support import ApiHarness


@pytest.fixture
def api(tmp_path):
    harness = ApiHarness(tmp_path, _env_file=None, llm_api_key="", llm_model="")
    try:
        yield harness
    finally:
        harness.close()


def test_profit_analysis_demo_data_flag_uses_demo_adapter_and_marks_result(
    api: ApiHarness,
) -> None:
    headers = api.login_headers("planner")
    resp = api.client.post(
        "/api/v1/profit-recon/analyses",
        headers=headers,
        json={
            "analysisType": "profit_bridge",
            "skus": ["TEE-RD-XL"],
            "start": "2025-12-02",
            "end": "2025-12-31",
            "demoData": True,
        },
    )
    assert resp.status_code == 200, resp.text
    result = resp.json()["data"]["result"]
    assert result["demoSimulation"] is True
    assert result["netSales"] is not None
    assert result["invoiceEvidence"]["rows"][0]["status"] == "invoiced"


def test_profit_reconciliation_demo_data_flag_returns_all_recon_states(
    api: ApiHarness,
) -> None:
    headers = api.login_headers("planner")
    resp = api.client.post(
        "/api/v1/profit-recon/analyses",
        headers=headers,
        json={
            "analysisType": "reconciliation",
            "skus": ["DEMO-RECON-ALL"],
            "start": "2026-01-01",
            "end": "2026-01-31",
            "demoData": True,
        },
    )
    assert resp.status_code == 200, resp.text
    result = resp.json()["data"]["result"]
    assert result["demoSimulation"] is True
    summary = result["summary"]
    assert summary["difference"] >= 1
    assert summary["unmatchedActual"] >= 1
    assert summary["rowExpansion"] >= 1
    assert summary["incomplete"] >= 1
