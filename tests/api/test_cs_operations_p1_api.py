"""模块五 P1 API 测试：退货根因 / 服装尺码 / 合规预审（本地演示数据，不触网）。"""

from __future__ import annotations

import pytest

from tests.api.api_support import ApiHarness

BASE = "/api/v1/cs-operations"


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


ROOT_CAUSE_PAYLOAD = {
    "style": "基础圆领 T 恤",
    "size": "M",
    "batch": "B2026-01",
    "site": "US",
    "returnedQty": 30,
    "fulfilledQty": 200,
    "reasonLabels": [
        {"reason": "偏小", "count": 18},
        {"reason": "破损", "count": 5},
        {"reason": "不喜欢", "count": 7},
    ],
    "reviewQuotes": ["M 码明显偏小，平时穿 M 这次穿不上"],
    "inspectionRecords": ["同批实测胸围比尺码表小 3cm"],
    "asOf": "2027-01-01",
}

SIZING_PAYLOAD = {
    "style": "基础圆领 T 恤",
    "size": "M",
    "returnedQty": 30,
    "fulfilledQty": 200,
    "sizeChartVersion": "v2",
    "measuredVersion": "v3",
    "descriptionVersion": "v2",
    "buyerReason": "偏小",
    "chartMeasureCm": "100",
    "actualMeasureCm": "96",
    "asOf": "2027-01-01",
}

PRECHECK_PAYLOAD = {
    "productName": "K87 机械键盘",
    "category": "3c",
    "salesRegions": ["US", "EU"],
    "features": ["wireless", "battery"],
    "materials": [
        {"key": "fcc", "name": "FCC 认证证书", "status": "provided", "source": "供应商"}
    ],
    "asOf": "2027-01-01",
}


def test_p1_api_auth_and_permission_matrix(
    api: ApiHarness,
    buyer: dict[str, str],
    viewer: dict[str, str],
    finance: dict[str, str],
) -> None:
    """401 未登录；viewer/finance 不可发起 P1 分析。"""
    assert api.client.post(f"{BASE}/returns/root-cause", json=ROOT_CAUSE_PAYLOAD).status_code == 401
    for path, payload in (
        ("/returns/root-cause", ROOT_CAUSE_PAYLOAD),
        ("/sizing/case", SIZING_PAYLOAD),
        ("/compliance/precheck", PRECHECK_PAYLOAD),
    ):
        assert api.client.post(f"{BASE}{path}", json=payload, headers=viewer).status_code == 403
        assert api.client.post(f"{BASE}{path}", json=payload, headers=finance).status_code == 403
        assert api.client.post(f"{BASE}{path}", json=payload, headers=buyer).status_code == 200


def test_return_root_cause_api(api: ApiHarness, buyer: dict[str, str]) -> None:
    """FR-075：切分结论、主因占比、证据链与边界说明；非法载荷 400。"""
    resp = api.client.post(f"{BASE}/returns/root-cause", json=ROOT_CAUSE_PAYLOAD, headers=buyer)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["kind"] == "return_root_cause"
    assert data["dominantReason"] == "偏小"
    assert data["dominantShare"] == "0.6"
    assert data["rate"]["rate"] == "0.15"
    assert data["evidenceChain"]
    assert any("实测" in text for text in data["evidenceChain"][0]["evidence"])
    assert "不能从一个差评直接归因整个供应商质量" in "".join(data["cautions"])
    assert data["analysisId"]

    invalid = api.client.post(
        f"{BASE}/returns/root-cause",
        json={**ROOT_CAUSE_PAYLOAD, "reasonLabels": [{"reason": "偏小", "count": -1}]},
        headers=buyer,
    )
    assert invalid.status_code == 400
    unknown = api.client.post(
        f"{BASE}/returns/root-cause",
        json={**ROOT_CAUSE_PAYLOAD, "unknownField": 1},
        headers=buyer,
    )
    assert unknown.status_code == 400


def test_sizing_case_api(api: ApiHarness, buyer: dict[str, str]) -> None:
    """FR-085：版本不一致时标注问题、经营审批提示与取证卡。"""
    resp = api.client.post(f"{BASE}/sizing/case", json=SIZING_PAYLOAD, headers=buyer)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["kind"] == "sizing_case"
    assert data["consistent"] is False
    assert data["consistencyIssues"]
    assert data["listingChangeRequired"] is True
    assert data["listingNeedsOpsApproval"] is True
    assert "运营审批" in data["draftText"]
    labels = [item["label"] for item in data["evidenceCard"]]
    assert "尺码表版本" in labels and "实测尺寸版本" in labels

    missing = api.client.post(
        f"{BASE}/sizing/case", json={"style": "x"}, headers=buyer
    )
    assert missing.status_code == 400


def test_compliance_precheck_api(
    api: ApiHarness, planner: dict[str, str], buyer: dict[str, str]
) -> None:
    """FR-087：材料清单、缺失标注、确认人与时限；「不足」有效；空地区 400。"""
    resp = api.client.post(f"{BASE}/compliance/precheck", json=PRECHECK_PAYLOAD, headers=planner)
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["kind"] == "compliance_precheck"
    assert [item["key"] for item in data["requirements"]] == ["fcc", "ce"]
    ce = next(item for item in data["requirements"] if item["key"] == "ce")
    assert ce["status"] == "missing"
    assert data["requirements"][0]["ruleSource"] == "compliance_policy.md"
    assert "CE 认证" in data["missingItems"]
    assert data["conclusionStatus"] == "insufficient"
    assert data["confirmer"]
    assert data["dueDate"] == "2027-01-08"
    notes = "".join(data["notes"])
    assert "不自行宣告认证通过" in notes

    bad = api.client.post(
        f"{BASE}/compliance/precheck",
        json={**PRECHECK_PAYLOAD, "salesRegions": []},
        headers=buyer,
    )
    assert bad.status_code == 400


def test_p1_history_lists_new_kinds(
    api: ApiHarness, buyer: dict[str, str], viewer: dict[str, str]
) -> None:
    """P1 新分析类型进入历史列表与详情。"""
    created = api.client.post(f"{BASE}/compliance/precheck", json=PRECHECK_PAYLOAD, headers=buyer)
    assert created.status_code == 200
    analysis_id = created.json()["data"]["analysisId"]
    listing = api.client.get(f"{BASE}/analyses?kind=compliance_precheck", headers=viewer)
    assert listing.status_code == 200
    assert listing.json()["data"]["total"] == 1
    detail = api.client.get(f"{BASE}/analyses/{analysis_id}", headers=viewer)
    assert detail.status_code == 200
    assert detail.json()["data"]["result"]["conclusionStatus"] == "insufficient"
