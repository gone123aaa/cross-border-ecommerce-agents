"""选品调研步骤选择、数据源切换、海外补充与缓存隔离测试（全离线）。"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest

from contexts.product_research.application.pipeline import Pipeline
from contexts.product_research.application.service import ProductResearchService
from contexts.product_research.domain.models import (
    AmazonProduct,
    AmazonSearchResult,
    Confidence,
    DataSource,
    DomainError,
    Intent,
    Marketplace,
    OverseasBlock,
    OverseasItem,
    OverseasResult,
    PipelineStep,
    RunStatus,
    StepStatus,
    TrendPoint,
    TrendSeries,
)
from contexts.product_research.domain.rules import build_intent_result
from contexts.product_research.infrastructure.fake_data_adapters import (
    FakeAmazonProductAdapter,
    FakeCategoryAdapter,
    FakeKeywordAdapter,
    FakeReviewAdapter,
    FakeSupplierAdapter,
    FakeTrendAdapter,
)
from contexts.product_research.infrastructure.fake_llm_adapter import FakeLLMAdapter
from contexts.product_research.infrastructure.memory_cache import MemoryResearchCache
from contexts.product_research.interface.dependencies import ProductResearchContainer
from shared.infrastructure.config import Settings

NOW = datetime(2026, 12, 26, 8, 0, tzinfo=UTC)


def _intent() -> Any:
    return build_intent_result(
        "宠物饮水机完整调研",
        Intent.FULL_PIPELINE,
        "宠物饮水机",
        Marketplace.US,
        {},
    )


def _product() -> AmazonProduct:
    return AmazonProduct(
        asin="B001",
        title="Pet Water Fountain",
        price=Decimal("29.99"),
        currency="USD",
        rating=4.6,
        review_count=600,
        brand="BrandA",
        url="https://www.amazon.com/dp/B001",
        image_url="",
        source=DataSource.LIVE,
        fetched_at=NOW,
    )


def _search_result(source_name: str = "Amazon") -> AmazonSearchResult:
    return AmazonSearchResult(
        keyword="宠物饮水机",
        marketplace=Marketplace.US,
        products=(_product(),),
        source=DataSource.LIVE,
        source_name=source_name,
        fetched_at=NOW,
        confidence=Confidence.HIGH,
        available=True,
    )


def _trend_series() -> TrendSeries:
    months = [date(2025, m, 15) for m in range(1, 13)]
    values = [Decimal("10")] * 6 + [Decimal("20")] * 6
    return TrendSeries(
        keyword="宠物饮水机",
        marketplace=Marketplace.US,
        timeframe="12m",
        points=tuple(
            TrendPoint(date=d.isoformat()[:7], value=v) for d, v in zip(months, values, strict=True)
        ),
        source=DataSource.LIVE,
        source_name="Google Trends",
        fetched_at=NOW,
        confidence=Confidence.HIGH,
        available=True,
    )


class FakeOverseas:
    def __init__(self, available: bool = True) -> None:
        self.available = available
        self.calls: list[tuple[str, tuple[str, ...]]] = []

    def fetch_overseas(self, keyword, marketplace=Marketplace.US, sources=(), limit=10):
        self.calls.append((keyword, tuple(sources)))
        return OverseasResult(
            keyword=keyword,
            marketplace=marketplace,
            blocks=(
                OverseasBlock(
                    key="walmart_search",
                    label="Walmart 商品搜索",
                    source=DataSource.LIVE if self.available else DataSource.FALLBACK,
                    source_name="Walmart via okdata（walmart.products.search）",
                    fetched_at=NOW,
                    available=self.available,
                    items=(
                        OverseasItem(
                            title="Camp Coffee Kettle",
                            url="https://walmart.example/1",
                            price=Decimal("25.00"),
                            currency="USD",
                        ),
                    )
                    if self.available
                    else (),
                ),
            ),
        )


def _pipeline(overseas: Any = None) -> Pipeline:
    return Pipeline(
        FakeAmazonProductAdapter(search_result=_search_result()),
        FakeTrendAdapter(trend_series=_trend_series()),
        category=FakeCategoryAdapter(),
        review=FakeReviewAdapter(),
        keyword=FakeKeywordAdapter(),
        supplier=FakeSupplierAdapter(),
        overseas=overseas,
    )


def test_pipeline_selected_steps_skips_unselected_and_always_runs_profit_score():
    result = _pipeline().run(_intent(), selected_steps=frozenset({PipelineStep.PROFIT}))
    statuses = {step.step: step.status for step in result.state.steps}
    assert statuses[PipelineStep.PROFIT] is StepStatus.COMPLETED
    assert statuses[PipelineStep.SCORE] is StepStatus.COMPLETED
    for step in (
        PipelineStep.MARKET_OVERVIEW,
        PipelineStep.TREND,
        PipelineStep.CATEGORY,
        PipelineStep.COMPETITOR,
        PipelineStep.REVIEW,
        PipelineStep.KEYWORD,
        PipelineStep.SUPPLIER,
    ):
        assert statuses[step] is StepStatus.SKIPPED
    assert set(result.outputs) == {PipelineStep.PROFIT, PipelineStep.SCORE}
    skipped = result.state.get_step(PipelineStep.TREND)
    assert "未选择该分析维度" in skipped.message
    assert result.state.status is RunStatus.COMPLETED


def test_pipeline_overseas_data_attached_to_market_overview_only_when_sources_selected():
    overseas = FakeOverseas()
    result = _pipeline(overseas=overseas).run(_intent(), overseas_sources=("walmart",))
    assert overseas.calls == [("宠物饮水机", ("walmart",))]
    market = result.outputs[PipelineStep.MARKET_OVERVIEW]
    assert market.data["overseas"]["available"] is True
    block = market.data["overseas"]["blocks"][0]
    assert block["key"] == "walmart_search"
    assert block["source"] == "live"
    assert "via okdata" in block["source_name"]
    assert block["items"][0]["title"] == "Camp Coffee Kettle"
    assert block["items"][0]["price"] == 25.0

    overseas2 = FakeOverseas()
    result2 = _pipeline(overseas=overseas2).run(_intent())
    assert overseas2.calls == []
    assert "overseas" not in result2.outputs[PipelineStep.MARKET_OVERVIEW].data


def test_pipeline_overseas_failure_does_not_break_market_overview():
    class Broken:
        def fetch_overseas(self, *args, **kwargs):
            raise RuntimeError("boom")

    result = _pipeline(overseas=Broken()).run(_intent(), overseas_sources=("walmart",))
    market = result.outputs[PipelineStep.MARKET_OVERVIEW]
    assert market.status is StepStatus.COMPLETED
    assert market.data["overseas"]["available"] is False
    assert "海外补充数据不可用" in market.data["overseas"]["message"]


class _RecordingOrchestrator:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def run(self, query, **kwargs):
        self.calls.append({"query": query, **kwargs})
        from contexts.product_research.application.dto import ExecutionPath, ResearchResult

        return ResearchResult(
            intent_result=build_intent_result(query, Intent.PROFIT, query, Marketplace.US, {}),
            path=ExecutionPath.SINGLE_STEP,
            state=None,
            outputs={},
            answer="ok",
        )


class _Repo:
    def __init__(self) -> None:
        self.records = []

    def save(self, record):
        self.records.append(record)
        return record

    def update_run(self, record):
        for index, existing in enumerate(self.records):
            if existing.run_id == record.run_id:
                self.records[index] = record
                return record
        self.records.append(record)
        return record

    def append_step(self, run_id, step):
        for index, existing in enumerate(self.records):
            if existing.run_id != run_id:
                continue
            steps = list(existing.steps)
            for position, current in enumerate(steps):
                if current.step == step.step:
                    steps[position] = step
                    break
            else:
                steps.append(step)
            from dataclasses import replace

            self.records[index] = replace(existing, steps=tuple(steps))
            return

    def mark_running_runs_failed(self, message):
        return 0

    def get(self, run_id):
        return None

    def list_page(self, page, page_size):
        return [], 0


def _service(orchestrator, cache=None):
    return ProductResearchService(
        orchestrator=orchestrator,
        repository=_Repo(),
        cache=cache,
    )


def test_service_validates_and_passes_data_source_steps_and_overseas():
    orchestrator = _RecordingOrchestrator()
    service = _service(orchestrator)
    service.create_run(
        "宠物饮水机",
        created_by="planner",
        data_source="okdata",
        steps=["market_overview", "trend"],
        overseas_sources=["walmart"],
    )
    call = orchestrator.calls[-1]
    assert call["selected_steps"] == (PipelineStep.MARKET_OVERVIEW, PipelineStep.TREND)
    assert call["overseas_sources"] == ("walmart",)

    service.create_run("宠物饮水机", created_by="planner")
    assert "selected_steps" not in orchestrator.calls[-1]
    assert "overseas_sources" not in orchestrator.calls[-1]

    with pytest.raises(DomainError):
        service.create_run("x", created_by="planner", data_source="bad")
    with pytest.raises(DomainError):
        service.create_run("x", created_by="planner", steps=["bad"])
    with pytest.raises(DomainError):
        service.create_run("x", created_by="planner", steps=["profit"])
    with pytest.raises(DomainError):
        service.create_run("x", created_by="planner", overseas_sources=["bad"])
    with pytest.raises(DomainError):
        service.create_run(
            "x",
            created_by="planner",
            steps=["profit"],
            overseas_sources=["walmart"],
        )


def test_service_cache_key_isolates_selection_options():
    orchestrator = _RecordingOrchestrator()
    cache = MemoryResearchCache(ttl_hours=6)
    service = _service(orchestrator, cache=cache)
    service.create_run("宠物饮水机", created_by="planner")
    service.create_run("宠物饮水机", created_by="planner")
    assert len(orchestrator.calls) == 1
    service.create_run("宠物饮水机", created_by="planner", steps=["trend"])
    assert len(orchestrator.calls) == 2
    service.create_run("宠物饮水机", created_by="planner", data_source="okdata")
    assert len(orchestrator.calls) == 3


class FakeOkData:
    source_name = "OKData"

    def __init__(self, available: bool) -> None:
        self.available = available

    def search_products(self, keyword, marketplace=Marketplace.US, limit=10):
        if not self.available:
            return AmazonSearchResult(
                keyword=keyword,
                marketplace=marketplace,
                products=(),
                source=DataSource.FALLBACK,
                source_name=self.source_name,
                fetched_at=NOW,
                confidence=Confidence.LOW,
                available=False,
                message="okdata down",
            )
        return _search_result(source_name="OKData · 亚马逊商品搜索")


def _container(okdata: Any, amazon: Any) -> ProductResearchContainer:
    settings = Settings(
        _env_file=None,
        jwt_secret="unit-test-jwt-secret",
        okdata_api_key="okd_test_key",
        research_data_source="scraper",
    )
    intent_text = json.dumps(
        {
            "intent": "full_pipeline",
            "keyword": "宠物饮水机",
            "marketplace": "US",
            "additional_params": {},
        }
    )
    return ProductResearchContainer(
        settings,
        session_factory=None,  # type: ignore[arg-type]
        llm=FakeLLMAdapter([intent_text, "# 报告\n\n内容"]),
        amazon=amazon,
        trend=FakeTrendAdapter(trend_series=_trend_series()),
        category=FakeCategoryAdapter(),
        review=FakeReviewAdapter(),
        keyword=FakeKeywordAdapter(),
        supplier=FakeSupplierAdapter(),
        okdata=okdata,
    )


def _run_market_only(container: ProductResearchContainer, source: str):
    orchestrator = container._build_orchestrator(source)
    return orchestrator.run("宠物饮水机", selected_steps=[PipelineStep.MARKET_OVERVIEW])


def test_container_data_source_selection_scraper_okdata_and_auto():
    scraper = FakeAmazonProductAdapter(search_result=_search_result(source_name="Amazon 抓取"))
    ok_result = _run_market_only(_container(FakeOkData(True), scraper), "okdata")
    assert ok_result.outputs[PipelineStep.MARKET_OVERVIEW].data["source_name"].startswith("OKData")

    scraper_result = _run_market_only(_container(FakeOkData(True), scraper), "scraper")
    assert scraper_result.outputs[PipelineStep.MARKET_OVERVIEW].data["source_name"] == "Amazon 抓取"

    auto_ok = _run_market_only(_container(FakeOkData(True), scraper), "auto")
    assert auto_ok.outputs[PipelineStep.MARKET_OVERVIEW].data["source_name"].startswith("OKData")

    auto_fallback = _run_market_only(_container(FakeOkData(False), scraper), "auto")
    assert auto_fallback.outputs[PipelineStep.MARKET_OVERVIEW].data["source_name"] == "Amazon 抓取"
