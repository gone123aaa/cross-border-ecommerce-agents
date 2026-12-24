"""阶段 2：Google Trends 趋势适配器离线测试（伪 pytrends 客户端，不触网、不读 .env）。"""

from __future__ import annotations

import random
from datetime import UTC, datetime
from decimal import Decimal

import pandas as pd
import pytest

from contexts.product_research.domain.models import (
    Confidence,
    DataSource,
    Marketplace,
    TrendDirection,
)
from contexts.product_research.domain.rules import evaluate_trend
from contexts.product_research.infrastructure.compliance_http import CrawlerPolicy
from contexts.product_research.infrastructure.google_trends_adapter import GoogleTrendsAdapter

NOW = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)
POLICY = CrawlerPolicy(
    timeout_seconds=10.0,
    max_retries=1,
    min_delay_seconds=1.0,
    max_delay_seconds=2.0,
)


def _frame(
    values: list[float], dates: list[str] | None = None, partial: bool = True
) -> pd.DataFrame:
    """构造与 pytrends interest_over_time 形状一致的 DataFrame。"""
    dates = dates or [f"2026-{month:02d}-01" for month in range(1, len(values) + 1)]
    data = {"mouse": values}
    if partial:
        data["isPartial"] = [False] * len(values)
    return pd.DataFrame(data, index=pd.to_datetime(dates))


class _FakePytrendsClient:
    """记录 build_payload 并依次返回预设结果/异常的伪 pytrends 客户端。"""

    def __init__(self, state: dict) -> None:
        self._state = state

    def build_payload(self, kw_list, cat=0, timeframe="today 12-m", geo="", gprop=""):
        self._state["payloads"].append(
            {
                "kw_list": list(kw_list),
                "cat": cat,
                "timeframe": timeframe,
                "geo": geo,
                "gprop": gprop,
            }
        )

    def interest_over_time(self):
        outcomes = self._state["outcomes"]
        outcome = outcomes.pop(0) if len(outcomes) > 1 else outcomes[0]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _adapter(
    outcomes: list,
    *,
    policy: CrawlerPolicy = POLICY,
    sleeps: list[float] | None = None,
) -> tuple[GoogleTrendsAdapter, dict]:
    """构造注入伪工厂、假睡眠与预设随机源的趋势适配器。"""
    state: dict = {"outcomes": list(outcomes), "payloads": [], "factory_calls": []}
    sleeps = sleeps if sleeps is not None else []

    def factory(hl: str, timeout: float) -> _FakePytrendsClient:
        state["factory_calls"].append((hl, timeout))
        return _FakePytrendsClient(state)

    adapter = GoogleTrendsAdapter(
        policy,
        client_factory=factory,
        sleep=sleeps.append,
        rng=random.Random(7),
        now=lambda: NOW,
    )
    return adapter, state


@pytest.mark.parametrize(
    ("marketplace", "hl", "geo", "label"),
    [
        (Marketplace.US, "en-US", "", "美国"),
        (Marketplace.UK, "uk-UK", "GB", "英国"),
        (Marketplace.DE, "de-DE", "DE", "德国"),
        (Marketplace.JP, "jp-JP", "JP", "日本"),
        (Marketplace.CA, "ca-CA", "CA", "加拿大"),
    ],
)
def test_fetch_trend_maps_marketplace_hl_geo_and_timeframe(marketplace, hl, geo, label):
    """站点映射到 pytrends 的 hl/geo，时间范围映射为 hoy-style字符串。"""
    frame = _frame([50.0, 60.5], partial=True)
    adapter, state = _adapter([frame])

    result = adapter.fetch_trend("mouse", marketplace, "12m")

    assert state["factory_calls"] == [(hl, 10.0)]
    assert state["payloads"] == [
        {
            "kw_list": ["mouse"],
            "cat": 0,
            "timeframe": "today 12-m",
            "geo": geo,
            "gprop": "",
        }
    ]
    assert result.available is True
    assert result.source is DataSource.LIVE
    assert result.confidence is Confidence.LOW
    assert result.keyword == "mouse"
    assert result.marketplace is marketplace
    assert result.timeframe == "12m"
    assert result.source_name == f"Google Trends（{label}）"
    assert result.fetched_at == NOW
    assert result.message == ""
    assert [(p.date, p.value) for p in result.points] == [
        ("2026-01-01", Decimal("50")),
        ("2026-02-01", Decimal("60.5")),
    ]


