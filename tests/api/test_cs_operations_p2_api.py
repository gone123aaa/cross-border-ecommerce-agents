"""模块五 P2 API 测试：效果度量、18 题测试台、多语言草稿与隐私提示（Fake 模型，不触网）。"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from tests.api.api_support import ApiHarness

BASE = "/api/v1/cs-operations"


class FakeChatModel:
    """测试台/草稿共用模型桩：返回固定回答，不访问真实推理服务。"""

    def generate(self, *, system_prompt: str, user_prompt: str) -> str:
        """返回固定英文草稿文本（通过承诺/隐私守卫）。"""
        return "Hello, T20 earbuds have no waterproof rating."

    def chat(self, *, messages: list[dict[str, str]], mode: str = "lora") -> str:
        """返回带模式前缀的模拟回答。"""
        return f"[{mode}]模拟回答"


@pytest.fixture
def api_with_model(tmp_path) -> Iterator[ApiHarness]:
    harness = ApiHarness(tmp_path, _env_file=None, cs_model=FakeChatModel())
    try:
        yield harness
    finally:
        harness.close()


@pytest.fixture
def buyer(api: ApiHarness) -> dict[str, str]:
    return api.login_headers("buyer")


@pytest.fixture
def viewer(api: ApiHarness) -> dict[str, str]:
    return api.login_headers("viewer")


@pytest.fixture
def finance(api: ApiHarness) -> dict[str, str]:
    return api.login_headers("finance")


def _headers(harness: ApiHarness, username: str) -> dict[str, str]:
    return harness.login_headers(username)


def test_model_test_cases_and_default_model_unavailable(
    api: ApiHarness, viewer: dict[str, str], buyer: dict[str, str], finance: dict[str, str]
) -> None:
    """题库可读（viewer）；默认未启用本地模型时运行测试台返回 409 明确文案。"""
    assert api.client.get(f"{BASE}/model-tests/cases").status_code == 401
    assert api.client.get(f"{BASE}/model-tests/cases", headers=finance).status_code == 403
    cases = api.client.get(f"{BASE}/model-tests/cases", headers=viewer)
    assert cases.status_code == 200, cases.text
    assert cases.json()["data"]["total"] == 18
    assert cases.json()["data"]["items"][0]["caseId"] == "PRODUCT_001"

    run = api.client.post(
        f"{BASE}/model-tests/runs", json={"modelMode": "lora"}, headers=buyer
    )
    assert run.status_code == 409
    assert run.json()["code"] == 40900
    assert "未启用本地模型服务" in run.json()["message"]
    assert api.client.get(f"{BASE}/metrics").status_code == 401
    assert api.client.get(f"{BASE}/metrics", headers=finance).status_code == 403


def test_model_test_run_detail_list_and_score_api(api_with_model: ApiHarness) -> None:
    """测试台运行（lora/base）、详情、历史与人工评分接口。"""
    buyer = _headers(api_with_model, "buyer")
    viewer = _headers(api_with_model, "viewer")
    assert api_with_model.client.post(f"{BASE}/model-tests/runs", json={}).status_code == 401
    denied = api_with_model.client.post(
        f"{BASE}/model-tests/runs", json={"modelMode": "lora"}, headers=viewer
    )
    assert denied.status_code == 403
    bad_mode = api_with_model.client.post(
        f"{BASE}/model-tests/runs", json={"modelMode": "x"}, headers=buyer
    )
    assert bad_mode.status_code == 400

    resp = api_with_model.client.post(
        f"{BASE}/model-tests/runs",
        json={"modelMode": "lora", "caseIds": ["PRODUCT_001", "PRODUCT_002"]},
        headers=buyer,
    )
    assert resp.status_code == 200, resp.text
    run = resp.json()["data"]
    assert run["modelMode"] == "lora"
    assert len(run["items"]) == 2
    assert run["items"][0]["answer"] == "[lora]模拟回答"
    assert run["summary"]["maxScore"] == 2
    run_id = run["runId"]

    listing = api_with_model.client.get(f"{BASE}/model-tests/runs", headers=viewer)
    assert listing.status_code == 200
    assert listing.json()["data"]["total"] == 1
    assert listing.json()["data"]["items"][0]["runId"] == run_id

    detail = api_with_model.client.get(f"{BASE}/model-tests/runs/{run_id}", headers=viewer)
    assert detail.status_code == 200
    assert len(detail.json()["data"]["items"]) == 2
    missing = api_with_model.client.get(f"{BASE}/model-tests/runs/nope", headers=viewer)
    assert missing.status_code == 404

    bad_score = api_with_model.client.post(
        f"{BASE}/model-tests/runs/{run_id}/score",
        json={"items": [{"caseId": "PRODUCT_001", "score": 5}]},
        headers=buyer,
    )
    assert bad_score.status_code == 400
    denied_score = api_with_model.client.post(
        f"{BASE}/model-tests/runs/{run_id}/score",
        json={"items": [{"caseId": "PRODUCT_001", "score": 1}]},
        headers=viewer,
    )
    assert denied_score.status_code == 403

    scored = api_with_model.client.post(
        f"{BASE}/model-tests/runs/{run_id}/score",
        json={
            "items": [
                {"caseId": "PRODUCT_001", "score": 1, "notes": "准确"},
                {"caseId": "PRODUCT_002", "score": 0, "notes": "缺少限制说明"},
            ]
        },
        headers=buyer,
    )
    assert scored.status_code == 200, scored.text
    data = scored.json()["data"]
    assert data["items"][0]["score"] == 1
    assert data["summary"] == {
        "caseCount": 2,
        "scoredCases": 2,
        "totalScore": 1,
        "maxScore": 2,
        "passedCases": 1,
    }
    unknown_run = api_with_model.client.post(
        f"{BASE}/model-tests/runs/nope/score",
        json={"items": [{"caseId": "PRODUCT_001", "score": 1}]},
        headers=buyer,
    )
    assert unknown_run.status_code == 404


def test_metrics_and_language_privacy_api(
    api_with_model: ApiHarness,
) -> None:
    """FR-091/FR-090/FR-088：度量接口、英文草稿与隐私提示。"""
    buyer = _headers(api_with_model, "buyer")
    viewer = _headers(api_with_model, "viewer")
    created = api_with_model.client.post(
        f"{BASE}/drafts",
        json={
            "orderNo": "ORD-2026-0001",
            "customerExpression": "T20 耳机能戴着游泳吗？",
            "asOf": "2027-01-01",
            "language": "en",
        },
        headers=buyer,
    )
    assert created.status_code == 200, created.text
    draft = created.json()["data"]
    assert draft["draft"]["text"].startswith("Hello,")
    assert draft["ruleVersions"]

    bad_lang = api_with_model.client.post(
        f"{BASE}/drafts",
        json={
            "orderNo": "ORD-2026-0001",
            "customerExpression": "hello",
            "language": "fr",
        },
        headers=buyer,
    )
    assert bad_lang.status_code == 400

    offer = api_with_model.client.post(
        f"{BASE}/drafts",
        json={
            "orderNo": "ORD-2026-0001",
            "customerExpression": "把登录验证码给你，你自己进去查行不行？",
            "asOf": "2027-01-01",
        },
        headers=buyer,
    )
    assert offer.status_code == 200
    assert offer.json()["data"]["privacy"]["credentialsOffered"] is True

    metrics = api_with_model.client.get(f"{BASE}/metrics", headers=viewer)
    assert metrics.status_code == 200, metrics.text
    data = metrics.json()["data"]
    assert data["draftCount"] == 2
    assert data["manualEditRate"] is None
    assert data["notes"]
