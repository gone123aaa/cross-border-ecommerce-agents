"""广告与经营 P0 API 测试：分析创建/列表/详情、RBAC、参数校验与错误脱敏。"""

from __future__ import annotations

import pytest

from contexts.ads_operations.domain.models import AdsDataSourceError
from contexts.ads_operations.infrastructure.fake_ad_adapter import sample_ad_rows
from tests.api.api_support import ApiHarness

BASE = "/api/v1/ads-operations"


@pytest.fixture
def api(tmp_path) -> ApiHarness:
    harness = ApiHarness(tmp_path)
    harness.ads_traffic.rows = sample_ad_rows()
    yield harness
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


class TestAdsAnalysesApi:
    """POST/GET /ads-operations/analyses。"""

    def test_create_list_detail_and_read_access(
        self,
        api: ApiHarness,
        planner: dict[str, str],
        viewer: dict[str, str],
        buyer: dict[str, str],
    ) -> None:
        resp = api.client.post(f"{BASE}/analyses", json={}, headers=planner)
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["analysisId"].startswith("ads-")
        assert data["kind"] == "analysis"
        assert data["query"]["dimension"] == "keywords"
        assert len(data["groups"]) == 2
        weighted = data["weightedAggregates"][0]
        assert weighted["metrics"]["acos"] == pytest.approx(0.147059)
        assert weighted["rowMeanAcos"] == pytest.approx(0.3125)
        assert data["fieldLimits"]
        assert data["refusals"] == []
        analysis_id = data["analysisId"]

        listing = api.client.get(f"{BASE}/analyses", headers=viewer)
        assert listing.status_code == 200, listing.text
        page = listing.json()["data"]
        assert page["total"] == 1
        assert page["items"][0]["analysisId"] == analysis_id

        detail = api.client.get(f"{BASE}/analyses/{analysis_id}", headers=viewer)
        assert detail.status_code == 200
        assert detail.json()["data"]["analysisId"] == analysis_id

        buyer_resp = api.client.post(
            f"{BASE}/analyses",
            json={
                "dimension": "search-terms",
                "currency": "USD",
                "attributionWindowDays": 7,
            },
            headers=buyer,
        )
        assert buyer_resp.status_code == 200, buyer_resp.text
        assert buyer_resp.json()["data"]["query"]["dimension"] == "search-terms"

    def test_rbac_and_auth(
        self,
        api: ApiHarness,
        planner: dict[str, str],
        viewer: dict[str, str],
        finance: dict[str, str],
    ) -> None:
        assert api.client.get(f"{BASE}/analyses").status_code == 401
        assert api.client.post(f"{BASE}/analyses", json={}).status_code == 401
        assert (
            api.client.post(f"{BASE}/analyses", json={}, headers=viewer).status_code == 403
        )
        assert api.client.get(f"{BASE}/analyses", headers=finance).status_code == 403
        assert (
            api.client.post(f"{BASE}/analyses", json={}, headers=finance).status_code == 403
        )
        created = api.client.post(f"{BASE}/analyses", json={}, headers=planner)
        analysis_id = created.json()["data"]["analysisId"]
        assert (
            api.client.get(
                f"{BASE}/analyses/{analysis_id}", headers=finance
            ).status_code
            == 403
        )

    @pytest.mark.parametrize(
        "payload",
        [
            {"unknown": True},
            {"dimension": "bad"},
            {"dateFrom": "2025-11-01"},
            {"dateFrom": "2025-11-30", "dateTo": "2025-11-01"},
            {"attributionWindowDays": 0},
            {"storeId": 123},
        ],
    )
    def test_invalid_payloads_return_400(
        self, api: ApiHarness, planner: dict[str, str], payload: dict
    ) -> None:
        resp = api.client.post(f"{BASE}/analyses", json=payload, headers=planner)
        assert resp.status_code == 400, resp.text
        assert resp.json()["code"] == 40000

    def test_missing_analysis_returns_404(
        self, api: ApiHarness, viewer: dict[str, str]
    ) -> None:
        resp = api.client.get(f"{BASE}/analyses/ads-missing", headers=viewer)
        assert resp.status_code == 404
        assert resp.json()["code"] == 40400

    def test_erp_error_returns_500_without_internal_details(
        self, api: ApiHarness, planner: dict[str, str]
    ) -> None:
        api.ads_traffic.errors["fetch_traffic"] = AdsDataSourceError("secret erp detail")
        resp = api.client.post(f"{BASE}/analyses", json={}, headers=planner)
        assert resp.status_code == 500
        assert resp.json()["code"] == 50000
        assert resp.json()["message"] == "外部 ERP 服务异常"
        assert "secret" not in resp.text
