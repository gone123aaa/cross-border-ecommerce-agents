"""选品调研综合评分步骤分档口径单元测试（离线）。"""

from contexts.product_research.application.dto import StepOutput
from contexts.product_research.application.steps import run_score_step
from contexts.product_research.domain.models import (
    Confidence,
    DataSource,
    Intent,
    IntentResult,
    Marketplace,
    PipelineStep,
    StepStatus,
)
from contexts.product_research.domain.rules import build_intent_result

NOW_TEXT = "2026-12-24T08:00:00+00:00"


def _intent() -> IntentResult:
    return build_intent_result(
        "宠物饮水机完整调研", Intent.FULL_PIPELINE, "宠物饮水机", Marketplace.US, {}
    )


def _output(
    step: PipelineStep,
    data: dict,
    *,
    status: StepStatus = StepStatus.COMPLETED,
) -> StepOutput:
    return StepOutput(
        step=step,
        status=status,
        source=DataSource.LIVE,
        confidence=Confidence.HIGH,
        data=data,
    )


def _market(review_average: float | None = 300.0, cr3: float | None = 0.5,
            brand_count: int = 6) -> StepOutput:
    return _output(
        PipelineStep.MARKET_OVERVIEW,
        {
            "available": True,
            "review_stats": {"average": review_average},
            "brand_concentration": cr3,
            "brand_count": brand_count,
            "fetched_at": NOW_TEXT,
        },
    )


def _trend(direction: str = "up", growth: float = 0.2) -> StepOutput:
    return _output(
        PipelineStep.TREND,
        {"available": True, "direction": direction, "growth_rate": growth},
    )


def _profit(margin: float = 0.3) -> StepOutput:
    return _output(
        PipelineStep.PROFIT,
        {"profit_margin_rate": margin, "meets_target": True},
    )


def _supplier(count: int = 5, *, available: bool = True) -> StepOutput:
    return _output(
        PipelineStep.SUPPLIER,
        {
            "available": available,
            "supplier_count": count,
            "suppliers": [{"name": f"S{i}"} for i in range(count)],
        },
    )


def _score(outputs: dict[PipelineStep, StepOutput]) -> StepOutput:
    intent = _intent()
    full: dict[PipelineStep, StepOutput] = {
        PipelineStep.MARKET_OVERVIEW: _market(),
        PipelineStep.TREND: _trend(),
        PipelineStep.PROFIT: _profit(),
    }
    full.update(outputs)
    return run_score_step(full, intent)


def test_score_market_demand_tiers() -> None:
    """市场需求按样本平均评论数分档：>=500→90、>=200→75、>=50→60、>0→40、无→0。"""
    cases = [(500.0, "90.0"), (200.0, "75.0"), (50.0, "60.0"), (1.0, "40.0")]
    for average, expected in cases:
        out = _score({PipelineStep.MARKET_OVERVIEW: _market(review_average=average)})
        assert out.data["score_breakdown"]["market_demand"] == float(expected)
    no_data = _score({PipelineStep.MARKET_OVERVIEW: _market(review_average=None)})
    assert no_data.data["score_breakdown"]["market_demand"] == 0.0


def test_score_trend_tiers() -> None:
    """趋势：up 且增长率>=0.3→95、其余 up→85、stable→60、down→20、不可用→0。"""
    cases = [
        (_trend("up", 0.3), 95.0),
        (_trend("up", 0.29), 85.0),
        (_trend("stable", 0.0), 60.0),
        (_trend("down", -0.5), 20.0),
    ]
    for output, expected in cases:
        out = _score({PipelineStep.TREND: output})
        assert out.data["score_breakdown"]["trend"] == expected
    unavailable = _output(
        PipelineStep.TREND, {"available": False, "direction": "stable", "growth_rate": 0}
    )
    out = _score({PipelineStep.TREND: unavailable})
    assert out.data["score_breakdown"]["trend"] == 0.0
    assert "trend" in out.data["missing_dimensions"]


