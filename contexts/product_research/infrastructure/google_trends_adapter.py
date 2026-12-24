"""Google Trends 趋势数据适配器（基于 pytrends，遵守低频与不绕过策略）。

- 使用 pytrends 的 TrendReq 拉取 interest_over_time；
- 请求前随机延迟；普通异常有限重试；429 限流与 403/503 拒绝访问不重试、不绕过；
- 空数据、解析无有效点或请求失败返回空序列（source=fallback、confidence=Low），
  上层评估规则据此输出 stable + Low。
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from contexts.product_research.domain.models import (
    DEFAULT_MARKETPLACE,
    Confidence,
    DataSource,
    Marketplace,
    TrendPoint,
    TrendSeries,
)
from contexts.product_research.infrastructure.compliance_http import CrawlerPolicy

# 站点 -> (pytrends hl, geo)
MARKETPLACE_PYTRENDS: dict[Marketplace, tuple[str, str]] = {
    Marketplace.US: ("en-US", ""),
    Marketplace.UK: ("uk-UK", "GB"),
    Marketplace.DE: ("de-DE", "DE"),
    Marketplace.JP: ("jp-JP", "JP"),
    Marketplace.CA: ("ca-CA", "CA"),
}

MARKETPLACE_LABELS: dict[Marketplace, str] = {
    Marketplace.US: "美国",
    Marketplace.UK: "英国",
    Marketplace.DE: "德国",
    Marketplace.JP: "日本",
    Marketplace.CA: "加拿大",
}

TIMEFRAME_ALIASES: dict[str, str] = {
    "12m": "today 12-m",
    "6m": "today 6-m",
    "3m": "today 3-m",
    "30d": "now 30-d",
    "5y": "today 5-y",
}

_BLOCKED_STATUS_CODES = frozenset({403, 429, 503})


def _utc_now() -> datetime:
    """返回当前 UTC 时间（带时区）。"""
    return datetime.now(UTC)


def _default_client_factory(hl: str, timeout: float) -> Any:
    """延迟导入并构造 pytrends TrendReq；关闭其内部重试由适配器统一控制。"""
    from pytrends.request import TrendReq

    return TrendReq(hl=hl, timeout=timeout, retries=0, backoff_factor=0)


def _resolve_marketplace(marketplace: Marketplace | str) -> Marketplace:
    """将站点枚举或字符串规范化为 Marketplace；非法值抛 ValueError。"""
    if isinstance(marketplace, Marketplace):
        return marketplace
    try:
        return Marketplace(str(marketplace).strip().upper())
    except ValueError as exc:
        raise ValueError(f"不支持的站点: {marketplace}") from exc


def _exception_status(exc: BaseException) -> int | None:
    """从异常对象及其 response 中提取 HTTP 状态码（若存在）。"""
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        return status
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    if isinstance(status, int):
        return status
    return None


def _is_blocked_error(exc: BaseException) -> bool:
    """判断异常是否属于限流/拒绝访问（429/403/503 或 TooManyRequests）。"""
    status = _exception_status(exc)
    if status in _BLOCKED_STATUS_CODES:
        return True
    name = type(exc).__name__.lower()
    return "toomanyrequests" in name


def _blocked_message(exc: BaseException) -> str:
    """生成限流/拒绝访问的降级说明。"""
    status = _exception_status(exc)
    if status == 429 or (status is None and "toomanyrequests" in type(exc).__name__.lower()):
        return "Google Trends 限流（HTTP 429），未重试"
    return f"Google Trends 拒绝访问（HTTP {status}），未尝试绕过"


def _to_decimal(value: Any) -> Decimal | None:
    """将趋势数值转为有限 Decimal；空值/NaN/非法值返回 None。"""
    if value is None:
        return None
    try:
        decimal_value = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not decimal_value.is_finite():
        return None
    return decimal_value


def _format_point_date(index: Any) -> str:
    """将 DataFrame 索引格式化为 YYYY-MM-DD 字符串。"""
    if hasattr(index, "strftime"):
        return index.strftime("%Y-%m-%d")
    return str(index)


def _extract_points(frame: Any, keyword: str) -> list[TrendPoint]:
    """从 pytrends 返回的 DataFrame 中提取有效趋势点（剔除 isPartial 与无效值）。"""
    if frame is None:
        return []
    if getattr(frame, "empty", True):
        return []
    columns = list(getattr(frame, "columns", []))
    if "isPartial" in columns:
        frame = frame.drop(columns=["isPartial"])
    if keyword not in frame.columns:
        return []
    points: list[TrendPoint] = []
    for index, value in frame[keyword].items():
        decimal_value = _to_decimal(value)
        if decimal_value is None:
            continue
        points.append(TrendPoint(date=_format_point_date(index), value=decimal_value))
    return points


def _normalize_timeframe(timeframe: str) -> str:
    """将别名映射为 pytrends timeframe 字符串。

    支持 12m/6m/3m/30d/5y；其余原生 pytrends 格式（如 "today 12-m"、
    "2026-01-01 2026-06-01"）去除首尾空白后原样透传。
    """
    cleaned = timeframe.strip()
    return TIMEFRAME_ALIASES.get(cleaned, cleaned)


class GoogleTrendsAdapter:
    """Google Trends 趋势适配器：实现 TrendPort。"""

    def __init__(
        self,
        policy: CrawlerPolicy | None = None,
        *,
        client_factory: Callable[[str, float], Any] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """初始化趋势适配器。

        Args:
            policy: 爬虫策略（超时/重试/随机延迟），默认 CrawlerPolicy()。
            client_factory: 构造 pytrends 风格客户端的工厂 (hl, timeout) -> client；
                默认延迟导入 pytrends.request.TrendReq（测试可注入伪工厂）。
            sleep: 延迟函数（测试可注入假睡眠）。
            rng: 随机数源（测试可注入固定种子）。
            now: 获取时间的时钟函数，默认 UTC 当前时间。
        """
        self._policy = policy or CrawlerPolicy()
        self._client_factory = client_factory or _default_client_factory
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._now = now or _utc_now

    def fetch_trend(
        self,
        keyword: str,
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        timeframe: str = "12m",
    ) -> TrendSeries:
        """获取关键词在指定站点与时间范围的趋势序列。

        Args:
            keyword: 搜索关键词（不能为空）。
            marketplace: 目标站点，默认 US。
            timeframe: 时间范围（12m/6m/3m/30d/5y 或 pytrends 原生格式）。

        Returns:
            趋势序列；不可获取/无有效数据时返回 fallback 空序列（Low）。

        Raises:
            ValueError: 关键词/时间范围为空或站点不支持。
        """
        keyword_clean = keyword.strip()
        if not keyword_clean:
            raise ValueError("搜索关键词不能为空")
        timeframe_clean = timeframe.strip()
        if not timeframe_clean:
            raise ValueError("时间范围不能为空")
        mp = _resolve_marketplace(marketplace)
        hl, geo = MARKETPLACE_PYTRENDS[mp]
        label = MARKETPLACE_LABELS[mp]
        source_name = f"Google Trends（{label}）"
        pytrends_timeframe = _normalize_timeframe(timeframe_clean)

        total_attempts = 1 + self._policy.max_retries
        for attempt in range(total_attempts):
            self._delay()
            try:
                client = self._client_factory(hl, self._policy.timeout_seconds)
                client.build_payload(
                    [keyword_clean],
                    cat=0,
                    timeframe=pytrends_timeframe,
                    geo=geo,
                    gprop="",
                )
                frame = client.interest_over_time()
            except Exception as exc:  # noqa: BLE001 - 第三方库异常类型不可控，统一降级
                if _is_blocked_error(exc):
                    return self._fallback(
                        keyword_clean,
                        mp,
                        timeframe_clean,
                        source_name,
                        source_name + " " + _blocked_message(exc),
                    )
                error_name = type(exc).__name__
                if attempt + 1 >= total_attempts:
                    return self._fallback(
                        keyword_clean,
                        mp,
                        timeframe_clean,
                        source_name,
                        f"{source_name} 获取失败（{error_name}），"
                        f"已重试 {self._policy.max_retries} 次",
                    )
                continue

            points = _extract_points(frame, keyword_clean)
            if not points:
                return self._fallback(
                    keyword_clean,
                    mp,
                    timeframe_clean,
                    source_name,
                    f"{source_name} 未返回有效趋势数据",
                )
            if len(points) >= 8:
                confidence = Confidence.HIGH
            elif len(points) >= 4:
                confidence = Confidence.MEDIUM
            else:
                confidence = Confidence.LOW
            return TrendSeries(
                keyword=keyword_clean,
                marketplace=mp,
                timeframe=timeframe_clean,
                points=tuple(points),
                source=DataSource.LIVE,
                source_name=source_name,
                fetched_at=self._now(),
                confidence=confidence,
                available=True,
                message="",
            )

        return self._fallback(  # pragma: no cover - 循环内已返回或抛出
            keyword_clean,
            mp,
            timeframe_clean,
            source_name,
            f"{source_name} 获取失败，已重试 {self._policy.max_retries} 次",
        )

    def _delay(self) -> None:
        """请求前随机延迟，降低抓取频率。"""
        min_delay = self._policy.min_delay_seconds
        max_delay = self._policy.max_delay_seconds
        if max_delay <= 0 and min_delay <= 0:
            return
        self._sleep(self._rng.uniform(min_delay, max_delay))

    def _fallback(
        self,
        keyword: str,
        marketplace: Marketplace,
        timeframe: str,
        source_name: str,
        message: str,
    ) -> TrendSeries:
        """构造趋势兜底空序列（fallback + Low + 说明）。"""
        return TrendSeries(
            keyword=keyword,
            marketplace=marketplace,
            timeframe=timeframe,
            points=(),
            source=DataSource.FALLBACK,
            source_name=source_name,
            fetched_at=self._now(),
            confidence=Confidence.LOW,
            available=False,
            message=message,
        )
