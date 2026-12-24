"""Amazon Best Sellers 类目页适配器（基于合规 HTTP 客户端解析公开类目页）。

仅抓取 Amazon Best Sellers 公开类目页，遵守 robots.txt 与低频随机延迟，不绕过验证码、
403/429/503；根类目页获取失败或无可用类目链接时返回空树（fallback + Low + 说明），
指定类目名称未匹配时同样返回空树；子类目页获取失败时保留已匹配节点并降级为 Low。
BSR 基准线与类目规模由领域规则按层级估计，并非平台真实数据。
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from contexts.product_research.domain.models import (
    DEFAULT_CATEGORY_DEPTH,
    DEFAULT_MARKETPLACE,
    CategoryNode,
    CategoryTreeResult,
    Confidence,
    DataSource,
    Marketplace,
)
from contexts.product_research.domain.rules import (
    MAX_CATEGORY_DEPTH,
    MAX_CATEGORY_NODES,
    estimate_category_bsr_benchmark,
    estimate_category_market_size,
    limit_category_tree,
    match_category_name,
)
from contexts.product_research.infrastructure.amazon_adapter import MARKETPLACE_DOMAINS
from contexts.product_research.infrastructure.compliance_http import (
    ComplianceHttpClient,
    CrawlerError,
)

# 单次下钻每个父节点最多保留的子节点数，避免树过宽导致请求失控
_MAX_CHILDREN_PER_NODE = 8
# 整次抓取除根类目页外允许请求的最多次数（含子类目页）
_MAX_FETCHES = 12
# 类目链接优先解析的 DOM 容器，按顺序尝试
_CONTAINER_SELECTORS = ("#zg_browseRoot", "#zg-left-col")
# 类目路径片段允许字符
_NODE_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]+")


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


def _validate_depth(depth: int) -> int:
    """校验下钻深度必须是 1 到 MAX_CATEGORY_DEPTH 的整数；非法抛 ValueError。"""
    if isinstance(depth, bool) or not isinstance(depth, int):
        raise ValueError(f"depth 必须是 1 到 {MAX_CATEGORY_DEPTH} 之间的整数")
    if depth < 1 or depth > MAX_CATEGORY_DEPTH:
        raise ValueError(f"depth 必须是 1 到 {MAX_CATEGORY_DEPTH} 之间的整数")
    return depth


@dataclass(frozen=True)
class _CategoryEntry:
    """解析得到的单个类目链接条目。"""

    name: str
    node_id: str
    url: str


@dataclass
class _BuildState:
    """递归构建类目树过程中的抓取预算与异常记录。"""

    fetches_left: int
    failures: list[str] = field(default_factory=list)
    capped: bool = False


def _extract_node_id(url: str) -> str | None:
    """从类目链接路径中提取节点 ID（末段数字或 slug）；无效链接返回 None。"""
    path = urlsplit(url).path
    for marker in ("/gp/bestsellers/", "/zgbs/"):
        index = path.find(marker)
        if index == -1:
            continue
        tail = path[index + len(marker) :]
        # 过滤空段与跳转参数段（如 ref=zg_bs_nav）
        segments = [seg for seg in tail.split("/") if seg and "=" not in seg]
        if not segments:
            return None
        candidate = segments[-1]
        if _NODE_ID_PATTERN.fullmatch(candidate) is None:
            return None
        return candidate
    return None


def _category_anchors(soup: BeautifulSoup):
    """优先返回导航容器内的链接，容器不存在时退化为全页类目链接。"""
    for selector in _CONTAINER_SELECTORS:
        container = soup.select_one(selector)
        if container is not None:
            anchors = container.select("a[href]")
            if anchors:
                return anchors
    return soup.select('a[href*="/gp/bestsellers/"], a[href*="/zgbs/"]')


def _parse_category_entries(
    html: str, page_url: str, domain: str
) -> list[_CategoryEntry]:
    """解析页面中的同类目站点链接，按节点 ID 去重并保持出现顺序。"""
    soup = BeautifulSoup(html, "html.parser")
    entries: list[_CategoryEntry] = []
    seen: set[str] = set()
    for anchor in _category_anchors(soup):
        href = anchor.get("href")
        if not isinstance(href, str) or not href.strip():
            continue
        absolute = urljoin(page_url, href.strip())
        parts = urlsplit(absolute)
        if parts.scheme not in ("http", "https"):
            continue
        host = (parts.hostname or "").lower()
        if host != domain and not host.endswith(f".{domain}"):
            continue
        node_id = _extract_node_id(absolute)
        if node_id is None or node_id in seen:
            continue
        name = " ".join(anchor.get_text(" ", strip=True).split())
        if not name:
            continue
        seen.add(node_id)
        entries.append(_CategoryEntry(name=name, node_id=node_id, url=absolute))
    return entries


def _count_nodes(nodes: tuple[CategoryNode, ...]) -> int:
    """统计类目树中的节点总数。"""
    return sum(1 + _count_nodes(node.children) for node in nodes)


class AmazonCategoryAdapter:
    """Amazon 类目页适配器：实现 CategoryPort。"""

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

    def fetch_category_tree(
        self,
        category_name: str = "",
        marketplace: Marketplace = DEFAULT_MARKETPLACE,
        depth: int = DEFAULT_CATEGORY_DEPTH,
    ) -> CategoryTreeResult:
        """获取 Amazon Best Sellers 类目树。

        Args:
            category_name: 类目节点名称；为空时返回可获取的根类目。
            marketplace: 目标站点，默认 US。
            depth: 下钻深度，1 到 MAX_CATEGORY_DEPTH。

        Returns:
            类目树结果；根页失败、无链接或名称未匹配时返回 fallback 空树（Low）。

        Raises:
            ValueError: depth 非法、category_name 非字符串或站点不支持。
        """
        valid_depth = _validate_depth(depth)
        if category_name is None:
            raw_name = ""
        elif isinstance(category_name, str):
            raw_name = category_name
        else:
            raise ValueError("category_name 必须是字符串")
        name = " ".join(raw_name.split())
        mp = _resolve_marketplace(marketplace)
        domain = MARKETPLACE_DOMAINS[mp]
        source_name = f"Amazon Best Sellers 类目页（{domain}）"
        root_url = f"https://www.{domain}/gp/bestsellers/"

        try:
            root_html = self._http.fetch_text(root_url)
        except CrawlerError as exc:
            return self._fallback(
                name,
                mp,
                valid_depth,
                source_name,
                f"{source_name} 获取失败：{exc}",
            )

        root_entries = _parse_category_entries(root_html, root_url, domain)
        if not root_entries:
            return self._fallback(
                name,
                mp,
                valid_depth,
                source_name,
                f"{source_name} 未解析到类目节点（页面结构可能变化或暂无类目）",
            )

        if name:
            matched_index = match_category_name(
                [entry.name for entry in root_entries], name
            )
            if matched_index is None:
                return self._fallback(
                    name,
                    mp,
                    valid_depth,
                    source_name,
                    f"{source_name} 未匹配到类目节点：{name}",
                )
            selected = [root_entries[matched_index]]
        else:
            selected = root_entries

        state = _BuildState(fetches_left=_MAX_FETCHES)
        raw_tree = self._build_nodes(
            selected, level=1, depth=valid_depth, domain=domain, state=state
        )
        pruned_tree = limit_category_tree(
            raw_tree, depth=valid_depth, max_nodes=MAX_CATEGORY_NODES
        )
        node_count = _count_nodes(pruned_tree)
        truncated = _count_nodes(raw_tree) > node_count

        if state.failures:
            confidence = Confidence.LOW
        else:
            confidence = Confidence.HIGH if node_count >= 5 else Confidence.MEDIUM

        if name:
            summary = (
                f"仅基于 {source_name} 匹配类目「{selected[0].name}」，"
                f"返回 {valid_depth} 层类目树（{node_count} 个节点）；"
                "BSR 基准线与类目规模为估计值"
            )
        else:
            summary = (
                f"仅基于 {source_name} 返回根类目树（{node_count} 个节点）；"
                "BSR 基准线与类目规模为估计值"
            )
        notes = [summary]
        if state.failures:
            notes.append(f"部分子类目页获取失败：{len(state.failures)} 个")
        if truncated:
            notes.append("类目节点数已达上限，已按节点上限截断")
        if state.capped:
            notes.append("已达抓取上限，部分子类目未展开")

        return CategoryTreeResult(
            category_name=name,
            marketplace=mp,
            depth=valid_depth,
            tree=pruned_tree,
            source=DataSource.LIVE,
            source_name=source_name,
            fetched_at=self._now(),
            confidence=confidence,
            available=True,
            message="；".join(notes),
        )

    def _build_nodes(
        self,
        entries: list[_CategoryEntry],
        *,
        level: int,
        depth: int,
        domain: str,
        state: _BuildState,
    ) -> tuple[CategoryNode, ...]:
        """按层级递归构建类目节点，必要时抓取子类目页并记录失败。"""
        nodes: list[CategoryNode] = []
        for entry in entries:
            children: tuple[CategoryNode, ...] = ()
            if level < depth:
                if state.fetches_left <= 0:
                    state.capped = True
                else:
                    state.fetches_left -= 1
                    try:
                        child_html = self._http.fetch_text(entry.url)
                    except CrawlerError as exc:
                        state.failures.append(f"{entry.name}：{exc}")
                        child_entries: list[_CategoryEntry] = []
                    else:
                        child_entries = _parse_category_entries(
                            child_html, entry.url, domain
                        )[:_MAX_CHILDREN_PER_NODE]
                    if child_entries:
                        children = self._build_nodes(
                            child_entries,
                            level=level + 1,
                            depth=depth,
                            domain=domain,
                            state=state,
                        )
            nodes.append(
                CategoryNode(
                    name=entry.name,
                    node_id=entry.node_id,
                    level=level,
                    bsr_benchmark=estimate_category_bsr_benchmark(level),
                    market_size_estimate=estimate_category_market_size(level),
                    children=children,
                )
            )
        return tuple(nodes)

    def _fallback(
        self,
        category_name: str,
        marketplace: Marketplace,
        depth: int,
        source_name: str,
        message: str,
    ) -> CategoryTreeResult:
        """构造类目兜底空结构（fallback + Low + 说明）。"""
        return CategoryTreeResult(
            category_name=category_name,
            marketplace=marketplace,
            depth=depth,
            tree=(),
            source=DataSource.FALLBACK,
            source_name=source_name,
            fetched_at=self._now(),
            confidence=Confidence.LOW,
            available=False,
            message=message,
        )
