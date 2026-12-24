"""选品调研趋势与利润步骤确定性单元测试（离线）。"""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from contexts.product_research.application.steps import run_profit_step, run_trend_step
from contexts.product_research.domain.models import (
    Confidence,
    DataSource,
    DomainError,
    Intent,
    IntentResult,
    Marketplace,
    ProfitInput,
    SizeTier,
    StepStatus,
    TrendDirection,
    TrendPoint,
    TrendSeries,
)
from contexts.product_research.domain.rules import build_intent_result, calculate_profit
from contexts.product_research.infrastructure.fake_data_adapters import FakeTrendAdapter

NOW = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)


def _intent(
    query: str = "宠物饮水机完整调研",
    *,
    keyword: str = "宠物饮水机",
    marketplace: Marketplace = Marketplace.US,
    params: dict | None = None,
) -> IntentResult:
    return build_intent_result(
        query, Intent.FULL_PIPELINE, keyword, marketplace, params or {}
    )


def _series(points: list[tuple[str, str]], *, available: bool = True) -> TrendSeries:
    return TrendSeries(
        keyword="宠物饮水机",
        marketplace=Marketplace.US,
        timeframe="12m",
        points=tuple(TrendPoint(date=d, value=Decimal(v)) for d, v in points),
        source=DataSource.LIVE,
        source_name="Google Trends",
        fetched_at=NOW,
        confidence=Confidence.HIGH if available else Confidence.LOW,
        available=available,
        message="" if available else "数据不可用",
    )


# ---------- 趋势步骤 ----------


def test_trend_step_aggregates_monthly_peak_yoy_and_direction() -> None:
    """原始点按月聚合（同月求均值），输出峰值月份、同比增速与方向。"""
    adapter = FakeTrendAdapter(
        trend_series=_series(
            [
                ("2025-01-05", "40"),
                ("2025-01-25", "60"),  # 1 月均值 50
                ("2025-02-10", "55"),
                ("2026-01-10", "100"),  # 最新月 100，去年同月 50 → 同比 +100%
                ("2026-02-10", "110"),  # 峰值月
            ]
        )
    )
    output = run_trend_step(adapter, _intent())

    assert output.step.value == "trend"
    assert output.status is StepStatus.COMPLETED
    assert output.source is DataSource.LIVE
    assert output.llm_calls == 0
    data = output.data
    assert data["direction"] == TrendDirection.UP.value
    assert data["trend_data"] == [
        {"date": "2025-01", "value": 50.0},
        {"date": "2025-02", "value": 55.0},
        {"date": "2026-01", "value": 100.0},
        {"date": "2026-02", "value": 110.0},
    ]
    assert data["peak_months"] == ["2026-02"]
    assert data["yoy_growth"] == pytest.approx(1.0)
    assert data["available"] is True
    assert data["source"] == DataSource.LIVE.value
    assert output.confidence is Confidence.MEDIUM
    assert adapter.calls == [("宠物饮水机", Marketplace.US, "12m")]


def test_trend_step_uses_timeframe_from_additional_params() -> None:
    """additional_params 中的 timeframe 透传给趋势适配器。"""
    adapter = FakeTrendAdapter(trend_series=_series([("2026-01-01", "50"), ("2026-02-01", "60")]))
    run_trend_step(adapter, _intent(params={"timeframe": "5y"}))
    assert adapter.calls == [("宠物饮水机", Marketplace.US, "5y")]


def test_trend_step_multiple_peak_months_sorted() -> None:
    """多个并列峰值月份按时间顺序全部返回。"""
    adapter = FakeTrendAdapter(
        trend_series=_series(
            [
                ("2026-03-01", "100"),
                ("2026-01-01", "80"),
                ("2026-02-01", "100"),
            ]
        )
    )
    output = run_trend_step(adapter, _intent())
    assert output.data["peak_months"] == ["2026-02", "2026-03"]


def test_trend_step_down_direction() -> None:
    """后半段明显低于前半段时方向为 down。"""
    adapter = FakeTrendAdapter(
        trend_series=_series(
            [
                ("2025-01-01", "100"),
                ("2025-02-01", "100"),
                ("2025-03-01", "50"),
                ("2025-04-01", "50"),
            ]
        )
    )
    output = run_trend_step(adapter, _intent())
    assert output.data["direction"] == TrendDirection.DOWN.value
    assert output.data["growth_rate"] == pytest.approx(-0.5)
    assert output.data["yoy_growth"] is None


def test_trend_step_unavailable_series_returns_stable_low() -> None:
    """趋势不可用时返回 stable + Low 并保留说明。"""
    adapter = FakeTrendAdapter()
    output = run_trend_step(adapter, _intent())

    assert output.step.value == "trend"
    assert output.status is StepStatus.COMPLETED
    assert output.source is DataSource.FALLBACK
    assert output.confidence is Confidence.LOW
    assert output.data["direction"] == TrendDirection.STABLE.value
    assert output.data["available"] is False
    assert output.data["trend_data"] == []
    assert output.data["peak_months"] == []
    assert output.data["yoy_growth"] is None
    assert "兜底" in output.message


