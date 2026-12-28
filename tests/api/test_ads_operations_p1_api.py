"""广告与经营 P1 API 测试：下钻、诊断决策、可选解释、实验单审批与执行拒绝。"""

from __future__ import annotations

import logging

import pytest

from contexts.ads_operations.infrastructure.fake_ad_adapter import sample_ad_rows
from tests.api.api_support import ApiHarness

BASE = "/api/v1/ads-operations"


def _experiment_payload(key: str = "casual clothing") -> dict:
    return {
        "objectType": "keyword",
        "objectKey": key,
        "campaignId": "18224",
        "currentState": "ACOS 24%",
        "changeFactor": "bid",
        "primaryChange": "仅下调关键词竞价 10%",
        "primaryMetric": "acos",
        "guardrailMetrics": ["clicks", "attributed_orders"],
        "budgetCapCents": 30000,
        "stopLine": "点击连续 3 天下降 30%",
        "owner": "广告运营",
        "rollbackAction": "恢复原竞价",
        "reason": "降低无效花费，提升 ACOS 表现",
        "observationWindow": "观察 7 天，期间不做其他改动",
        "interferenceNotes": ["大促"],
    }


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


def _create_analysis(api: ApiHarness, headers: dict[str, str], **body) -> str:
    resp = api.client.post(f"{BASE}/analyses", json=body, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]["analysisId"]


class TestDecisionAndDrilldownApi:
    """下钻、决策与解释接口。"""

    def test_drilldown_decision_explain_and_rbac(
        self,
        api: ApiHarness,
        planner: dict[str, str],
        buyer: dict[str, str],
        viewer: dict[str, str],
        finance: dict[str, str],
    ) -> None:
        analysis_id = _create_analysis(
            api,
            planner,
            currency="USD",
            attributionWindowDays=7,
            campaignId="1001",
            storeId="1",
        )

        drill = api.client.post(
            f"{BASE}/analyses/{analysis_id}/drilldown",
            json={"dimension": "search-terms"},
            headers=buyer,
        )
        assert drill.status_code == 200, drill.text
        child = drill.json()["data"]
        assert child["kind"] == "drilldown"
        assert child["parentId"] == analysis_id
        assert child["query"]["dimension"] == "search-terms"
        assert child["query"]["currency"] == "USD"
        assert child["query"]["campaignId"] == "1001"
        assert any("重复相加" in note for note in child["notes"])

        decision = api.client.post(
            f"{BASE}/analyses/{analysis_id}/decision",
            json={"operatingMode": "boutique"},
            headers=buyer,
        )
        assert decision.status_code == 200, decision.text
        decision_data = decision.json()["data"]
        assert decision_data["kind"] == "decision"
        assert decision_data["sourceAnalysisId"] == analysis_id
        assert decision_data["diagnoses"][0]["currency"] == "USD"
        assert decision_data["operatingMode"]["mode"] == "boutique"
        assert decision_data["notes"]

        explain = api.client.post(
            f"{BASE}/analyses/{analysis_id}/explain", headers=buyer
        )
        assert explain.status_code == 200, explain.text
        explanation = explain.json()["data"]
        assert explanation["mode"] == "deterministic"
        assert explanation["analysisId"] == analysis_id
        assert "未启用 LLM 解释" in explanation["message"]

        # 角色越权与权限
        assert (
            api.client.post(
                f"{BASE}/analyses/{analysis_id}/drilldown",
                json={"dimension": "placement"},
                headers=viewer,
            ).status_code
            == 403
        )
        assert (
            api.client.post(
                f"{BASE}/analyses/{analysis_id}/decision", json={}, headers=finance
            ).status_code
            == 403
        )
        assert (
            api.client.post(
                f"{BASE}/analyses/{analysis_id}/explain", headers=finance
            ).status_code
            == 403
        )
        assert (
            api.client.post(
                f"{BASE}/analyses/{analysis_id}/explain"
            ).status_code
            == 401
        )

    def test_missing_parents_and_validation(
        self, api: ApiHarness, planner: dict[str, str]
    ) -> None:
        assert (
            api.client.post(
                f"{BASE}/analyses/ads-missing/drilldown",
                json={"dimension": "keywords"},
                headers=planner,
            ).status_code
            == 404
        )
        assert (
            api.client.post(
                f"{BASE}/analyses/ads-missing/decision", json={}, headers=planner
            ).status_code
            == 404
        )
        assert (
            api.client.post(
                f"{BASE}/analyses/ads-missing/explain", headers=planner
            ).status_code
            == 404
        )
        analysis_id = _create_analysis(api, planner)
        bad_dimension = api.client.post(
            f"{BASE}/analyses/{analysis_id}/drilldown",
            json={"dimension": "bad", "unknown": 1},
            headers=planner,
        )
        assert bad_dimension.status_code == 400
        bad_mode = api.client.post(
            f"{BASE}/analyses/{analysis_id}/decision",
            json={"operatingMode": "turbo"},
            headers=planner,
        )
        assert bad_mode.status_code == 400


