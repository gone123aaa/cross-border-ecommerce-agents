"""选品调研 API 测试：RBAC、参数校验、分页、404、各执行路径与落库内容（全离线 Fake）。"""

from __future__ import annotations

import itertools
import json
import threading
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from contexts.product_research.application.dto import ExecutionPath
from contexts.product_research.application.report import EVIDENCE_TABLE_HEADER
from contexts.product_research.application.service import (
    ProductResearchService,
    ResearchRunRecord,
    ResearchStepRecord,
)
from contexts.product_research.domain.models import (
    AmazonProduct,
    AmazonProductDetail,
    AmazonSearchResult,
    Confidence,
    DataSource,
    Intent,
    IntentResult,
    LLMError,
    Marketplace,
    PipelineStep,
    RunStatus,
    StepStatus,
    SupplierItem,
    SupplierPlatform,
    SupplierSearchResult,
    TrendPoint,
    TrendSeries,
)
from contexts.product_research.infrastructure.fake_data_adapters import (
    FakeAmazonProductAdapter,
    FakeCategoryAdapter,
    FakeKeywordAdapter,
    FakeReviewAdapter,
    FakeSupplierAdapter,
    FakeTrendAdapter,
)
from contexts.product_research.infrastructure.fake_llm_adapter import FakeLLMAdapter
from contexts.product_research.infrastructure.repositories import SqlResearchRunRepository
from shared.infrastructure.db.models.product_research import (
    ResearchResultModel,
    ResearchRunModel,
)
from shared.infrastructure.db.models.supply_chain import UserModel
from tests.api.api_support import ApiHarness

NOW = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)
RUNS_URL = "/api/v1/product-research/runs"

VALID_REPORT = (
    "# 宠物饮水机选品调研报告（US）\n\n"
    "## 执行摘要\n\n综合评分 70.25，等级 B。\n\n"
    "## 下一步行动建议\n\n补充供应链数据后复核。\n"
)

SUMMARY_KEYS = {
    "runId",
    "query",
    "keyword",
    "intent",
    "marketplace",
    "status",
    "stopReason",
    "path",
    "createdBy",
    "createdAt",
    "updatedAt",
    "cached",
}
DETAIL_KEYS = SUMMARY_KEYS | {
    "intentResult",
    "steps",
    "report",
    "answer",
    "message",
    "llmCalls",
}
STEP_KEYS = {"step", "status", "source", "confidence", "message", "llmCalls", "data"}


def _intent_json(
    intent: str,
    keyword: str = "宠物饮水机",
    params: dict | None = None,
) -> str:
    return json.dumps(
        {
            "intent": intent,
            "keyword": keyword,
            "marketplace": "US",
            "additional_params": params or {},
        },
        ensure_ascii=False,
    )


def _search_result() -> AmazonSearchResult:
    product = AmazonProduct(
        asin="B001",
        title="Pet Water Fountain",
        price=Decimal("29.99"),
        currency="USD",
        rating=4.6,
        review_count=600,
        brand="BrandA",
        url="https://www.amazon.com/dp/B001",
        image_url="https://example.com/b001.jpg",
        source=DataSource.LIVE,
        fetched_at=NOW,
    )
    return AmazonSearchResult(
        keyword="宠物饮水机",
        marketplace=Marketplace.US,
        products=(product,),
        source=DataSource.LIVE,
        source_name="Amazon",
        fetched_at=NOW,
        confidence=Confidence.HIGH,
        available=True,
        message="",
    )


def _detail() -> AmazonProductDetail:
    return AmazonProductDetail(
        asin="B001",
        marketplace=Marketplace.US,
        title="x" * 120,
        brand="BrandA",
        price=Decimal("29.99"),
        currency="USD",
        rating=4.6,
        review_count=600,
        bullet_count=5,
        image_count=8,
        has_video=True,
        has_a_plus=True,
        bsr=1200,
        source=DataSource.LIVE,
        source_name="Amazon",
        fetched_at=NOW,
        confidence=Confidence.HIGH,
        available=True,
        message="",
    )


def _trend_series() -> TrendSeries:
    months = [f"2025-{month:02d}-15" for month in range(1, 13)]
    values = ["10"] * 6 + ["40"] * 6
    return TrendSeries(
        keyword="宠物饮水机",
        marketplace=Marketplace.US,
        timeframe="12m",
        points=tuple(
            TrendPoint(date=date, value=Decimal(value))
            for date, value in zip(months, values, strict=True)
        ),
        source=DataSource.LIVE,
        source_name="Google Trends",
        fetched_at=NOW,
        confidence=Confidence.HIGH,
        available=True,
        message="",
    )


def _supplier_result(count: int = 5) -> SupplierSearchResult:
    return SupplierSearchResult(
        product_name="宠物饮水机",
        platform=SupplierPlatform.ALIBABA_1688,
        suppliers=tuple(
            SupplierItem(
                name=f"供应商{i}",
                platform=SupplierPlatform.ALIBABA_1688,
                price=Decimal(str(8 + i)),
                min_order_quantity=10 + i,
                shop_rating=4.5,
                currency="CNY",
            )
            for i in range(count)
        ),
        source=DataSource.LIVE,
        source_name="1688",
        fetched_at=NOW,
        confidence=Confidence.HIGH,
        available=True,
        message="",
    )


@pytest.fixture
def make_api(tmp_path: Path) -> Iterator[Callable[..., ApiHarness]]:
    """按用例构造独立的 API 实例，默认注入全离线 Fake 适配器。"""
    harnesses: list[ApiHarness] = []
    counter = itertools.count()

    def _make(
        *,
        llm: FakeLLMAdapter | None = None,
        amazon: FakeAmazonProductAdapter | None = None,
        trend: FakeTrendAdapter | None = None,
        category: FakeCategoryAdapter | None = None,
        review: FakeReviewAdapter | None = None,
        keyword: FakeKeywordAdapter | None = None,
        supplier: FakeSupplierAdapter | None = None,
        okdata: object | None = None,
        **settings_overrides: object,
    ) -> ApiHarness:
        case_dir = tmp_path / f"case-{next(counter)}"
        case_dir.mkdir()
        harness = ApiHarness(
            case_dir,
            llm=llm if llm is not None else FakeLLMAdapter(),
            amazon=amazon if amazon is not None else FakeAmazonProductAdapter(),
            trend=trend if trend is not None else FakeTrendAdapter(),
            category=category if category is not None else FakeCategoryAdapter(),
            review=review if review is not None else FakeReviewAdapter(),
            keyword=keyword if keyword is not None else FakeKeywordAdapter(),
            supplier=supplier if supplier is not None else FakeSupplierAdapter(),
            okdata=okdata,
            **settings_overrides,
        )
        harnesses.append(harness)
        return harness

    yield _make
    for harness in harnesses:
        harness.close()


def _fake_llm(*responses: object) -> FakeLLMAdapter:
    return FakeLLMAdapter(list(responses))


def _post_run_settled(
    api: ApiHarness,
    *,
    headers: dict[str, str],
    json: dict,
):
    """POST /runs 并取后台执行后的最终详情响应（缓存命中 completed 时直接返回 POST 响应）。"""
    resp = api.client.post(RUNS_URL, json=json, headers=headers)
    if resp.status_code != 200:
        return resp
    data = resp.json()["data"]
    if data.get("status") != "running":
        return resp
    return api.client.get(f"{RUNS_URL}/{data['runId']}", headers=headers)


