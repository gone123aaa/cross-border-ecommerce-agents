"""1688/Alibaba 公开搜索页供应商适配器（基于合规 HTTP 客户端解析公开页面）。

默认抓取 1688 与 Alibaba 的公开搜索页，遵守 robots.txt 与低频随机延迟，不绕过验证码、
403/429/503；获取失败、页面未解析到供应商或筛选后无匹配时返回空结构
（fallback + Low + 说明）。解析结果按目标价格区间与可接受的起订量上限过滤，
并按价格升序输出；搜索结果为线索，不代表已通过资质或样品审核。

当注入可选页面渲染器（方案 A，配置开关启用时由容器装配）时，1688 搜索页改为
单次无头浏览器渲染后解析，不再发纯 HTTP 请求；Alibaba 仍走原纯 HTTP 路径。
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode, urljoin, urlsplit

from bs4 import BeautifulSoup

from contexts.product_research.domain.models import (
    DEFAULT_SUPPLIER_COUNT,
    Confidence,
    DataSource,
    SupplierItem,
    SupplierPlatform,
    SupplierSearchResult,
)
from contexts.product_research.domain.rules import (
    SUPPLIER_LEAD_NOTE,
    normalize_supplier_platform,
    select_suppliers,
)
from contexts.product_research.infrastructure.compliance_http import (
    ComplianceHttpClient,
    CrawlerError,
)
from contexts.product_research.infrastructure.supplier_renderer import (
    SupplierPageRenderer,
    SupplierRenderError,
)

# 价格、数字与起订量提取正则
_PRICE_PATTERN = re.compile(r"\d[\d,]*(?:\.\d+)?")
_NUMBER_PATTERN = re.compile(r"\d+(?:\.\d+)?")
_MOQ_PATTERNS = (
    re.compile(
        r"(?:最小起订量|起订量|起批量|MOQ|Minimum\s+order|Min\.?\s*order|Min\.?\s*quantity)"
        r"\D{0,12}(\d[\d,]*)",
        re.IGNORECASE,
    ),
    # 1688 新版渲染卡片常见表达：「2件起批」「100个起订」「≥50件起批」
    re.compile(
        r"(\d[\d,]*)\s*(?:件|个|台|套|只|盒|箱|包|条|张|对|双|袋|瓶|罐|支|片)"
        r"\s*起(?:批|订|售|发)",
        re.IGNORECASE,
    ),
    # 「起批 20 件」「起订：100」
    re.compile(r"(?:起批|起订|起售)\s*[:：]?\s*(\d[\d,]*)", re.IGNORECASE),
)
# 1688 推广跳转链接域名（无详情链接时仅作最后兜底，优先用卡片 ID 构造详情链接）
_AD_LINK_HOST_SUFFIXES = ("dj.1688.com",)

# 平台对应的页面配置
@dataclass(frozen=True)
class _PlatformConfig:
    """单个供应商平台的搜索页地址、参数与解析配置。"""

    search_url: str
    query_key: str
    source_name: str
    currency: str
    card_selectors: tuple[str, ...]
    query_encoding: str = "utf-8"
    # 配置了等待选择器的平台在注入渲染器时走无头浏览器渲染（当前仅 1688）
    render_wait_selector: str | None = None


_PLATFORM_CONFIGS: dict[SupplierPlatform, _PlatformConfig] = {
    SupplierPlatform.ALIBABA_1688: _PlatformConfig(
        search_url="https://s.1688.com/selloffer/offer_search.htm",
        query_key="keywords",
        source_name="1688 供应商搜索页（1688.com）",
        currency="CNY",
        card_selectors=(
            ".sm-offer-item",
            ".offer-list-row-offer",
            "[data-offer-id]",
            '[data-offer-grid-cell="true"]',
        ),
        query_encoding="gbk",
        render_wait_selector='[data-offer-grid-cell="true"]',
    ),
    SupplierPlatform.ALIBABA: _PlatformConfig(
        search_url="https://www.alibaba.com/trade/search",
        query_key="SearchText",
        source_name="Alibaba 供应商搜索页（alibaba.com）",
        currency="USD",
        card_selectors=(
            ".fy23-search-card",
            ".organic-list-offer",
            ".search-card",
            "[data-offer-id]",
        ),
    ),
}

_TITLE_SELECTORS = (
    '[class*="titleText"]',
    ".offer-title-row .title-text",
    ".offer-title",
    "h2",
)
_PRICE_SELECTORS = (
    ".price",
    ".offer-price",
    ".sm-offer-priceNum",
    ".search-card-e-price-main",
    "[class*='price']",
)
_MOQ_SELECTORS = (
    ".moq",
    ".sm-offer-minOrder",
    ".minimum-order",
    ".search-card-e-minimum-order",
    "[class*='moq']",
    "[class*='minimum-order']",
    "[class*='min-order']",
)
_RATING_SELECTORS = (
    ".shop-rating",
    ".rating",
    ".search-card-e-supplier-rating",
    "[class*='rating']",
)
_REVENUE_SELECTORS = (
    ".revenue",
    ".shop-revenue",
    ".search-card-e-revenue",
    "[class*='revenue']",
)
_CONTACT_SELECTORS = (
    ".contact",
    ".shop-contact",
    ".search-card-e-contact",
    "[class*='contact']",
)
# 登录/风控跳转页标识（1688 等站点在未登录或触发风控时返回 HTTP 200 的轻量脚本页）
_LOGIN_WALL_MARKERS = (
    "login.1688.com",
    "login.alibaba.com",
    "passport.alibaba.com",
    "_____tmd_____",
)
_LOGIN_ACTION_PATTERN = re.compile(r'"action"\s*:\s*"login"', re.IGNORECASE)
# 1688 新版前端渲染壳页标识（页面无商品卡片，需浏览器渲染/登录会话）
_SPA_SHELL_MARKERS = ("1688-search/offer_search", "__ICE_ASSETS_MANIFEST__")


def _is_login_wall(html: str) -> bool:
    """判断页面是否为登录/风控跳转页（非真实搜索列表页）。"""
    lowered = (html or "").lower()
    if any(marker in lowered for marker in _LOGIN_WALL_MARKERS):
        return True
    return bool(_LOGIN_ACTION_PATTERN.search(html or ""))


def _is_spa_shell(html: str) -> bool:
    """判断页面是否为 1688 新版前端渲染壳页（无商品数据）。"""
    return any(marker in (html or "") for marker in _SPA_SHELL_MARKERS)


def _utc_now() -> datetime:
    """返回当前 UTC 时间（带时区）。"""
    return datetime.now(UTC)


def _clean_text(raw: str | None) -> str:
    """合并空白并去除首尾空白。"""
    return " ".join((raw or "").split())


def _clean_product_name(product_name: str) -> str:
    """校验并归一化产品名称；非法值抛 ValueError。"""
    if not isinstance(product_name, str):
        raise ValueError("产品名称必须是字符串")
    cleaned = _clean_text(product_name)
    if not cleaned:
        raise ValueError("产品名称不能为空")
    return cleaned


def _validate_price_bound(key: str, value: Decimal | None) -> Decimal | None:
    """校验可选价格边界：None 或非负有限 Decimal；非法抛 ValueError。"""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, Decimal):
        raise ValueError(f"参数 {key} 必须是数值")
    if not value.is_finite():
        raise ValueError(f"参数 {key} 必须是有限数值")
    if value < 0:
        raise ValueError(f"参数 {key} 不能为负数")
    return value


def _validate_positive_int(key: str, value: int) -> int:
    """校验正整数参数；非法抛 ValueError。"""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"参数 {key} 必须是正整数")
    return value


def _select_cards(soup: BeautifulSoup, selectors: tuple[str, ...]) -> list:
    """按选择器收集供应商卡片并去重，过滤嵌套在另一匹配卡片内的元素。"""
    candidates = []
    for selector in selectors:
        candidates.extend(soup.select(selector))
    candidate_ids = {id(node) for node in candidates}
    cards = []
    seen: set[int] = set()
    for node in candidates:
        if id(node) in seen:
            continue
        seen.add(id(node))
        if any(id(parent) in candidate_ids for parent in node.parents):
            continue
        cards.append(node)
    return cards


def _safe_url(base_url: str, href: str) -> str:
    """将卡片链接解析为绝对 http(s) 地址；非法协议或空链接返回空串。"""
    raw = (href or "").strip()
    if not raw:
        return ""
    resolved = urljoin(base_url, raw)
    parts = urlsplit(resolved)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    return resolved


def _is_ad_link(url: str) -> bool:
    """判断链接是否为 1688 推广跳转链接（dj.1688.com）。"""
    host = urlsplit(url or "").netloc.lower()
    return any(
        host == suffix or host.endswith(f".{suffix}")
        for suffix in _AD_LINK_HOST_SUFFIXES
    )


def _offer_url_from_card_attrs(card, base_url: str) -> str:
    """1688 卡片无详情链接时，用 data-*-offer-id 构造 detail.1688.com 商品链接。"""
    host = urlsplit(base_url).netloc.lower()
    if not (host == "1688.com" or host.endswith(".1688.com")):
        return ""
    for attr in ("data-complete-offer-id", "data-offer-expose-id", "data-offer-id"):
        value = _clean_text(card.get(attr))
        if value.isdigit():
            return f"https://detail.1688.com/offer/{value}.html"
    return ""


def _extract_name_and_url(card, base_url: str) -> tuple[str, str]:
    """提取商品/供应商名称与合法链接。

    链接优先级：非推广的 /offer/ 或 detail 链接 > 由卡片 offer ID 构造的 1688 详情链接
    > 其他非推广链接 > 推广跳转链接；名称优先结构化标题节点，缺失时回退锚点文本。
    """
    name = _select_text(card, _TITLE_SELECTORS)
    anchors = card.select("a[href]")
    resolved_urls = [
        resolved
        for anchor in anchors
        if (resolved := _safe_url(base_url, anchor.get("href") or ""))
    ]
    url = ""
    for candidate in resolved_urls:
        if _is_ad_link(candidate):
            continue
        if "/offer/" in candidate or "detail." in candidate or "offer_id" in candidate:
            url = candidate
            break
    if not url:
        url = _offer_url_from_card_attrs(card, base_url)
    if not url:
        url = next(
            (candidate for candidate in resolved_urls if not _is_ad_link(candidate)),
            "",
        )
    if not url and resolved_urls:
        url = resolved_urls[0]
    if not name:
        for anchor in anchors:
            candidate_name = _clean_text(anchor.get("title")) or _clean_text(
                anchor.get_text(" ")
            )
            if candidate_name:
                name = candidate_name
                break
    return name, url


def _select_text(card, selectors: tuple[str, ...]) -> str:
    """按选择器顺序取卡片内首个匹配元素的归一化文本；未匹配返回空串。"""
    for selector in selectors:
        node = card.select_one(selector)
        if node is not None:
            text = _clean_text(node.get_text(" "))
            if text:
                return text
    return ""


def _parse_price(text: str) -> Decimal | None:
    """从价格文本提取首个数值（区间取低价，含千分位）；无法解析返回 None。"""
    match = _PRICE_PATTERN.search(text or "")
    if match is None:
        return None
    try:
        value = Decimal(match.group(0).replace(",", ""))
    except InvalidOperation:
        return None
    if not value.is_finite() or value < 0:
        return None
    return value


def _extract_moq_digits(text: str) -> str | None:
    """按显式起订量模式匹配文本中的数量数字串；未匹配返回 None。"""
    for pattern in _MOQ_PATTERNS:
        match = pattern.search(text or "")
        if match is None:
            continue
        digits = match.group(1).split(".")[0].replace(",", "")
        if digits.isdigit():
            return digits
    return None


def _parse_moq(text: str) -> int | None:
    """从起订量文本提取正整数；优先匹配关键词后的数字，否则取首个数字。"""
    if not text:
        return None
    raw = _extract_moq_digits(text)
    if raw is None:
        fallback = _NUMBER_PATTERN.search(text)
        raw = fallback.group(0) if fallback is not None else None
    if raw is None:
        return None
    digits = raw.split(".")[0].replace(",", "")
    if not digits.isdigit():
        return None
    value = int(digits)
    return value if value >= 1 else None


def _parse_moq_from_card_text(text: str) -> int | None:
    """从卡片整段文本仅按显式起订量表达识别 MOQ（不取任意首个数字，避免误用价格）。"""
    raw = _extract_moq_digits(text)
    if raw is None:
        return None
    value = int(raw)
    return value if value >= 1 else None


def _parse_rating(text: str) -> float | None:
    """从店铺评分文本提取 0 到 5 之间的评分；无法解析或越界返回 None。"""
    match = _NUMBER_PATTERN.search(text or "")
    if match is None:
        return None
    try:
        value = float(match.group(0))
    except ValueError:
        return None
    if value < 0 or value > 5:
        return None
    return value


def _select_price_text(card) -> str:
    """读取价格文本：兼容新版 priceMain/priceSub 拆分节点与旧版价格节点。"""
    main_node = card.select_one('[class*="priceMain"]')
    if main_node is not None:
        sign_node = card.select_one('[class*="priceSign"]')
        sub_node = card.select_one('[class*="priceSub"]')
        sign = _clean_text(sign_node.get_text(" ")) if sign_node is not None else ""
        sub = _clean_text(sub_node.get_text(" ")) if sub_node is not None else ""
        return f"{sign}{_clean_text(main_node.get_text(' '))}{sub}"
    return _select_text(card, _PRICE_SELECTORS)


def _parse_card(
    card,
    *,
    platform: SupplierPlatform,
    config: _PlatformConfig,
) -> SupplierItem | None:
    """解析单张供应商卡片；无名称时返回 None。"""
    name, url = _extract_name_and_url(card, config.search_url)
    if not name:
        return None
    min_order_quantity = _parse_moq(_select_text(card, _MOQ_SELECTORS))
    if min_order_quantity is None:
        # 新版渲染卡片可能不提供 MOQ 专用节点，回退到整卡文本的显式起订量表达
        min_order_quantity = _parse_moq_from_card_text(
            _clean_text(card.get_text(" "))
        )
    return SupplierItem(
        name=name,
        platform=platform,
        price=_parse_price(_select_price_text(card)),
        min_order_quantity=min_order_quantity,
        shop_rating=_parse_rating(_select_text(card, _RATING_SELECTORS)),
        revenue=_select_text(card, _REVENUE_SELECTORS),
        contact=_select_text(card, _CONTACT_SELECTORS),
        url=url,
        currency=config.currency,
    )


class SupplierSearchAdapter:
    """供应商公开搜索页适配器：实现 SupplierPort。"""

    def __init__(
        self,
        http: ComplianceHttpClient,
        *,
        now: Callable[[], datetime] | None = None,
        renderer: SupplierPageRenderer | None = None,
    ) -> None:
        """初始化适配器。

        Args:
            http: 合规 HTTP 客户端（含限速、robots 与重试策略）。
            now: 获取时间的时钟函数，默认 UTC 当前时间（测试可注入）。
            renderer: 可选的页面渲染器；提供时 1688 搜索页改走单次浏览器渲染，
                未提供或平台为 Alibaba 时保持纯 HTTP 抓取。
        """
        self._http = http
        self._now = now or _utc_now
        self._renderer = renderer

    def search_suppliers(
        self,
        product_name: str,
        platform: SupplierPlatform = SupplierPlatform.ALIBABA_1688,
        min_price: Decimal | None = None,
        max_price: Decimal | None = None,
        min_order_quantity: int | None = None,
        limit: int = DEFAULT_SUPPLIER_COUNT,
    ) -> SupplierSearchResult:
        """按产品名称在 1688 或 Alibaba 公开搜索页检索供应商。

        Args:
            product_name: 产品/商品名称，不能为空。
            platform: 供应商平台，默认 1688。
            min_price: 目标价格下限（闭区间，可空）。
            max_price: 目标价格上限（闭区间，可空）。
            min_order_quantity: 可接受的最小起订量上限（可空）。
            limit: 返回供应商数量上限，正整数。

        Returns:
            供应商搜索结果；获取失败、未解析到卡片或筛选后为空时返回
            fallback 空结构（Low + 说明）。

        Raises:
            ValueError: 产品名称为空、平台不支持或价格/数量参数非法。
        """
        cleaned_name = _clean_product_name(product_name)
        resolved_platform = normalize_supplier_platform(platform)
        valid_min = _validate_price_bound("min_price", min_price)
        valid_max = _validate_price_bound("max_price", max_price)
        if valid_min is not None and valid_max is not None and valid_min > valid_max:
            raise ValueError("参数 min_price 不能高于 max_price")
        if min_order_quantity is not None:
            _validate_positive_int("min_order_quantity", min_order_quantity)
        valid_limit = _validate_positive_int("limit", limit)

        config = _PLATFORM_CONFIGS[resolved_platform]
        try:
            query_string = urlencode(
                {config.query_key: cleaned_name}, encoding=config.query_encoding
            )
        except UnicodeEncodeError as exc:
            raise ValueError(
                f"产品名称无法按 {config.query_encoding.upper()} 编码"
            ) from exc
        url = f"{config.search_url}?{query_string}"
        if self._renderer is not None and config.render_wait_selector is not None:
            # 1688 启用无头浏览器渲染：单次导航、不重试、失败不回退到 HTTP
            try:
                html = self._renderer.render(
                    url, wait_selector=config.render_wait_selector
                )
            except SupplierRenderError as exc:
                return self._fallback(
                    cleaned_name,
                    resolved_platform,
                    config,
                    f"{config.source_name} 获取失败（浏览器渲染）：{exc}",
                )
        else:
            try:
                html = self._http.fetch_text(url)
            except CrawlerError as exc:
                return self._fallback(
                    cleaned_name,
                    resolved_platform,
                    config,
                    f"{config.source_name} 获取失败：{exc}",
                )

        soup = BeautifulSoup(html, "html.parser")
        cards = _select_cards(soup, config.card_selectors)
        parsed = [
            item
            for card in cards
            if (
                item := _parse_card(
                    card, platform=resolved_platform, config=config
                )
            )
            is not None
        ]
        if not parsed:
            if _is_login_wall(html):
                return self._fallback(
                    cleaned_name,
                    resolved_platform,
                    config,
                    f"{config.source_name} 要求登录或风控验证，无法获取供应商列表",
                )
            if _is_spa_shell(html):
                return self._fallback(
                    cleaned_name,
                    resolved_platform,
                    config,
                    f"{config.source_name} 返回前端渲染页面，未解析到供应商"
                    "（需浏览器渲染或登录会话）",
                )
            return self._fallback(
                cleaned_name,
                resolved_platform,
                config,
                f"{config.source_name} 未解析到供应商（页面结构可能变化或暂无结果）",
            )

        selected = select_suppliers(
            parsed,
            min_price=valid_min,
            max_price=valid_max,
            min_order_quantity=min_order_quantity,
            limit=valid_limit,
        )
        if not selected:
            return self._fallback(
                cleaned_name,
                resolved_platform,
                config,
                f"{config.source_name} 筛选后无匹配供应商",
            )

        confidence = Confidence.HIGH if len(selected) >= 5 else Confidence.MEDIUM
        message = (
            f"仅基于 {config.source_name} 解析到 {len(selected)} 家供应商（按价格升序）；"
            f"{SUPPLIER_LEAD_NOTE}"
        )
        return SupplierSearchResult(
            product_name=cleaned_name,
            platform=resolved_platform,
            suppliers=selected,
            source=DataSource.LIVE,
            source_name=config.source_name,
            fetched_at=self._now(),
            confidence=confidence,
            available=True,
            message=message,
        )

    def _fallback(
        self,
        product_name: str,
        platform: SupplierPlatform,
        config: _PlatformConfig,
        message: str,
    ) -> SupplierSearchResult:
        """构造供应商寻源的空结构降级结果（fallback + Low）。"""
        return SupplierSearchResult(
            product_name=product_name,
            platform=platform,
            suppliers=(),
            source=DataSource.FALLBACK,
            source_name=config.source_name,
            fetched_at=self._now(),
            confidence=Confidence.LOW,
            available=False,
            message=message,
        )