class TestExperimentsApi:
    """ACC-036：单变量实验单（含停止线与回退动作等 8 要素）创建、列表/详情、审批与执行拒绝。"""

    def test_experiment_workflow_and_execute_rejection(
        self,
        api: ApiHarness,
        planner: dict[str, str],
        buyer: dict[str, str],
        viewer: dict[str, str],
        finance: dict[str, str],
    ) -> None:
        created_resp = api.client.post(
            f"{BASE}/experiments", json=_experiment_payload(), headers=buyer
        )
        assert created_resp.status_code == 200, created_resp.text
        created = created_resp.json()["data"]
        assert created["status"] == "pending_approval"
        assert created["experimentId"].startswith("exp-")
        assert created["guardrailMetrics"] == ["clicks", "attributed_orders"]
        assert created["observationLimits"]
        assert created["reason"] == "降低无效花费，提升 ACOS 表现"
        assert created["observationWindow"] == "观察 7 天，期间不做其他改动"
        exp_id = created["experimentId"]

        listing = api.client.get(f"{BASE}/experiments", headers=viewer)
        assert listing.status_code == 200, listing.text
        assert listing.json()["data"]["total"] == 1
        detail = api.client.get(f"{BASE}/experiments/{exp_id}", headers=viewer)
        assert detail.status_code == 200
        assert detail.json()["data"]["experimentId"] == exp_id

        # viewer 不能创建；buyer 不能审批；planner 审批通过
        assert (
            api.client.post(
                f"{BASE}/experiments", json=_experiment_payload(), headers=viewer
            ).status_code
            == 403
        )
        assert (
            api.client.post(
                f"{BASE}/experiments/{exp_id}/approve", json={}, headers=buyer
            ).status_code
            == 403
        )
        approved = api.client.post(
            f"{BASE}/experiments/{exp_id}/approve",
            json={"note": "同意执行观察"},
            headers=planner,
        )
        assert approved.status_code == 200, approved.text
        assert approved.json()["data"]["status"] == "approved"
        assert approved.json()["data"]["decidedBy"] == "planner"
        assert approved.json()["data"]["decisionNote"] == "同意执行观察"

        repeated = api.client.post(
            f"{BASE}/experiments/{exp_id}/approve", json={}, headers=planner
        )
        assert repeated.status_code == 409
        assert repeated.json()["code"] == 40900

        second_resp = api.client.post(
            f"{BASE}/experiments",
            json=_experiment_payload("hoodie"),
            headers=planner,
        )
        second_id = second_resp.json()["data"]["experimentId"]
        rejected = api.client.post(
            f"{BASE}/experiments/{second_id}/reject",
            json={"note": "暂不调整"},
            headers=planner,
        )
        assert rejected.status_code == 200
        assert rejected.json()["data"]["status"] == "rejected"

        pending_resp = api.client.post(
            f"{BASE}/experiments",
            json=_experiment_payload("tee"),
            headers=buyer,
        )
        pending_id = pending_resp.json()["data"]["experimentId"]
        pending_exec = api.client.post(
            f"{BASE}/experiments/{pending_id}/execute", headers=planner
        )
        assert pending_exec.status_code == 409
        assert pending_exec.json()["code"] == 40900
        assert "未审批" in pending_exec.json()["message"]

        approved_exec = api.client.post(
            f"{BASE}/experiments/{exp_id}/execute", headers=planner
        )
        assert approved_exec.status_code == 409
        assert approved_exec.json()["code"] == 40900
        assert "不执行" in approved_exec.json()["message"]
        assert "platform_never_executes" in approved_exec.json()["message"]

        assert (
            api.client.post(
                f"{BASE}/experiments/exp-missing/execute", headers=planner
            ).status_code
            == 404
        )
        assert (
            api.client.get(f"{BASE}/experiments/exp-missing", headers=viewer).status_code
            == 404
        )
        assert api.client.get(f"{BASE}/experiments", headers=finance).status_code == 403
        assert api.client.post(f"{BASE}/experiments", json={}).status_code == 401

    @pytest.mark.parametrize(
        "patch",
        [
            {"unknown": True},
            {"guardrailMetrics": []},
            {"budgetCapCents": -1},
            {"stopLine": ""},
            {"reason": ""},
            {"observationWindow": ""},
        ],
    )
    def test_experiment_validation_returns_400(
        self, api: ApiHarness, buyer: dict[str, str], patch: dict
    ) -> None:
        payload = {**_experiment_payload(), **patch}
        resp = api.client.post(f"{BASE}/experiments", json=payload, headers=buyer)
        assert resp.status_code == 400, resp.text

    @pytest.mark.parametrize("missing", ["reason", "observationWindow"])
    def test_experiment_missing_why_or_duration_returns_400(
        self, api: ApiHarness, buyer: dict[str, str], missing: str
    ) -> None:
        payload = _experiment_payload()
        payload.pop(missing)
        resp = api.client.post(f"{BASE}/experiments", json=payload, headers=buyer)
        assert resp.status_code == 400, resp.text