def _run_rows(api: ApiHarness, run_id: str) -> list[ResearchResultModel]:
    with api.session_factory() as session:
        return list(
            session.scalars(
                select(ResearchResultModel)
                .where(ResearchResultModel.run_id == run_id)
                .order_by(ResearchResultModel.id)
            ).all()
        )


def _run_row(api: ApiHarness, run_id: str) -> ResearchRunModel | None:
    with api.session_factory() as session:
        return session.get(ResearchRunModel, run_id)


def _run_count(api: ApiHarness) -> int:
    with api.session_factory() as session:
        return int(
            session.scalar(select(func.count()).select_from(ResearchRunModel)) or 0
        )


# ---------------------------------------------------------------------------
# 认证与权限
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", RUNS_URL),
        ("get", RUNS_URL),
        ("get", f"{RUNS_URL}/unknown"),
        ("delete", "/api/v1/product-research/cache"),
        ("get", "/api/v1/product-research/cache/stats"),
    ],
)
def test_requests_without_token_return_401(
    make_api: Callable[..., ApiHarness], method: str, path: str
) -> None:
    """三个接口都要求登录，缺少令牌返回 401/40100。"""
    api = make_api()
    kwargs = {"json": {"query": "宠物饮水机"}} if method == "post" else {}
    resp = getattr(api.client, method)(path, **kwargs)

    assert resp.status_code == 401
    assert resp.json()["code"] == 40100


def test_viewer_cannot_create_run_but_can_read(make_api: Callable[..., ApiHarness]) -> None:
    """viewer 无 run 权限：创建返回 403/40300 且不调用 LLM、不落库；可读取列表与详情。"""
    llm = _fake_llm(_intent_json("qna"), "买家回答")
    api = make_api(llm=llm)
    viewer_headers = api.auth_headers("viewer")

    denied = api.client.post(
        RUNS_URL, json={"query": "宠物饮水机"}, headers=viewer_headers
    )
    assert denied.status_code == 403
    assert denied.json()["code"] == 40300
    assert llm.calls == []
    assert _run_count(api) == 0

    buyer_headers = api.auth_headers("buyer")
    created = api.client.post(
        RUNS_URL, json={"query": "宠物饮水机"}, headers=buyer_headers
    )
    assert created.status_code == 200, created.text
    data = created.json()["data"]
    assert data["createdBy"] == "buyer"
    run_id = data["runId"]

    listed = api.client.get(RUNS_URL, headers=viewer_headers)
    assert listed.status_code == 200, listed.text
    assert [item["runId"] for item in listed.json()["data"]["items"]] == [run_id]

    detail = api.client.get(f"{RUNS_URL}/{run_id}", headers=viewer_headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["runId"] == run_id

    assert len(llm.calls) == 2


def test_buyer_can_create_run(make_api: Callable[..., ApiHarness]) -> None:
    """buyer 具备 run 权限，可发起调研并由 buyer 记录 createdBy。"""
    llm = _fake_llm(_intent_json("qna"), "买家回答")
    api = make_api(llm=llm)

    resp = _post_run_settled(
        api,
        json={"query": "宠物饮水机", "language": "zh-CN"},
        headers=api.auth_headers("buyer"),
    )

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["createdBy"] == "buyer"
    assert data["path"] == "qna"
    assert data["answer"] == "买家回答"


def test_invalid_role_is_rejected(make_api: Callable[..., ApiHarness]) -> None:
    """账号表中的角色不在允许范围时拒绝访问（403/40300）。"""
    api = make_api()
    # 角色以账号表为准：把账号角色改为未知值，验证领域角色解析拒绝访问。
    with api.session_factory() as session:
        session.execute(
            update(UserModel).where(UserModel.username == "viewer").values(role="ghost")
        )
        session.commit()
    headers = api.auth_headers("viewer")

    create_resp = api.client.post(
        RUNS_URL,
        json={"query": "宠物饮水机"},
        headers=headers,
    )
    assert create_resp.status_code == 403
    assert create_resp.json()["code"] == 40300
    assert "账号角色无效" in create_resp.json()["message"]

    list_resp = api.client.get(RUNS_URL, headers=headers)
    assert list_resp.status_code == 403
    assert list_resp.json()["code"] == 40300
    assert "账号角色无效" in list_resp.json()["message"]

    detail_resp = api.client.get(f"{RUNS_URL}/not-exist", headers=headers)
    assert detail_resp.status_code == 403
    assert detail_resp.json()["code"] == 40300


# ---------------------------------------------------------------------------
# 参数校验
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"query": ""},
        {"query": "   "},
        {"query": "a" * 1001},
        {"query": "宠物饮水机", "marketplace": "FR"},
        {"query": "宠物饮水机", "language": "x" * 17},
        {"query": "宠物饮水机", "unexpected": True},
    ],
)
def test_create_run_rejects_invalid_body(
    make_api: Callable[..., ApiHarness], body: dict
) -> None:
    """请求体不合法返回 400/40000 校验错误，且不调用 LLM、不落库。"""
    llm = FakeLLMAdapter()
    api = make_api(llm=llm)

    resp = api.client.post(RUNS_URL, json=body, headers=api.auth_headers("planner"))

    assert resp.status_code == 400, resp.text
    payload = resp.json()
    assert payload["code"] == 40000
    assert payload["message"] == "请求参数校验失败"
    assert payload["data"]["errors"]
    assert llm.calls == []
    assert _run_count(api) == 0


def test_create_run_trims_query_and_accepts_boundaries(
    make_api: Callable[..., ApiHarness],
) -> None:
    """query 与 language 去首尾空白；trim 后长度 1000 合法，站点与语言被持久化。"""
    llm = _fake_llm(_intent_json("qna"), "回答内容")
    api = make_api(llm=llm)
    long_query = "a" * 1000

    resp = api.client.post(
        RUNS_URL,
        json={"query": f"  {long_query}  ", "marketplace": "JP", "language": "  zh-CN  "},
        headers=api.auth_headers("planner"),
    )

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["query"] == long_query
    assert data["intentResult"]["query"] == long_query
    assert data["marketplace"] == "JP"
    row = _run_row(api, data["runId"])
    assert row is not None
    params = json.loads(row.params_json)
    assert params["language"] == "zh-CN"


# ---------------------------------------------------------------------------
# 完整 Pipeline / 单工具 / 问答 / 降级
# ---------------------------------------------------------------------------