@pytest.mark.parametrize(
    ("timeframe", "expected"),
    [
        ("12m", "today 12-m"),
        ("3m", "today 3-m"),
        ("6m", "today 6-m"),
        ("30d", "now 30-d"),
        ("5y", "today 5-y"),
        ("today 12-m", "today 12-m"),
        ("2026-01-01 2026-06-01", "2026-01-01 2026-06-01"),
    ],
)
def test_fetch_trend_timeframe_mapping(timeframe: str, expected: str):
    """常用时间范围别名映射到 pytrends timeframe 字符串。"""
    adapter, state = _adapter([_frame([10.0, 20.0])])
    adapter.fetch_trend("mouse", Marketplace.US, timeframe)
    assert state["payloads"][0]["timeframe"] == expected


def test_fetch_trend_six_months_alias_passes_today_6m_and_keeps_raw_timeframe():
    """6m 别名传给 pytrends 为 today 6-m，返回序列仍保留原始 timeframe 字符串。"""
    adapter, state = _adapter([_frame([10.0, 20.0])])

    result = adapter.fetch_trend("mouse", Marketplace.US, "6m")

    assert state["payloads"][0]["timeframe"] == "today 6-m"
    assert result.available is True
    assert result.source is DataSource.LIVE
    assert result.timeframe == "6m"
    assert [(p.date, p.value) for p in result.points] == [
        ("2026-01-01", Decimal("10")),
        ("2026-02-01", Decimal("20")),
    ]


def test_fetch_trend_six_months_alias_does_not_bypass_blocked_status():
    """6m 别名场景下 403 仍不重试、不绕过，直接返回 fallback 空序列。"""
    class _ForbiddenError(Exception):
        status_code = 403

    adapter, state = _adapter([_ForbiddenError("status 403")])

    result = adapter.fetch_trend("mouse", Marketplace.US, "6m")

    assert state["payloads"][0]["timeframe"] == "today 6-m"
    assert len(state["payloads"]) == 1
    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.timeframe == "6m"
    assert "403" in result.message
    assert "未尝试绕过" in result.message


def test_fetch_trend_confidence_scales_with_point_count():
    """趋势序列置信度按点数计算：≥8 High、≥4 Medium、<4 Low。"""
    cases = [
        (8, Confidence.HIGH),
        (4, Confidence.MEDIUM),
        (3, Confidence.LOW),
    ]
    for count, expected in cases:
        adapter, _ = _adapter([_frame([float(i + 1) for i in range(count)])])
        result = adapter.fetch_trend("mouse", Marketplace.US, "12m")
        assert result.available is True
        assert result.confidence is expected
        assert len(result.points) == count


def test_fetch_trend_empty_or_invalid_data_returns_fallback_stable_low():
    """空 DataFrame/缺关键词列/NaN 值导致无有效点时返回 fallback，评估规则降级为 stable + Low。"""
    empty_frame = pd.DataFrame()
    nan_frame = _frame([float("nan"), float("nan")])

    for outcome in (None, empty_frame, nan_frame):
        adapter, state = _adapter([outcome])
        result = adapter.fetch_trend("mouse", Marketplace.US, "12m")

        assert result.available is False
        assert result.source is DataSource.FALLBACK
        assert result.confidence is Confidence.LOW
        assert result.points == ()
        assert result.fetched_at == NOW
        assert result.message
        assert len(state["payloads"]) == 1

        evaluation = evaluate_trend(result.points, available=result.available)
        assert evaluation.direction is TrendDirection.STABLE
        assert evaluation.confidence is Confidence.LOW
        assert evaluation.available is False