class TestExplainWithFakeLlm:
    """启用 LLM 配置时，解释经守卫替换无证据结论并保存。"""

    def test_explain_guard_and_no_repeat_call(self, tmp_path) -> None:
        class FakeExplainer:
            def __init__(self) -> None:
                self.calls = 0

            def explain(self, *, system_prompt: str, user_prompt: str) -> str:
                self.calls += 1
                assert "不得修改或新增任何数字" in system_prompt
                assert "规则引擎" in user_prompt
                return "该活动已证实有效，平台错误导致浪费。"

        fake = FakeExplainer()
        harness = ApiHarness(
            tmp_path,
            ads_explainer=fake,
            ads_llm_explanation_enabled=True,
        )
        harness.ads_traffic.rows = sample_ad_rows()
        try:
            headers = harness.login_headers("planner")
            analysis_id = _create_analysis(harness, headers)
            resp = harness.client.post(
                f"{BASE}/analyses/{analysis_id}/explain", headers=headers
            )
            assert resp.status_code == 200, resp.text
            data = resp.json()["data"]
            assert data["mode"] == "llm"
            assert data["guarded"] is True
            assert "已证实" not in data["text"]
            assert "平台错误" not in data["text"]
            assert "【待验证假设】" in data["text"]
            assert data["replacedClaims"]
            assert fake.calls == 1

            again = harness.client.post(
                f"{BASE}/analyses/{analysis_id}/explain", headers=headers
            )
            assert again.status_code == 200
            assert again.json()["data"]["mode"] == "llm"
            assert fake.calls == 1
            assert "不重复调用" in again.json()["data"]["message"]
        finally:
            harness.close()


class TestP2DecisionApi:
    """决策接口 P2 字段：预算上限、库存联合决策卡、品牌词分离、搜索词审核。"""

    def test_decision_with_p2_inputs(
        self, api: ApiHarness, buyer: dict[str, str]
    ) -> None:
        analysis_id = _create_analysis(api, buyer, currency="USD", attributionWindowDays=7)
        resp = api.client.post(
            f"{BASE}/analyses/{analysis_id}/decision",
            json={
                "operatingMode": "brand",
                "preAdContributionRate": 0.3,
                "availableDays": 5,
                "replenishEta": "2026-12-31",
                "asOf": "2026-12-20",
                "brandTerms": ["demobrand"],
                "searchTerms": ["demobrand shoes", "plain tee"],
                "competitorTerms": ["demobrand"],
                "restrictedTerms": ["cheat"],
                "productFitNotes": ["尺码需核对"]
            },
            headers=buyer,
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["operatingMode"]["mode"] == "brand"
        assert data["budgetCaps"][0]["budgetCapCents"] == 25500
        assert data["inventoryDecisionCard"]["stockoutRisk"] == "high"
        assert data["inventoryDecisionCard"]["owner"] == "广告运营"
        assert data["brandSeparation"]["applicable"] is True
        # sample_ad_rows 关键词不包含 demobrand，全部归入非品牌词
        assert data["brandSeparation"]["scopes"][0]["brand"] is None
        assert data["brandSeparation"]["scopes"][0]["nonBrand"] is not None
        review = data["searchTermReview"]
        assert review["status"] == "flagged"
        items = {item["term"]: item for item in review["items"]}
        assert "possible_competitor_trademark" in items["demobrand shoes"]["flags"]
        assert items["plain tee"]["status"] == "manual_review"

    def test_decision_p2_validation_returns_400(
        self, api: ApiHarness, buyer: dict[str, str]
    ) -> None:
        analysis_id = _create_analysis(api, buyer)
        bad_rate = api.client.post(
            f"{BASE}/analyses/{analysis_id}/decision",
            json={"preAdContributionRate": 1.5},
            headers=buyer,
        )
        assert bad_rate.status_code == 400
        bad_stock = api.client.post(
            f"{BASE}/analyses/{analysis_id}/decision",
            json={"availableStock": -1},
            headers=buyer,
        )
        assert bad_stock.status_code == 400


def test_explain_llm_failure_logs_warning_without_sensitive_data(
    tmp_path, caplog: pytest.LogCaptureFixture
) -> None:
    """模块四 LLM 异常降级产生 warning 日志：含 analysis_id 与异常类型，无敏感信息。"""

    class FailingExplainer:
        def explain(self, *, system_prompt: str, user_prompt: str) -> str:
            raise RuntimeError("ads-secret-token response-body-secret")

    harness = ApiHarness(
        tmp_path,
        ads_explainer=FailingExplainer(),
        ads_llm_explanation_enabled=True,
    )
    harness.ads_traffic.rows = sample_ad_rows()
    try:
        headers = harness.login_headers("planner")
        analysis_id = _create_analysis(harness, headers)
        with caplog.at_level(logging.WARNING):
            resp = harness.client.post(
                f"{BASE}/analyses/{analysis_id}/explain", headers=headers
            )
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["mode"] == "deterministic"
        assert data["degraded"] is True

        warnings = [
            record for record in caplog.records if record.levelno == logging.WARNING
        ]
        assert warnings
        text = "\n".join(record.getMessage() for record in warnings)
        assert analysis_id in text
        assert "RuntimeError" in text
        assert "ads-secret-token" not in caplog.text
        assert "response-body-secret" not in caplog.text
    finally:
        harness.close()