def test_score_competition_tiers() -> None:
    """竞争：CR3<0.4 且品牌数>=5→85、CR3<0.6→65、其余 40、无数据→0。"""
    assert _score({PipelineStep.MARKET_OVERVIEW: _market(cr3=0.3, brand_count=5)}).data[
        "score_breakdown"
    ]["competition"] == 85.0
    assert _score({PipelineStep.MARKET_OVERVIEW: _market(cr3=0.3, brand_count=4)}).data[
        "score_breakdown"
    ]["competition"] == 65.0
    assert _score({PipelineStep.MARKET_OVERVIEW: _market(cr3=0.5, brand_count=8)}).data[
        "score_breakdown"
    ]["competition"] == 65.0
    assert _score({PipelineStep.MARKET_OVERVIEW: _market(cr3=0.7, brand_count=8)}).data[
        "score_breakdown"
    ]["competition"] == 40.0
    assert _score({PipelineStep.MARKET_OVERVIEW: _market(cr3=None, brand_count=8)}).data[
        "score_breakdown"
    ]["competition"] == 0.0


def test_score_competition_falls_back_to_competitor_brands() -> None:
    """市场概览缺品牌集中度时，用竞品步骤的品牌列表计算 CR3 兜底。"""
    competitors = _output(
        PipelineStep.COMPETITOR,
        {
            "available": True,
            "competitors": [
                {"asin": f"B{i}", "brand": f"Brand{i}"} for i in range(10)
            ],
        },
    )
    out = _score(
        {
            PipelineStep.MARKET_OVERVIEW: _market(cr3=None, brand_count=0),
            PipelineStep.COMPETITOR: competitors,
            PipelineStep.SUPPLIER: _supplier(5),
        }
    )
    assert out.data["score_breakdown"]["competition"] == 85.0
    assert "competition" not in out.data["missing_dimensions"]
    assert out.message == ""
    assert out.confidence is Confidence.HIGH

    no_brand = _output(
        PipelineStep.COMPETITOR,
        {"available": True, "competitors": [{"asin": "B1", "brand": ""}]},
    )
    missing = _score(
        {
            PipelineStep.MARKET_OVERVIEW: _market(cr3=None, brand_count=0),
            PipelineStep.COMPETITOR: no_brand,
            PipelineStep.SUPPLIER: _supplier(5),
        }
    )
    assert missing.data["score_breakdown"]["competition"] == 0.0
    assert "competition" in missing.data["missing_dimensions"]


def test_score_profit_and_supply_chain_tiers() -> None:
    """盈利按利润率分档：>=0.35→95、>=0.25→80、>=0.15→50、其余 20；无供应商数据供应链为 0。"""
    assert _score({PipelineStep.PROFIT: _profit(0.35)}).data["score_breakdown"][
        "profit"
    ] == 95.0
    assert _score({PipelineStep.PROFIT: _profit(0.25)}).data["score_breakdown"][
        "profit"
    ] == 80.0
    assert _score({PipelineStep.PROFIT: _profit(0.15)}).data["score_breakdown"][
        "profit"
    ] == 50.0
    assert _score({PipelineStep.PROFIT: _profit(0.1)}).data["score_breakdown"][
        "profit"
    ] == 20.0
    missing_profit = _score({PipelineStep.PROFIT: _output(PipelineStep.PROFIT, {})})
    assert missing_profit.data["score_breakdown"]["profit"] == 0.0
    assert "profit" in missing_profit.data["missing_dimensions"]
    assert missing_profit.data["score_breakdown"]["supply_chain"] == 0.0
    assert "supply_chain" in missing_profit.data["missing_dimensions"]