def test_trend_step_available_flag_false_with_points_still_low() -> None:
    """适配器标记 unavailable 时即使有点也按不可用处理。"""
    adapter = FakeTrendAdapter(
        trend_series=_series([("2026-01-01", "10"), ("2026-02-01", "90")], available=False)
    )
    output = run_trend_step(adapter, _intent())
    assert output.data["direction"] == TrendDirection.STABLE.value
    assert output.data["available"] is False
    assert output.confidence is Confidence.LOW


def test_trend_step_invalid_point_date_raises_domain_error() -> None:
    """日期格式非法时抛出领域异常，由编排层降级。"""
    adapter = FakeTrendAdapter(trend_series=_series([("not-a-date", "10")]))
    with pytest.raises(DomainError):
        run_trend_step(adapter, _intent())


# ---------- 利润步骤 ----------


def test_profit_step_uses_defaults_and_matches_domain_calculation() -> None:
    """无附加参数时使用默认售价 $29.99、成本 $8.50、目标利润率 25%。"""
    output = run_profit_step(_intent(marketplace=Marketplace.US))
    expected = calculate_profit(ProfitInput(marketplace=Marketplace.US))

    assert output.step.value == "profit"
    assert output.status is StepStatus.COMPLETED
    assert output.llm_calls == 0
    assert output.data["selling_price"] == float(expected.selling_price)
    assert output.data["cost_price"] == float(expected.cost_price)
    assert output.data["total_fees"] == float(expected.total_fees)
    assert output.data["net_profit"] == float(expected.net_profit)
    assert output.data["profit_margin_rate"] == float(expected.profit_margin_rate)
    assert output.data["profit_margin_percent"] == float(expected.profit_margin_percent)
    assert output.data["target_margin_rate"] == float(expected.target_margin_rate)
    assert output.data["meets_target"] is expected.meets_target
    assert output.data["marketplace"] == "US"
    assert output.data["currency"] == "USD"


def test_profit_step_additional_params_override_defaults() -> None:
    """additional_params 中的数值参数覆盖默认输入并重新计算。"""
    params = {
        "selling_price": 49.99,
        "cost_price": "15.00",
        "weight_lb": 2.5,
        "size_tier": "large_standard",
        "storage_fee": 0.8,
        "shipping_cost": 3.5,
        "duty_rate": 0.08,
        "commission_rate": 0.12,
        "target_margin": 0.2,
        "currency": "USD",
        "unknown_key": "ignored",
    }
    output = run_profit_step(_intent(params=params))
    expected = calculate_profit(
        ProfitInput(
            selling_price=Decimal("49.99"),
            cost_price=Decimal("15.00"),
            weight_lb=Decimal("2.5"),
            size_tier=SizeTier.LARGE_STANDARD,
            storage_fee=Decimal("0.8"),
            shipping_cost=Decimal("3.5"),
            duty_rate=Decimal("0.08"),
            commission_rate=Decimal("0.12"),
        ),
        target_margin=Decimal("0.2"),
    )
    assert output.data["selling_price"] == 49.99
    assert output.data["net_profit"] == float(expected.net_profit)
    assert output.data["profit_margin_rate"] == float(expected.profit_margin_rate)
    assert output.data["target_margin_rate"] == 0.2
    assert output.data["meets_target"] is expected.meets_target


def test_profit_step_below_target_marks_meets_target_false() -> None:
    """利润率低于目标时 meets_target 为 False，供 Pipeline 判定提前终止。"""
    output = run_profit_step(_intent(params={"selling_price": 20, "cost_price": 12}))
    assert output.data["profit_margin_rate"] < output.data["target_margin_rate"]
    assert output.data["meets_target"] is False


def test_profit_step_invalid_numeric_param_raises_domain_error() -> None:
    """数值参数无法解析时抛 DomainError，而不是静默使用默认值。"""
    with pytest.raises(DomainError):
        run_profit_step(_intent(params={"selling_price": "abc"}))


def test_profit_step_boolean_param_rejected() -> None:
    """布尔值不能冒充数值参数。"""
    with pytest.raises(DomainError):
        run_profit_step(_intent(params={"cost_price": True}))


def test_profit_step_invalid_size_tier_raises_domain_error() -> None:
    """尺寸档位非法时抛 DomainError。"""
    with pytest.raises(DomainError):
        run_profit_step(_intent(params={"size_tier": "huge"}))


def test_profit_step_non_positive_price_raises_domain_error() -> None:
    """售价非正时由领域计算抛 DomainError。"""
    with pytest.raises(DomainError):
        run_profit_step(_intent(params={"selling_price": 0}))