def test_full_pipeline_run_is_persisted_and_returned(
    make_api: Callable[..., ApiHarness],
) -> None:
    """完整调研：同步执行九步 Pipeline，返回 camelCase 结果并落库。"""
    llm = _fake_llm(_intent_json("full_pipeline"), VALID_REPORT)
    amazon = FakeAmazonProductAdapter(search_result=_search_result(), detail=_detail())
    trend = FakeTrendAdapter(trend_series=_trend_series())
    api = make_api(llm=llm, amazon=amazon, trend=trend)
    headers = api.auth_headers("planner")

    resp = _post_run_settled(
        api,
        json={
            "query": "美国站宠物饮水机调研",
            "marketplace": "US",
            "language": "zh-CN",
        },
        headers=headers,
    )

    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["code"] == 0
    data = payload["data"]
    assert set(data) == DETAIL_KEYS
    assert data["query"] == "美国站宠物饮水机调研"
    assert data["keyword"] == "宠物饮水机"
    assert data["intent"] == "full_pipeline"
    assert data["marketplace"] == "US"
    assert data["status"] == "completed"
    assert data["stopReason"] is None
    assert data["path"] == "pipeline"
    assert data["createdBy"] == "planner"
    assert data["createdAt"].endswith("+00:00")
    assert data["updatedAt"].endswith("+00:00")
    assert data["intentResult"] == {
        "query": "美国站宠物饮水机调研",
        "intent": "full_pipeline",
        "keyword": "宠物饮水机",
        "marketplace": "US",
        "additionalParams": {},
    }

    steps = data["steps"]
    assert [step["step"] for step in steps] == [
        "market_overview",
        "trend",
        "category",
        "competitor",
        "review",
        "keyword",
        "profit",
        "supplier",
        "score",
    ]
    for step in steps:
        assert set(step) == STEP_KEYS
    overview = steps[0]
    assert overview["status"] == "completed"
    assert overview["source"] == "live"
    assert overview["confidence"] == "high"
    assert overview["llmCalls"] == 0
    assert overview["data"]["totalProductCount"] == 1
    assert "total_product_count" not in overview["data"]
    assert "stdDev" in overview["data"]["priceStats"]
    assert "std_dev" not in overview["data"]["priceStats"]
    assert overview["data"]["sourceName"] == "Amazon"
    assert "source_name" not in overview["data"]

    trend_step = steps[1]
    assert trend_step["status"] == "completed"
    assert len(trend_step["data"]["trendData"]) == 12
    assert trend_step["data"]["direction"] == "up"
    assert "trend_data" not in trend_step["data"]
    assert "peakMonths" in trend_step["data"]

    category = steps[2]
    assert category["status"] == "completed"
    assert category["source"] == "fallback"
    assert category["confidence"] == "low"
    assert "兜底数据" in category["message"]
    assert category["data"]["categoryTree"] == []
    assert category["data"]["available"] is False
    assert "category_tree" not in category["data"]
    assert category["data"]["sourceName"]
    assert "source_name" not in category["data"]

    review = steps[4]
    assert review["status"] == "completed"
    assert review["source"] == "fallback"
    assert review["data"]["available"] is False
    assert review["data"]["asins"] == ["B001"]
    assert "兜底数据" in review["message"]

    keyword = steps[5]
    assert keyword["status"] == "completed"
    assert keyword["source"] == "fallback"
    assert keyword["data"]["available"] is True
    assert keyword["data"]["keywords"] != []
    assert keyword["data"]["coreKeywords"] is not None
    assert "core_keywords" not in keyword["data"]

    supplier = steps[7]
    assert supplier["status"] == "completed"
    assert supplier["source"] == "fallback"
    assert supplier["data"]["available"] is False
    assert supplier["data"]["suppliers"] == []
    assert supplier["data"]["priceRange"] == {"min": None, "max": None}
    assert supplier["data"]["currency"] == "CNY"
    assert "price_range" not in supplier["data"]

    score_step = steps[8]
    assert score_step["data"]["scoreBreakdown"]["supplyChain"] == 0.0
    assert score_step["data"]["missingDimensions"] == ["supply_chain"]
    assert "missing_dimensions" not in score_step["data"]

    assert data["report"]
    assert EVIDENCE_TABLE_HEADER in data["report"]
    assert data["answer"] == ""
    assert data["message"] == ""
    assert data["llmCalls"] == 2
    assert len(llm.calls) == 2
    run_id = data["runId"]

    listed = api.client.get(RUNS_URL, headers=headers)
    assert listed.status_code == 200, listed.text
    items = listed.json()["data"]["items"]
    assert len(items) == 1
    assert set(items[0]) == SUMMARY_KEYS
    assert items[0]["runId"] == run_id
    assert items[0]["path"] == "pipeline"
    assert items[0]["status"] == "completed"
    assert items[0]["stopReason"] is None
    assert items[0]["createdAt"] == data["createdAt"]

    detail = api.client.get(f"{RUNS_URL}/{run_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"] == data

    row = _run_row(api, run_id)
    assert row is not None
    params = json.loads(row.params_json)
    assert set(params) == {
        "language",
        "path",
        "llmCalls",
        "message",
        "answer",
        "intentResult",
        "cached",
    }
    assert params["cached"] is False
    assert params["language"] == "zh-CN"
    assert params["path"] == "pipeline"
    assert params["llmCalls"] == 2
    assert params["answer"] == ""
    assert params["intentResult"]["query"] == "美国站宠物饮水机调研"
    assert row.report_markdown == data["report"]
    result_rows = _run_rows(api, run_id)
    assert len(result_rows) == 9
    assert [item.step for item in result_rows] == [step["step"] for step in steps]
    assert result_rows[0].status == "completed"
    assert result_rows[0].source == "live"
    assert result_rows[0].confidence == "high"
    snapshot = json.loads(result_rows[0].result_json)
    assert snapshot["step"] == "market_overview"
    assert snapshot["data"]["total_product_count"] == 1
    assert snapshot["llmCalls"] == 0
    assert result_rows[2].source == "fallback"
    assert result_rows[2].confidence == "low"


def test_single_step_success_returns_step_without_report(
    make_api: Callable[..., ApiHarness],
) -> None:
    """P0 单工具意图直接执行对应步骤，不生成报告也不调用问答。"""
    llm = _fake_llm(_intent_json("market_overview"))
    amazon = FakeAmazonProductAdapter(search_result=_search_result(), detail=_detail())
    api = make_api(llm=llm, amazon=amazon)
    headers = api.auth_headers("planner")

    resp = _post_run_settled(
        api, json={"query": "看看宠物饮水机市场"}, headers=headers
    )

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["path"] == "single_step"
    assert data["status"] == "completed"
    assert data["intent"] == "market_overview"
    assert data["stopReason"] is None
    assert len(data["steps"]) == 1
    step = data["steps"][0]
    assert set(step) == STEP_KEYS
    assert step["step"] == "market_overview"
    assert step["status"] == "completed"
    assert step["source"] == "live"
    assert step["confidence"] == "high"
    assert step["data"]["totalProductCount"] == 1
    assert "total_product_count" not in step["data"]
    assert data["report"] == ""
    assert data["answer"] == ""
    assert data["llmCalls"] == 1
    assert len(llm.calls) == 1

    result_rows = _run_rows(api, data["runId"])
    assert len(result_rows) == 1
    assert result_rows[0].step == "market_overview"
    row = _run_row(api, data["runId"])
    assert row is not None
    assert row.report_markdown is None