@pytest.mark.parametrize("outcome", [None, pd.DataFrame(), _frame([float("nan")])])
def test_fetch_trend_increments_point_date_and_skips_is_partial(outcome):
    """有效数据中 isPartial 列被剔除，不混入趋势点。"""
    adapter, _ = _adapter([outcome])
    result = adapter.fetch_trend("mouse", Marketplace.US, "12m")
    assert result.available is False
    assert all(point.value.is_finite() for point in result.points)


@pytest.mark.parametrize("status", [429, 503])
def test_fetch_trend_blocked_status_is_not_retried(status: int):
    """429 限流与 503/403 拒绝访问不重试、不绕过，直接返回 fallback 空序列。"""
    class _TrendHttpError(Exception):
        status_code = status

    adapter, state = _adapter([_TrendHttpError(f"status {status}")], policy=POLICY)
    result = adapter.fetch_trend("mouse", Marketplace.US, "12m")

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.points == ()
    assert len(state["payloads"]) == 1
    if status == 429:
        assert "429" in result.message or "限流" in result.message
        assert "未重试" in result.message
    else:
        assert "503" in result.message
        assert "未尝试绕过" in result.message


def test_fetch_trend_too_many_requests_by_class_name_is_not_retried():
    """pytrends 的 TooManyRequests 类异常（无 status_code）同样不重试。"""
    class TooManyRequestsError(Exception):
        pass

    adapter, state = _adapter([TooManyRequestsError("rate limited")])
    result = adapter.fetch_trend("mouse", Marketplace.US, "12m")

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert len(state["payloads"]) == 1
    assert "429" in result.message
    assert "未重试" in result.message


def test_fetch_trend_transient_error_retries_and_succeeds():
    """普通网络/响应异常重试（max_retries 次），成功后返回 LIVE 数据。"""
    sleeps: list[float] = []
    adapter, state = _adapter(
        [ConnectionError("network blip"), _frame([10.0, 20.0, 30.0])],
        sleeps=sleeps,
    )

    result = adapter.fetch_trend("mouse", Marketplace.US, "12m")

    assert result.available is True
    assert result.source is DataSource.LIVE
    assert len(result.points) == 3
    assert len(state["payloads"]) == 2
    assert len(sleeps) == 2
    assert all(1.0 <= delay <= 2.0 for delay in sleeps)


def test_fetch_trend_persistent_error_returns_fallback_after_retries():
    """持续异常在重试上限后返回 fallback 空序列，说明中包含已重试次数与异常类型。"""
    sleeps: list[float] = []
    policy = CrawlerPolicy(
        timeout_seconds=5.0,
        max_retries=2,
        min_delay_seconds=0.0,
        max_delay_seconds=0.0,
    )
    adapter, state = _adapter([TimeoutError("read timeout")], policy=policy, sleeps=sleeps)

    result = adapter.fetch_trend("mouse", Marketplace.US, "12m")

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.points == ()
    assert result.fetched_at == NOW
    assert "TimeoutError" in result.message
    assert "重试 2 次" in result.message
    assert len(state["payloads"]) == 3
    assert sleeps == []


def test_fetch_trend_validates_keyword_and_marketplace():
    """空关键词/非法站点抛出 ValueError，不调用 pytrends。"""
    adapter, state = _adapter([_frame([10.0, 20.0])])

    with pytest.raises(ValueError):
        adapter.fetch_trend("   ", Marketplace.US, "12m")
    with pytest.raises(ValueError):
        adapter.fetch_trend("mouse", "XX", "12m")  # type: ignore[arg-type]
    assert state["factory_calls"] == []
