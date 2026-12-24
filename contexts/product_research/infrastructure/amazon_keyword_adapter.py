"""Amazon 搜索建议适配器（基于合规 HTTP 客户端解析 Autocomplete JSON）。

仅调用公开搜索建议接口，遵守 robots.txt 与低频随机延迟；抓取失败、被阻断或响应
无法解析时返回空建议结构：source=fallback、confidence=Low、available=False，并带
用户可读说明。搜索量与建议 CPC 由应用层依据词数启发式估算，并非平台真实数据。
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from urllib.parse import urlencode

from contexts.product_research.domain.models import (
    DEFAULT_KEYWORD_COUNT,
    DEFAULT_MARKETPLACE,
    Confidence,
    DataSource,
    KeywordSuggestionResult,
    Marketplace,
)
from contexts.product_research.infrastructure.amazon_adapter import MARKETPLACE_DOMAINS
from contexts.product_research.infrastructure.compliance_http import (
    ComplianceHttpClient,
    CrawlerError,
)

SUGGESTIONS_ENDPOINT = "https://completion.amazon.com/api/2017/suggestions"
_MAX_SUGGESTIONS_PER_REQUEST = 11

# 站点 -> (市场 ID mid, 语言 lop)
_MARKETPLACE_COMPLETION: dict[Marketplace, tuple[str, str]] = {
    Marketplace.US: ("ATVPDKIKX0DER", "en_US"),
    Marketplace.UK: ("A1F83G8C2ARO7P", "en_GB"),
    Marketplace.DE: ("A1PA6795UKMFR9", "de_DE"),
    Marketplace.JP: ("A1VC38T7YXB528", "ja_JP"),
    Marketplace.CA: ("A2EUQ1WTGCTBG2", "en_CA"),
}


def _utc_now() -> datetime:
    """返回当前 UTC 时间（带时区）。"""
    return datetime.now(UTC)


def _resolve_marketplace(marketplace: Marketplace | str) -> Marketplace:
    """将站点枚举或字符串规范化为 Marketplace；非法值抛 ValueError。"""
    if isinstance(marketplace, Marketplace):
        return marketplace
    try:
        return Marketplace(str(marketplace).strip().upper())
    except ValueError as exc:
        raise ValueError(f"不支持的站点: {marketplace}") from exc


def _build_url(seed_keyword: str, marketplace: Marketplace, limit: int) -> str:
    """构造 Amazon 搜索建议接口 URL（带站点市场 ID 与语言参数）。"""
    mid, lop = _MARKETPLACE_COMPLETION[marketplace]
    params = {
        "limit": str(min(limit, _MAX_SUGGESTIONS_PER_REQUEST)),
        "prefix": seed_keyword,
        "suggestion-type": "KEYWORD",
        "page-type": "Gateway",
        "alias": "aps",
        "site-variant": "desktop",
        "version": "3",
        "event": "onKeyPress",
        "wc": "",
        "lop": lop,
        "last-prefix": "",
        "avg-ks-time": "0",
        "fb": "1",
        "plain-mid": "1",
        "client-info": "amazon-search-ui",
        "mid": mid,
    }
    return f"{SUGGESTIONS_ENDPOINT}?{urlencode(params)}"


def _parse_suggestions(payload: str, limit: int) -> tuple[str, ...]:
    """解析搜索建议 JSON，合并空白、去重并截断到 limit；结构非法返回空元组。"""
    try:
        data = json.loads(payload)
    except (json.JSONDecodeError, TypeError):
        return ()
    if not isinstance(data, dict):
        return ()
    raw_items = data.get("suggestions")
    if not isinstance(raw_items, list):
        return ()

    suggestions: list[str] = []
    seen: set[str] = set()
    for entry in raw_items:
        if not isinstance(entry, dict):
            continue
        value = entry.get("value")
        if not isinstance(value, str):
            continue
        cleaned = " ".join(value.split())
        if not cleaned:
            continue
        key = cleaned.casefold()
        if key in seen:
            continue
        seen.add(key)
        suggestions.append(cleaned)
        if len(suggestions) >= limit:
            break
    return tuple(suggestions)


class AmazonKeywordAdapter:
    """Amazon 搜索建议适配器：实现 KeywordPort。"""

    def __init__(
        self,
        http: ComplianceHttpClient,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """初始化适配器。

        Args:
            http: 合规 HTTP 客户端（含限速、robots 与重试策略）。
            now: 获取时间的时钟函数，默认 UTC 当前时间（测试可注入）。
        """
        self._http = http
        self._now = now or _utc_now

    def fetch_keyword_suggestions(
        self,
        seed_keyword: str,
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        limit: int = DEFAULT_KEYWORD_COUNT,
    ) -> KeywordSuggestionResult:
        """获取 Amazon 搜索建议作为关键词扩展来源。

        Args:
            seed_keyword: 种子关键词（不能为空）。
            marketplace: 目标站点，默认 US。
            limit: 最多返回建议数，默认 20。

        Returns:
            搜索建议结果；抓取失败/被阻断/无有效建议时返回 fallback 空结构（Low）。

        Raises:
            ValueError: 种子关键词为空、limit 小于 1 或站点不支持。
        """
        seed = " ".join((seed_keyword or "").split())
        if not seed:
            raise ValueError("种子关键词不能为空")
        if limit < 1:
            raise ValueError("limit 必须大于 0")
        mp = _resolve_marketplace(marketplace)
        domain = MARKETPLACE_DOMAINS[mp]
        source_name = f"Amazon 搜索建议（{domain}）"
        url = _build_url(seed, mp, limit)

        try:
            payload = self._http.fetch_text(url)
        except CrawlerError as exc:
            return self._fallback(
                seed,
                mp,
                limit,
                source_name,
                f"{source_name} 获取失败：{exc}",
            )

        fetched_at = self._now()
        suggestions = _parse_suggestions(payload, limit)
        if not suggestions:
            return self._fallback(
                seed,
                mp,
                limit,
                source_name,
                f"{source_name} 未解析到搜索建议（响应结构可能变化或暂无建议）",
            )

        confidence = Confidence.HIGH if len(suggestions) >= 5 else Confidence.MEDIUM
        return KeywordSuggestionResult(
            seed_keyword=seed,
            marketplace=mp,
            limit=limit,
            suggestions=suggestions,
            source=DataSource.LIVE,
            source_name=source_name,
            fetched_at=fetched_at,
            confidence=confidence,
            available=True,
            message=(
                f"仅基于 {source_name} 搜索建议 {len(suggestions)} 条；"
                "搜索量/建议 CPC 为启发式估算，竞争度按词长划分"
            ),
        )

    def _fallback(
        self,
        seed_keyword: str,
        marketplace: Marketplace,
        limit: int,
        source_name: str,
        message: str,
    ) -> KeywordSuggestionResult:
        """构造搜索建议兜底空结构（fallback + Low + 说明）。"""
        return KeywordSuggestionResult(
            seed_keyword=seed_keyword,
            marketplace=marketplace,
            limit=limit,
            suggestions=(),
            source=DataSource.FALLBACK,
            source_name=source_name,
            fetched_at=self._now(),
            confidence=Confidence.LOW,
            available=False,
            message=message,
        )