def test_p1_single_step_runs_with_fallback_data(make_api: Callable[..., ApiHarness]) -> None:
    """P1 单工具类目意图正常执行单步（兜底空结构），不再降级通用问答。"""
    llm = _fake_llm(_intent_json("category"))
    api = make_api(llm=llm)
    headers = api.auth_headers("planner")

    resp = _post_run_settled(
        api, json={"query": "宠物饮水机应选什么类目"}, headers=headers
    )

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["path"] == "single_step"
    assert data["status"] == "completed"
    assert data["report"] == ""
    assert data["answer"] == ""
    assert len(data["steps"]) == 1
    step = data["steps"][0]
    assert set(step) == STEP_KEYS
    assert step["step"] == "category"
    assert step["status"] == "completed"
    assert step["source"] == "fallback"
    assert step["confidence"] == "low"
    assert step["data"]["available"] is False
    assert "兜底数据" in step["message"]
    assert data["llmCalls"] == 1
    assert len(llm.calls) == 1

    result_rows = _run_rows(api, data["runId"])
    assert len(result_rows) == 1
    assert result_rows[0].step == "category"
    assert result_rows[0].status == "completed"
    assert result_rows[0].source == "fallback"
    row = _run_row(api, data["runId"])
    assert row is not None
    assert row.report_markdown is None


def test_full_pipeline_scores_supply_chain_with_available_suppliers(
    make_api: Callable[..., ApiHarness],
) -> None:
    """供应商可用（5 家）时评分计入供应链分档：supplyChain=90、无缺失维度。"""
    llm = _fake_llm(_intent_json("full_pipeline"), VALID_REPORT)
    amazon = FakeAmazonProductAdapter(search_result=_search_result(), detail=_detail())
    trend = FakeTrendAdapter(trend_series=_trend_series())
    supplier = FakeSupplierAdapter(search_result=_supplier_result(5))
    api = make_api(llm=llm, amazon=amazon, trend=trend, supplier=supplier)
    headers = api.auth_headers("planner")

    resp = _post_run_settled(
        api, json={"query": "美国站宠物饮水机调研"}, headers=headers
    )

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["status"] == "completed"
    supplier_step = data["steps"][7]
    assert supplier_step["data"]["available"] is True
    assert supplier_step["data"]["supplierCount"] == 5
    assert len(supplier_step["data"]["suppliers"]) == 5

    score_step = data["steps"][8]
    assert score_step["data"]["scoreBreakdown"]["supplyChain"] == 90.0
    assert score_step["data"]["overallScore"] == 79.25
    assert score_step["data"]["missingDimensions"] == []
    assert score_step["confidence"] == "high"


def test_single_step_failure_degrades_to_qna_with_failed_step(
    make_api: Callable[..., ApiHarness],
) -> None:
    """单工具数据源异常时失败步骤被保留，同时降级为通用问答。"""
    llm = _fake_llm(_intent_json("market_overview"), "降级回答")
    amazon = FakeAmazonProductAdapter(search_error=RuntimeError("抓取失败"))
    api = make_api(llm=llm, amazon=amazon)
    headers = api.auth_headers("planner")

    resp = _post_run_settled(
        api, json={"query": "看看宠物饮水机市场"}, headers=headers
    )

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["path"] == "qna"
    assert data["status"] == "completed"
    assert data["answer"] == "降级回答"
    assert "已降级为通用问答" in data["message"]
    assert len(data["steps"]) == 1
    step = data["steps"][0]
    assert set(step) == STEP_KEYS
    assert step["step"] == "market_overview"
    assert step["status"] == "failed"
    assert step["source"] == "fallback"
    assert step["confidence"] == "low"
    assert "抓取失败" in step["message"]
    assert step["data"]["available"] is False
    assert data["llmCalls"] == 2

    result_rows = _run_rows(api, data["runId"])
    assert len(result_rows) == 1
    assert result_rows[0].status == "failed"
    assert result_rows[0].source == "fallback"
    assert result_rows[0].confidence == "low"


def test_qna_llm_failure_is_degraded_not_500(
    make_api: Callable[..., ApiHarness],
) -> None:
    """意图识别 LLM 失败时降级为通用问答并返回 200，不映射为服务内部错误。"""
    llm = _fake_llm(LLMError("LLM 不可用"), "通用回答内容")
    api = make_api(llm=llm)
    headers = api.auth_headers("planner")

    resp = _post_run_settled(
        api, json={"query": "新手卖家如何选品"}, headers=headers
    )

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["path"] == "qna"
    assert data["status"] == "completed"
    assert data["intent"] == "qna"
    assert data["steps"] == []
    assert data["answer"] == "通用回答内容"
    assert data["report"] == ""
    assert "已降级为通用问答" in data["message"]
    assert data["llmCalls"] == 2


# ---------------------------------------------------------------------------
# 列表分页与详情 404
# ---------------------------------------------------------------------------


def _seed_run(
    api: ApiHarness,
    run_id: str,
    *,
    created_at: datetime,
    query: str,
    path: ExecutionPath = ExecutionPath.QNA,
) -> None:
    record = ResearchRunRecord(
        run_id=run_id,
        intent_result=IntentResult(
            query=query,
            intent=Intent.QNA if path is ExecutionPath.QNA else Intent.FULL_PIPELINE,
            keyword=query,
            marketplace=Marketplace.US,
        ),
        path=path,
        status=RunStatus.COMPLETED,
        stop_reason=None,
        steps=(
            (
                ResearchStepRecord(
                    step=PipelineStep.MARKET_OVERVIEW,
                    status=StepStatus.COMPLETED,
                    source=DataSource.FALLBACK,
                    confidence=Confidence.LOW,
                    message="示例说明",
                    data={"total_product_count": 0},
                    llm_calls=0,
                ),
            )
            if path is ExecutionPath.PIPELINE
            else ()
        ),
        report="# 示例报告" if path is ExecutionPath.PIPELINE else "",
        answer="示例回答" if path is ExecutionPath.QNA else "",
        llm_calls=1,
        message="",
        language=None,
        created_by="planner",
        created_at=created_at,
        updated_at=created_at,
    )
    with api.session_factory() as session:
        SqlResearchRunRepository(session).save(record)


def test_list_runs_paginates_and_orders_by_created_at_desc(
    make_api: Callable[..., ApiHarness],
) -> None:
    """列表按 createdAt 倒序分页，摘要字段固定。"""
    api = make_api()
    base = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)
    _seed_run(api, "run-1", created_at=base, query="最早记录")
    _seed_run(
        api,
        "run-2",
        created_at=base + timedelta(minutes=1),
        query="中间记录",
        path=ExecutionPath.PIPELINE,
    )
    _seed_run(api, "run-3", created_at=base + timedelta(minutes=2), query="最新记录")
    headers = api.auth_headers("viewer")

    first = api.client.get(f"{RUNS_URL}?page=1&pageSize=2", headers=headers)
    assert first.status_code == 200, first.text
    page_data = first.json()["data"]
    assert set(page_data) == {"items", "total", "page", "pageSize"}
    assert page_data["total"] == 3
    assert page_data["page"] == 1
    assert page_data["pageSize"] == 2
    assert [item["runId"] for item in page_data["items"]] == ["run-3", "run-2"]
    for item in page_data["items"]:
        assert set(item) == SUMMARY_KEYS
    assert page_data["items"][0]["query"] == "最新记录"
    assert page_data["items"][0]["path"] == "qna"
    assert page_data["items"][1]["path"] == "pipeline"
    assert page_data["items"][1]["intent"] == "full_pipeline"
    assert page_data["items"][0]["createdAt"].endswith("+00:00")

    second = api.client.get(f"{RUNS_URL}?page=2&pageSize=2", headers=headers)
    assert second.status_code == 200, second.text
    second_data = second.json()["data"]
    assert second_data["total"] == 3
    assert [item["runId"] for item in second_data["items"]] == ["run-1"]

    third = api.client.get(f"{RUNS_URL}?page=3&pageSize=2", headers=headers)
    assert third.status_code == 200, third.text
    assert third.json()["data"]["items"] == []
    assert third.json()["data"]["total"] == 3