def test_score_supply_chain_tiers() -> None:
    """供应链按可用供应商数量分档：>=5→90、3-4→75、1-2→60、0 家或不可用→0 并记缺失。"""
    assert _score({PipelineStep.SUPPLIER: _supplier(5)}).data["score_breakdown"][
        "supply_chain"
    ] == 90.0
    assert _score({PipelineStep.SUPPLIER: _supplier(4)}).data["score_breakdown"][
        "supply_chain"
    ] == 75.0
    assert _score({PipelineStep.SUPPLIER: _supplier(3)}).data["score_breakdown"][
        "supply_chain"
    ] == 75.0
    assert _score({PipelineStep.SUPPLIER: _supplier(2)}).data["score_breakdown"][
        "supply_chain"
    ] == 60.0
    assert _score({PipelineStep.SUPPLIER: _supplier(1)}).data["score_breakdown"][
        "supply_chain"
    ] == 60.0
    zero = _score({PipelineStep.SUPPLIER: _supplier(0)})
    assert zero.data["score_breakdown"]["supply_chain"] == 0.0
    assert "supply_chain" in zero.data["missing_dimensions"]
    unavailable = _score({PipelineStep.SUPPLIER: _supplier(5, available=False)})
    assert unavailable.data["score_breakdown"]["supply_chain"] == 0.0
    assert "supply_chain" in unavailable.data["missing_dimensions"]


def test_score_supply_count_falls_back_to_supplier_list() -> None:
    """supplier_count 缺失时按 suppliers 列表长度回退计算供应链得分。"""
    out = _score(
        {
            PipelineStep.SUPPLIER: _output(
                PipelineStep.SUPPLIER,
                {
                    "available": True,
                    "suppliers": [{"name": "A"}, {"name": "B"}, {"name": "C"}],
                },
            )
        }
    )
    assert out.data["score_breakdown"]["supply_chain"] == 75.0
    assert "supply_chain" not in out.data["missing_dimensions"]


def test_score_with_suppliers_applies_supply_chain_weight() -> None:
    """默认维度 + 5 家供应商：90*0.30+85*0.15+85*0.25+80*0.20+90*0.10 = 86.0，等级 A。"""
    out = _score(
        {
            PipelineStep.MARKET_OVERVIEW: _market(
                review_average=600.0, cr3=0.3, brand_count=8
            ),
            PipelineStep.SUPPLIER: _supplier(5),
        }
    )
    assert out.data["overall_score"] == 86.0
    assert out.data["score_breakdown"]["supply_chain"] == 90.0
    assert out.data["grade"] == "A"
    assert out.data["missing_dimensions"] == []
    assert out.confidence is Confidence.HIGH


def test_score_aggregates_weighted_result_and_metadata() -> None:
    """按固定权重聚合总分、等级、推荐动作与建议，并标注来源与置信度。"""
    out = _score(
        {
            PipelineStep.MARKET_OVERVIEW: _market(review_average=600.0, cr3=0.3,
                                                 brand_count=8),
        }
    )
    data = out.data
    # 90*0.30 + 85*0.15 + 85*0.25 + 80*0.20 + 0*0.10 = 27+12.75+21.25+16 = 77.0
    assert data["overall_score"] == 77.0
    assert data["score_breakdown"] == {
        "market_demand": 90.0,
        "trend": 85.0,
        "competition": 85.0,
        "profit": 80.0,
        "supply_chain": 0.0,
    }
    assert data["weights"]["market_demand"] == 0.3
    assert data["grade"] == "B"
    assert data["recommendation"] == "go"
    assert data["advice"]
    assert data["missing_dimensions"] == ["supply_chain"]
    assert out.confidence is Confidence.LOW
    assert out.source is DataSource.MIXED
    assert out.message
    assert out.llm_calls == 0
    assert data["available"] is True


def test_score_without_any_upstream_data_falls_back() -> None:
    """无任何前置数据时五维均为 0，来源 fallback、置信度 Low。"""
    out = run_score_step({}, _intent())
    assert out.status is StepStatus.COMPLETED
    assert out.source is DataSource.FALLBACK
    assert out.confidence is Confidence.LOW
    assert out.data["overall_score"] == 0.0
    assert out.data["grade"] == "D"
    assert out.data["recommendation"] == "abandon"
    assert out.data["available"] is False
    assert set(out.data["missing_dimensions"]) == {
        "market_demand",
        "trend",
        "competition",
        "profit",
        "supply_chain",
    }