def test_list_runs_uses_default_pagination(make_api: Callable[..., ApiHarness]) -> None:
    """未传分页参数时使用 page=1、pageSize=20；pageSize=100 边界合法。"""
    api = make_api()
    _seed_run(
        api,
        "run-1",
        created_at=datetime(2026, 12, 24, 8, 0, tzinfo=UTC),
        query="唯一记录",
    )
    headers = api.auth_headers("viewer")

    default_resp = api.client.get(RUNS_URL, headers=headers)
    assert default_resp.status_code == 200, default_resp.text
    assert default_resp.json()["data"]["page"] == 1
    assert default_resp.json()["data"]["pageSize"] == 20

    max_resp = api.client.get(f"{RUNS_URL}?page=1&pageSize=100", headers=headers)
    assert max_resp.status_code == 200, max_resp.text
    assert max_resp.json()["data"]["pageSize"] == 100


@pytest.mark.parametrize("query_string", ["page=0", "pageSize=0", "pageSize=101"])
def test_list_runs_rejects_invalid_pagination(
    make_api: Callable[..., ApiHarness], query_string: str
) -> None:
    """分页参数越界返回 400/40000 校验错误。"""
    api = make_api()

    resp = api.client.get(
        f"{RUNS_URL}?{query_string}", headers=api.auth_headers("viewer")
    )

    assert resp.status_code == 400, resp.text
    assert resp.json()["code"] == 40000
    assert resp.json()["message"] == "请求参数校验失败"


def test_get_missing_run_returns_404(make_api: Callable[..., ApiHarness]) -> None:
    """查询不存在的运行返回 404/40400 与明确文案。"""
    api = make_api()

    resp = api.client.get(
        f"{RUNS_URL}/not-exist", headers=api.auth_headers("viewer")
    )

    assert resp.status_code == 404, resp.text
    payload = resp.json()
    assert payload["code"] == 40400
    assert payload["message"] == "运行记录不存在"


# ---------------------------------------------------------------------------
# 运行级缓存与缓存管理（FR-016 / ACC-023）
# ---------------------------------------------------------------------------

CACHE_URL = "/api/v1/product-research/cache"
CACHE_STATS_URL = f"{CACHE_URL}/stats"


def test_same_params_hit_cache_and_create_new_cached_run(
    make_api: Callable[..., ApiHarness],
) -> None:
    """相同参数第二次调用命中缓存：不重复调 LLM，但新增历史记录并标记 cached。"""
    llm = _fake_llm(_intent_json("qna"), "缓存回答")
    api = make_api(llm=llm)

    first = _post_run_settled(
        api, json={"query": "宠物饮水机"}, headers=api.auth_headers("planner")
    )
    assert first.status_code == 200, first.text
    first_data = first.json()["data"]
    assert first_data["cached"] is False
    assert first_data["llmCalls"] == 2
    llm_calls_after_first = len(llm.calls)
    assert llm_calls_after_first == 2

    second = _post_run_settled(
        api,
        json={"query": "  宠物饮水机  ", "marketplace": "US"},
        headers=api.auth_headers("buyer"),
    )
    assert second.status_code == 200, second.text
    second_data = second.json()["data"]
    assert second_data["cached"] is True
    assert second_data["runId"] != first_data["runId"]
    assert second_data["createdBy"] == "buyer"
    assert second_data["llmCalls"] == 0
    assert second_data["answer"] == "缓存回答"
    assert second_data["path"] == "qna"
    assert len(llm.calls) == llm_calls_after_first

    # 两条历史记录都保留，详情与列表均带 cached 标记
    listed = api.client.get(RUNS_URL, headers=api.auth_headers("viewer"))
    assert listed.status_code == 200, listed.text
    items = listed.json()["data"]["items"]
    assert len(items) == 2
    by_id = {item["runId"]: item for item in items}
    assert by_id[first_data["runId"]]["cached"] is False
    assert by_id[second_data["runId"]]["cached"] is True
    for item in items:
        assert set(item) == SUMMARY_KEYS

    detail = api.client.get(
        f"{RUNS_URL}/{second_data['runId']}", headers=api.auth_headers("viewer")
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["cached"] is True

    stats = api.client.get(CACHE_STATS_URL, headers=api.auth_headers("viewer"))
    assert stats.status_code == 200, stats.text
    assert stats.json()["data"] == {
        "entries": 1,
        "hits": 1,
        "misses": 1,
        "ttlHours": 6.0,
    }


def test_buyer_cannot_force_refresh_but_planner_can(
    make_api: Callable[..., ApiHarness],
) -> None:
    """强制刷新仅 planner 可用：buyer 返回 403/40300 且不执行；planner 可重算并覆盖缓存。"""
    llm = _fake_llm(
        _intent_json("qna"),
        "第一次回答",
        _intent_json("qna"),
        "强制刷新回答",
    )
    api = make_api(llm=llm)

    first = _post_run_settled(
        api, json={"query": "宠物饮水机"}, headers=api.auth_headers("planner")
    )
    assert first.status_code == 200, first.text
    calls_after_first = len(llm.calls)
    runs_after_first = _run_count(api)

    denied = api.client.post(
        RUNS_URL,
        json={"query": "宠物饮水机", "forceRefresh": True},
        headers=api.auth_headers("buyer"),
    )
    assert denied.status_code == 403, denied.text
    assert denied.json()["code"] == 40300
    assert len(llm.calls) == calls_after_first
    assert _run_count(api) == runs_after_first

    refreshed = _post_run_settled(
        api,
        json={"query": "宠物饮水机", "forceRefresh": True},
        headers=api.auth_headers("planner"),
    )
    assert refreshed.status_code == 200, refreshed.text
    refreshed_data = refreshed.json()["data"]
    assert refreshed_data["cached"] is False
    assert refreshed_data["runId"] != first.json()["data"]["runId"]
    assert refreshed_data["answer"] == "强制刷新回答"
    assert refreshed_data["llmCalls"] == 2
    assert len(llm.calls) == calls_after_first + 2
    assert _run_count(api) == runs_after_first + 1

    # 覆盖后的缓存被下一次普通请求命中
    third = _post_run_settled(
        api, json={"query": "宠物饮水机"}, headers=api.auth_headers("buyer")
    )
    assert third.status_code == 200, third.text
    third_data = third.json()["data"]
    assert third_data["cached"] is True
    assert third_data["answer"] == "强制刷新回答"
    assert len(llm.calls) == calls_after_first + 2


def test_cache_clear_and_stats_rbac_and_shape(
    make_api: Callable[..., ApiHarness],
) -> None:
    """缓存统计只读三角色可访问；清理仅 planner，buyer/viewer 返回 403/40300。"""
    llm = _fake_llm(_intent_json("qna"), "回答")
    api = make_api(llm=llm)
    planner = api.auth_headers("planner")
    buyer = api.auth_headers("buyer")
    viewer = api.auth_headers("viewer")

    created = api.client.post(
        RUNS_URL, json={"query": "宠物饮水机"}, headers=planner
    )
    assert created.status_code == 200, created.text

    for headers in (buyer, planner, viewer):
        resp = api.client.get(CACHE_STATS_URL, headers=headers)
        assert resp.status_code == 200, resp.text
        assert resp.json()["data"] == {
            "entries": 1,
            "hits": 0,
            "misses": 1,
            "ttlHours": 6.0,
        }

    for headers in (buyer, viewer):
        denied = api.client.delete(CACHE_URL, headers=headers)
        assert denied.status_code == 403, denied.text
        assert denied.json()["code"] == 40300
    assert api.client.get(CACHE_STATS_URL, headers=viewer).json()["data"]["entries"] == 1

    cleared = api.client.delete(CACHE_URL, headers=planner)
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["data"] == {"cleared": 1}
    assert api.client.get(CACHE_STATS_URL, headers=viewer).json()["data"]["entries"] == 0

    again = api.client.delete(CACHE_URL, headers=planner)
    assert again.status_code == 200, again.text
    assert again.json()["data"] == {"cleared": 0}


def test_delete_run_requires_planner_and_cascades_steps(
    make_api: Callable[..., ApiHarness],
) -> None:
    """删除调研运行：仅 planner 可删，级联删除步骤；不存在返回 404。"""
    llm = _fake_llm(_intent_json("qna"), "回答")
    api = make_api(llm=llm)
    planner = api.auth_headers("planner")
    buyer = api.auth_headers("buyer")
    viewer = api.auth_headers("viewer")

    settled = _post_run_settled(api, headers=planner, json={"query": "宠物饮水机"})
    assert settled.status_code == 200, settled.text
    run_id = settled.json()["data"]["runId"]
    assert _run_row(api, run_id) is not None
    assert len(_run_rows(api, run_id)) >= 0

    for headers in (buyer, viewer):
        denied = api.client.delete(f"{RUNS_URL}/{run_id}", headers=headers)
        assert denied.status_code == 403, denied.text
        assert denied.json()["code"] == 40300

    deleted = api.client.delete(f"{RUNS_URL}/{run_id}", headers=planner)
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["data"] == {"runId": run_id, "deleted": True}
    assert _run_row(api, run_id) is None
    assert _run_rows(api, run_id) == []
    missing = api.client.get(f"{RUNS_URL}/{run_id}", headers=planner)
    assert missing.status_code == 404, missing.text
    again = api.client.delete(f"{RUNS_URL}/{run_id}", headers=planner)
    assert again.status_code == 404, again.text


def test_cache_stats_reflects_configured_ttl(
    make_api: Callable[..., ApiHarness],
) -> None:
    """缓存 TTL 取配置项 research_cache_ttl_hours（默认 6 小时，可显式覆盖）。"""
    api = make_api(research_cache_ttl_hours=2)

    resp = api.client.get(CACHE_STATS_URL, headers=api.auth_headers("viewer"))

    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["ttlHours"] == 2.0


def test_create_run_supports_data_source_and_step_selection(make_api) -> None:
    """发起调研可选择数据源与步骤；未选步骤置 skipped，非法组合返回 400。"""
    api = make_api(
        llm=_fake_llm(_intent_json("full_pipeline"), VALID_REPORT),
        okdata_api_key="",
        research_data_source="scraper",
    )
    headers = api.login_headers("planner")
    resp = _post_run_settled(
        api,
        headers=headers,
        json={"query": "宠物饮水机", "dataSource": "scraper", "steps": ["market_overview"]},
    )
    assert resp.status_code == 200, resp.text
    steps = {item["step"]: item["status"] for item in resp.json()["data"]["steps"]}
    assert steps["market_overview"] == "completed"
    for name in ("trend", "category", "competitor", "review", "keyword", "supplier"):
        assert steps[name] == "skipped"
    assert steps["profit"] == "completed" and steps["score"] == "completed"

    invalid_payloads = [
        {"query": "x", "dataSource": "bad"},
        {"query": "x", "steps": ["profit"]},
        {"query": "x", "overseasSources": ["bad"]},
        {"query": "x", "steps": ["profit"], "overseasSources": ["walmart"]},
        {"query": "x", "unknown": True},
    ]
    for payload in invalid_payloads:
        bad = api.client.post(RUNS_URL, headers=headers, json=payload)
        assert bad.status_code == 400, (payload, bad.text)


class _FakeOkDataAdapter:
    """API 测试用 OKData 适配器替身：只覆盖本用例需要的端口方法。"""

    def __init__(self) -> None:
        from contexts.product_research.domain.models import (
            OverseasBlock,
            OverseasItem,
            OverseasResult,
        )

        self._OverseasBlock = OverseasBlock
        self._OverseasItem = OverseasItem
        self._OverseasResult = OverseasResult

    def search_products(self, keyword, marketplace=Marketplace.US, limit=10):
        return _search_result()

    def fetch_overseas(self, keyword, marketplace=Marketplace.US, sources=(), limit=10):
        return self._OverseasResult(
            keyword=keyword,
            marketplace=marketplace,
            blocks=(
                self._OverseasBlock(
                    key="walmart_search",
                    label="Walmart 商品搜索",
                    source=DataSource.LIVE,
                    source_name="Walmart via okdata（walmart.products.search）",
                    fetched_at=NOW,
                    available=True,
                    items=(
                        self._OverseasItem(
                            title="Camp Coffee Kettle",
                            url="https://walmart.example/1",
                            price=Decimal("25.00"),
                            currency="USD",
                        ),
                    ),
                ),
            ),
        )


def test_create_run_okdata_overseas_and_source_attribution(make_api) -> None:
    """dataSource=okdata + overseasSources 时，市场概览携带海外数据块与来源信息。"""
    api = make_api(
        llm=_fake_llm(_intent_json("full_pipeline"), VALID_REPORT),
        okdata=_FakeOkDataAdapter(),
        okdata_api_key="",
        research_data_source="scraper",
    )
    resp = _post_run_settled(
        api,
        headers=api.login_headers("planner"),
        json={
            "query": "宠物饮水机",
            "dataSource": "okdata",
            "steps": ["market_overview"],
            "overseasSources": ["walmart"],
        },
    )
    assert resp.status_code == 200, resp.text
    steps = {item["step"]: item for item in resp.json()["data"]["steps"]}
    data = steps["market_overview"]["data"]
    assert data["sourceName"].startswith("Amazon")
    overseas = data["overseas"]
    assert overseas["available"] is True
    block = overseas["blocks"][0]
    assert block["key"] == "walmart_search"
    assert block["sourceName"] == "Walmart via okdata（walmart.products.search）"
    assert block["items"][0]["title"] == "Camp Coffee Kettle"
    assert steps["trend"]["status"] == "skipped"


# ---------------------------------------------------------------------------
# 第 187 轮：additionalParams 显式工具参数
# ---------------------------------------------------------------------------


def test_additional_params_override_llm_params_in_detail(
    make_api: Callable[..., ApiHarness],
) -> None:
    """显式 additionalParams 覆盖 LLM 推断值，未覆盖的 LLM 参数保留并落库。"""
    llm = _fake_llm(
        _intent_json("qna", params={"selling_price": 10, "cost_price": 5}),
        "回答",
    )
    api = make_api(llm=llm)
    resp = _post_run_settled(
        api,
        json={
            "query": "宠物饮水机利润",
            "additionalParams": {
                "selling_price": 29.99,
                "size_tier": "large_standard",
            },
        },
        headers=api.auth_headers("planner"),
    )

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["intentResult"]["additionalParams"] == {
        "sellingPrice": 29.99,
        "costPrice": 5,
        "sizeTier": "large_standard",
    }
    row = _run_row(api, data["runId"])
    assert row is not None
    assert json.loads(row.params_json)["intentResult"]["additionalParams"] == {
        "selling_price": 29.99,
        "cost_price": 5,
        "size_tier": "large_standard",
    }


def test_additional_params_drive_profit_step_and_cache_isolation(
    make_api: Callable[..., ApiHarness],
) -> None:
    """显式参数作用于利润步骤；同 query 不同参数不互命中缓存，同参数可命中。"""
    llm = _fake_llm(
        _intent_json("profit"),
        _intent_json("profit"),
    )
    api = make_api(llm=llm)
    headers = api.auth_headers("planner")
    payload = {
        "query": "宠物饮水机利润",
        "additionalParams": {
            "selling_price": 49.99,
            "cost_price": 12,
            "target_margin": 0.3,
            "currency": "usd",
        },
    }

    base = _post_run_settled(api, json={"query": "宠物饮水机利润"}, headers=headers)
    assert base.status_code == 200, base.text
    base_data = base.json()["data"]
    assert base_data["cached"] is False
    assert base_data["steps"][0]["data"]["sellingPrice"] == 29.99
    assert len(llm.calls) == 1

    explicit = _post_run_settled(api, json=payload, headers=headers)
    assert explicit.status_code == 200, explicit.text
    explicit_data = explicit.json()["data"]
    assert explicit_data["cached"] is False
    assert explicit_data["steps"][0]["data"]["sellingPrice"] == 49.99
    assert explicit_data["steps"][0]["data"]["costPrice"] == 12.0
    assert explicit_data["steps"][0]["data"]["targetMarginRate"] == 0.3
    assert explicit_data["steps"][0]["data"]["currency"] == "USD"
    assert explicit_data["intentResult"]["additionalParams"] == {
        "sellingPrice": 49.99,
        "costPrice": 12,
        "targetMargin": 0.3,
        "currency": "USD",
    }
    assert len(llm.calls) == 2

    cached = _post_run_settled(
        api,
        json={
            "query": "宠物饮水机利润",
            "additionalParams": {
                "selling_price": "49.99",
                "cost_price": 12.0,
                "target_margin": 0.30,
                "currency": "USD",
            },
        },
        headers=headers,
    )
    assert cached.status_code == 200, cached.text
    cached_data = cached.json()["data"]
    assert cached_data["cached"] is True
    assert cached_data["llmCalls"] == 0
    assert cached_data["steps"][0]["data"]["sellingPrice"] == 49.99
    assert len(llm.calls) == 2


@pytest.mark.parametrize(
    "additional_params",
    [
        {"unknown_key": 1},
        {"selling_price": -1},
        {"selling_price": "abc"},
        {"selling_price": True},
        {"selling_price": None},
        {"cost_price": "Infinity"},
        {"target_margin": 1.2},
        {"duty_rate": -0.1},
        {"commission_rate": 1.5},
        {"product_count": 0},
        {"product_count": 1.5},
        {"product_count": "abc"},
        {"product_count": True},
        {"keyword_count": -1},
        {"max_reviews": 0},
        {"asins": []},
        {"asins": [""]},
        {"asins": ["A1"] * 11},
        {"asins": "B001"},
        {"category_name": "x" * 101},
        {"depth": 0},
        {"platform": "amazon"},
        {"min_price": -0.01},
        {"max_price": "bad"},
        {"min_order_quantity": 0},
        {"supplier_count": 1.5},
        {"size_tier": "huge"},
        {"timeframe": ""},
        {"timeframe": "x" * 17},
        {"currency": ""},
        {"currency": "USDDDDDDD"},
    ],
)
def test_create_run_rejects_invalid_additional_params(
    make_api: Callable[..., ApiHarness], additional_params: object
) -> None:
    """未知键或非法附加参数返回 400/40000，不调用 LLM、不落库。"""
    llm = FakeLLMAdapter()
    api = make_api(llm=llm)

    resp = api.client.post(
        RUNS_URL,
        json={"query": "宠物饮水机", "additionalParams": additional_params},
        headers=api.auth_headers("planner"),
    )

    assert resp.status_code == 400, resp.text
    payload = resp.json()
    assert payload["code"] == 40000
    assert payload["message"] == "请求参数校验失败"
    assert payload["data"]["errors"]
    assert llm.calls == []
    assert _run_count(api) == 0


def test_create_run_rejects_non_object_additional_params(
    make_api: Callable[..., ApiHarness],
) -> None:
    """additionalParams 非对象（如数组/字符串）返回 400/40000。"""
    llm = FakeLLMAdapter()
    api = make_api(llm=llm)
    for bad in ([], "x", 1):
        resp = api.client.post(
            RUNS_URL,
            json={"query": "宠物饮水机", "additionalParams": bad},
            headers=api.auth_headers("planner"),
        )
        assert resp.status_code == 400, (bad, resp.text)
        assert resp.json()["code"] == 40000
    assert llm.calls == []
    assert _run_count(api) == 0


def test_additional_params_empty_object_and_null_are_backward_compatible(
    make_api: Callable[..., ApiHarness],
) -> None:
    """additionalParams 为空对象等价于不传，命中同一缓存且不体现在详情参数。"""
    llm = _fake_llm(_intent_json("qna"), "回答")
    api = make_api(llm=llm)
    headers = api.auth_headers("planner")

    first = api.client.post(
        RUNS_URL,
        json={"query": "宠物饮水机", "additionalParams": {}},
        headers=headers,
    )
    assert first.status_code == 200, first.text
    assert first.json()["data"]["intentResult"]["additionalParams"] == {}

    second = api.client.post(
        RUNS_URL, json={"query": "宠物饮水机"}, headers=headers
    )
    assert second.status_code == 200, second.text
    assert second.json()["data"]["cached"] is True
    assert len(llm.calls) == 2


class _BlockingTrend:
    """阻塞在 trend 步骤的假趋势适配器，用于观察运行中步骤增量。"""

    def __init__(self, inner: FakeTrendAdapter) -> None:
        self._inner = inner
        self.started = threading.Event()
        self.release = threading.Event()
        self.calls: list[tuple[str, object, str]] = []

    def fetch_trend(self, keyword, marketplace=Marketplace.US, timeframe="12m"):
        self.calls.append((keyword, marketplace, timeframe))
        self.started.set()
        if not self.release.wait(timeout=5):
            raise RuntimeError("test release timeout")
        return self._inner.fetch_trend(keyword, marketplace, timeframe)


def test_post_run_returns_running_then_detail_completes(
    make_api: Callable[..., ApiHarness],
) -> None:
    """缓存未命中时 POST 立即返回 running 记录，后台完成后 GET 详情为 completed 且步骤齐全。"""
    llm = _fake_llm(_intent_json("full_pipeline"), VALID_REPORT)
    api = make_api(
        llm=llm,
        amazon=FakeAmazonProductAdapter(search_result=_search_result(), detail=_detail()),
        trend=FakeTrendAdapter(trend_series=_trend_series()),
    )
    headers = api.auth_headers("planner")

    resp = api.client.post(
        RUNS_URL, json={"query": "美国站宠物饮水机调研"}, headers=headers
    )

    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["status"] == "running"
    assert data["steps"] == []
    assert data["cached"] is False
    assert data["llmCalls"] == 0

    detail = api.client.get(f"{RUNS_URL}/{data['runId']}", headers=headers)
    assert detail.status_code == 200, detail.text
    final = detail.json()["data"]
    assert final["status"] == "completed"
    assert final["path"] == "pipeline"
    assert [step["step"] for step in final["steps"]] == [
        "market_overview",
        "trend",
        "category",
        "competitor",
        "review",
        "keyword",
        "profit",
        "supplier",
        "score",
    ]
    assert final["llmCalls"] == 2
    assert len(llm.calls) == 2


def test_post_run_cache_hit_returns_completed_synchronously(
    make_api: Callable[..., ApiHarness],
) -> None:
    """缓存命中时 POST 直接同步返回 completed + cached=true，不再进入后台任务。"""
    llm = _fake_llm(_intent_json("qna"), "缓存回答")
    api = make_api(llm=llm)
    headers = api.auth_headers("planner")

    first = api.client.post(
        RUNS_URL, json={"query": "宠物饮水机"}, headers=headers
    )
    assert first.status_code == 200, first.text
    assert first.json()["data"]["status"] == "running"
    run_id = first.json()["data"]["runId"]
    assert (
        api.client.get(f"{RUNS_URL}/{run_id}", headers=headers).json()["data"]["status"]
        == "completed"
    )
    calls_after_first = len(llm.calls)
    assert calls_after_first == 2

    second = api.client.post(
        RUNS_URL, json={"query": "宠物饮水机"}, headers=headers
    )

    assert second.status_code == 200, second.text
    second_data = second.json()["data"]
    assert second_data["status"] == "completed"
    assert second_data["cached"] is True
    assert second_data["llmCalls"] == 0
    assert second_data["answer"] == "缓存回答"
    assert len(llm.calls) == calls_after_first


def test_background_run_exposes_incremental_steps_while_running(
    make_api: Callable[..., ApiHarness],
) -> None:
    """后台执行期间 GET 详情可见已完成的步骤增量与 running 状态，终态后步骤齐全。"""
    blocking_trend = _BlockingTrend(FakeTrendAdapter(trend_series=_trend_series()))
    llm = _fake_llm(_intent_json("full_pipeline"), VALID_REPORT)
    api = make_api(
        llm=llm,
        amazon=FakeAmazonProductAdapter(search_result=_search_result(), detail=_detail()),
        trend=blocking_trend,
    )
    headers = api.auth_headers("planner")
    post_result: dict[str, object] = {}

    def _do_post() -> None:
        client = TestClient(api.app)
        try:
            resp = client.post(
                RUNS_URL, json={"query": "宠物饮水机后台进度"}, headers=headers
            )
            post_result["status"] = resp.status_code
            post_result["data"] = resp.json()["data"]
        finally:
            client.close()

    thread = threading.Thread(target=_do_post, daemon=True)
    thread.start()
    run_id = None
    try:
        assert blocking_trend.started.wait(timeout=5), "后台未执行到 trend 步骤"
        deadline = time.time() + 5
        while time.time() < deadline:
            listed = api.client.get(RUNS_URL, headers=headers).json()["data"]["items"]
            running = [item for item in listed if item["status"] == "running"]
            if running:
                run_id = running[0]["runId"]
                break
            time.sleep(0.05)
        assert run_id is not None, "未找到 running 运行记录"

        partial = None
        while time.time() < deadline:
            detail = api.client.get(f"{RUNS_URL}/{run_id}", headers=headers).json()["data"]
            if detail["status"] == "running" and detail["steps"]:
                partial = detail
                break
            time.sleep(0.05)
        assert partial is not None, "运行期间未读到步骤增量"
        assert partial["status"] == "running"
        assert [step["step"] for step in partial["steps"]] == ["market_overview"]
        assert partial["steps"][0]["status"] == "completed"
    finally:
        blocking_trend.release.set()
        thread.join(timeout=10)
    assert not thread.is_alive(), "后台线程未在释放后结束"

    assert post_result["status"] == 200
    post_data = post_result["data"]
    assert post_data["status"] == "running"
    assert post_data["steps"] == []

    final_resp = api.client.get(
        f"{RUNS_URL}/{post_data['runId']}", headers=headers
    )
    assert final_resp.status_code == 200, final_resp.text
    final = final_resp.json()["data"]
    assert final["status"] == "completed"
    assert len(final["steps"]) == 9
    assert final["steps"][0]["step"] == "market_overview"
    assert final["steps"][-1]["step"] == "score"


def test_lifespan_cleans_interrupted_running_research_runs(
    make_api: Callable[..., ApiHarness],
) -> None:
    """应用启动清理把遗留 running 研究运行标记 failed 并写入服务重启中断说明。"""
    api = make_api()
    headers = api.auth_headers("planner")
    with api.session_factory() as session:
        service = api.product_research.service(session)
        running, plan = service.start_run("服务重启前遗留调研", created_by="planner")
        assert plan is not None
    run_id = running.run_id

    with TestClient(api.app):
        pass

    detail = api.client.get(f"{RUNS_URL}/{run_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    data = detail.json()["data"]
    assert data["status"] == "failed"
    assert data["message"] == "服务重启，调研被中断"


def test_background_service_build_failure_marks_run_failed(
    make_api: Callable[..., ApiHarness], monkeypatch: pytest.MonkeyPatch
) -> None:
    """后台任务构建服务异常时也把 running 记录标记 failed 并写明原因。"""
    api = make_api()
    headers = api.auth_headers("planner")
    original_service = api.product_research.service
    calls = {"count": 0}

    def flaky_service(session):
        calls["count"] += 1
        if calls["count"] == 2:
            raise RuntimeError("后台容器服务构建失败")
        return original_service(session)

    monkeypatch.setattr(api.product_research, "service", flaky_service)

    resp = api.client.post(
        RUNS_URL, json={"query": "后台构建失败测试"}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["status"] == "running"

    detail = api.client.get(f"{RUNS_URL}/{data['runId']}", headers=headers)
    assert detail.status_code == 200, detail.text
    failed = detail.json()["data"]
    assert failed["status"] == "failed"
    assert "后台容器服务构建失败" in failed["message"]
    assert calls["count"] >= 2


def test_background_execute_error_marks_failed_via_fresh_session(
    make_api: Callable[..., ApiHarness], monkeypatch: pytest.MonkeyPatch
) -> None:
    """后台执行 execute_run 逸出异常时由路由外层用新会话把运行标 failed。"""
    api = make_api()
    headers = api.auth_headers("planner")

    def _boom(self, run_id: str, plan: object):
        raise RuntimeError("execute_run 后台异常")

    monkeypatch.setattr(ProductResearchService, "execute_run", _boom)

    resp = api.client.post(
        RUNS_URL, json={"query": "后台执行异常测试"}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["status"] == "running"

    detail = api.client.get(f"{RUNS_URL}/{data['runId']}", headers=headers)
    assert detail.status_code == 200, detail.text
    failed = detail.json()["data"]
    assert failed["status"] == "failed"
    assert "execute_run 后台异常" in failed["message"]
