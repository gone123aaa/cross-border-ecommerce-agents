"""选品调研 Amazon 类目页适配器离线测试（httpx.MockTransport，不触网、不读 .env）。"""

from __future__ import annotations

import random
from datetime import UTC, datetime

import httpx
import pytest

from contexts.product_research.domain.models import Confidence, DataSource, Marketplace
from contexts.product_research.infrastructure.amazon_category_adapter import (
    AmazonCategoryAdapter,
)
from contexts.product_research.infrastructure.compliance_http import (
    ROBOTS_AGENT_TOKEN,
    ComplianceHttpClient,
    CrawlerPolicy,
)

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
DEFAULT_ROBOTS = "User-agent: *\nAllow: /\n"
POLICY = CrawlerPolicy(
    timeout_seconds=5.0,
    max_retries=2,
    min_delay_seconds=1.0,
    max_delay_seconds=2.0,
)
ROOT_URL = "https://www.amazon.com/gp/bestsellers/"

ROOT_HTML = """
<html><body>
<div id="zg_browseRoot"><ul>
  <li><a href="/gp/bestsellers/pet-supplies/">Pet Supplies</a></li>
  <li><a href="https://www.amazon.com/gp/bestsellers/kitchen/">Kitchen &amp; Dining</a></li>
  <li><a href="/gp/bestsellers/home-garden/">Home &amp; Garden</a></li>
  <li><a href="/gp/bestsellers/electronics/">Electronics</a></li>
  <li><a href="/gp/bestsellers/toys-games/">Toys &amp; Games</a></li>
  <li><a href="/gp/bestsellers/ref=zg_bs_nav">Best Sellers</a></li>
  <li><a href="https://example.com/gp/bestsellers/external/">External</a></li>
</ul></div>
</body></html>
"""

PET_CHILD_HTML = """
<html><body>
<div id="zg_browseRoot"><ul>
  <li><a href="/gp/bestsellers/pet-supplies/2975445011/">Dog Fountains</a></li>
  <li><a href="/gp/bestsellers/pet-supplies/2975446011/">Cat Fountains</a></li>
</ul></div>
</body></html>
"""

DOG_CHILD_HTML = """
<html><body>
<div id="zg_browseRoot"><ul>
  <li><a href="/gp/bestsellers/pet-supplies/2975445011/2975445012/">Large Dog Fountains</a></li>
</ul></div>
</body></html>
"""

CAT_CHILD_HTML = """
<html><body>
<div id="zg_browseRoot"><ul></ul></div>
</body></html>
"""


class _Recorder:
    """记录请求与随机延迟，便于断言合规抓取行为。"""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.sleeps: list[float] = []


def _transport(recorder: _Recorder, handler) -> httpx.MockTransport:
    def wrapped(request: httpx.Request) -> httpx.Response:
        recorder.requests.append(request)
        return handler(request)

    return httpx.MockTransport(wrapped)


def _adapter(
    handler,
    *,
    policy: CrawlerPolicy = POLICY,
    recorder: _Recorder | None = None,
) -> tuple[AmazonCategoryAdapter, _Recorder]:
    """构造注入假睡眠与预设随机源的类目适配器。"""
    recorder = recorder or _Recorder()
    http = ComplianceHttpClient(
        policy,
        transport=_transport(recorder, handler),
        sleep=recorder.sleeps.append,
        rng=random.Random(7),
    )
    return AmazonCategoryAdapter(http, now=lambda: NOW), recorder


def _robots_handler(handler, *, robots_status: int = 200, robots_text: str = DEFAULT_ROBOTS):
    """返回先响应 robots.txt、其余交给业务处理器的处理器。"""
    robots = httpx.Response(robots_status, text=robots_text)
    return lambda request: robots if request.url.path == "/robots.txt" else handler(request)


def _pages_handler(pages: dict[str, str], *, statuses: dict[str, int] | None = None):
    """按 URL 返回预设 HTML 或状态码；未配置路径返回 404。"""
    statuses = statuses or {}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url in statuses:
            return httpx.Response(statuses[url], text="error")
        if url in pages:
            return httpx.Response(200, text=pages[url])
        return httpx.Response(404, text="not found")

    return handler


def _page_urls(recorder: _Recorder) -> list[str]:
    return [str(r.url) for r in recorder.requests if r.url.path != "/robots.txt"]


def _sample_pages() -> dict[str, str]:
    return {
        ROOT_URL: ROOT_HTML,
        "https://www.amazon.com/gp/bestsellers/pet-supplies/": PET_CHILD_HTML,
        "https://www.amazon.com/gp/bestsellers/pet-supplies/2975445011/": DOG_CHILD_HTML,
        "https://www.amazon.com/gp/bestsellers/pet-supplies/2975446011/": CAT_CHILD_HTML,
    }


def test_category_adapter_returns_root_tree_when_name_empty() -> None:
    """未指定类目节点：解析根类目链接，忽略根链接跳转、外部链接与 ref 路径。"""
    adapter, recorder = _adapter(_robots_handler(_pages_handler(_sample_pages())))

    result = adapter.fetch_category_tree("", Marketplace.US, depth=1)

    assert result.available is True
    assert result.source is DataSource.LIVE
    assert result.confidence is Confidence.HIGH
    assert result.category_name == ""
    assert result.marketplace is Marketplace.US
    assert result.depth == 1
    assert result.source_name == "Amazon Best Sellers 类目页（amazon.com）"
    assert result.fetched_at == NOW
    assert "类目规模为估计值" in result.message
    assert [node.name for node in result.tree] == [
        "Pet Supplies",
        "Kitchen & Dining",
        "Home & Garden",
        "Electronics",
        "Toys & Games",
    ]
    assert result.tree[0].node_id == "pet-supplies"
    assert result.tree[1].node_id == "kitchen"
    assert result.tree[0].level == 1
    assert result.tree[0].bsr_benchmark == 1000
    assert result.tree[0].market_size_estimate == "大（估计月销量 5 万+）"
    assert result.tree[0].children == ()

    urls = _page_urls(recorder)
    assert urls == [ROOT_URL]
    robots_requests = [r for r in recorder.requests if r.url.path == "/robots.txt"]
    assert len(robots_requests) == 1
    assert str(robots_requests[0].url) == "https://www.amazon.com/robots.txt"
    assert ROBOTS_AGENT_TOKEN in robots_requests[0].headers["user-agent"]
    assert all(1.0 <= delay <= 2.0 for delay in recorder.sleeps)


def test_category_adapter_matches_category_and_drills_children() -> None:
    """指定类目名称：大小写/空白归一后匹配下级类目并抓取子节点页。"""
    adapter, recorder = _adapter(_robots_handler(_pages_handler(_sample_pages())))

    result = adapter.fetch_category_tree("  pet  supplies ", Marketplace.US, depth=2)

    assert result.available is True
    assert result.source is DataSource.LIVE
    assert result.confidence is Confidence.MEDIUM
    assert result.category_name == "pet supplies"
    assert result.depth == 2
    assert len(result.tree) == 1
    root = result.tree[0]
    assert root.name == "Pet Supplies"
    assert root.node_id == "pet-supplies"
    assert root.level == 1
    assert root.bsr_benchmark == 1000
    assert root.market_size_estimate == "大（估计月销量 5 万+）"
    assert [child.name for child in root.children] == ["Dog Fountains", "Cat Fountains"]
    assert [child.node_id for child in root.children] == ["2975445011", "2975446011"]
    assert all(child.level == 2 for child in root.children)
    assert all(child.bsr_benchmark == 5000 for child in root.children)
    assert all(
        child.market_size_estimate == "中（估计月销量 1 万–5 万）"
        for child in root.children
    )
    assert all(child.children == () for child in root.children)
    assert "Pet Supplies" in result.message

    urls = _page_urls(recorder)
    assert urls == [
        ROOT_URL,
        "https://www.amazon.com/gp/bestsellers/pet-supplies/",
    ]


def test_category_adapter_drills_multiple_levels() -> None:
    """depth=3 时继续抓取第二层子节点页，生成三级类目树。"""
    adapter, recorder = _adapter(_robots_handler(_pages_handler(_sample_pages())))

    result = adapter.fetch_category_tree("Pet Supplies", Marketplace.US, depth=3)

    root = result.tree[0]
    dog = root.children[0]
    assert dog.name == "Dog Fountains"
    assert dog.level == 2
    assert [child.name for child in dog.children] == ["Large Dog Fountains"]
    grandchild = dog.children[0]
    assert grandchild.node_id == "2975445012"
    assert grandchild.level == 3
    assert grandchild.bsr_benchmark == 20000
    assert grandchild.market_size_estimate == "小（估计月销量 1 千–1 万）"
    assert root.children[1].children == ()

    assert _page_urls(recorder) == [
        ROOT_URL,
        "https://www.amazon.com/gp/bestsellers/pet-supplies/",
        "https://www.amazon.com/gp/bestsellers/pet-supplies/2975445011/",
        "https://www.amazon.com/gp/bestsellers/pet-supplies/2975446011/",
    ]


def test_category_adapter_partial_match_finds_category() -> None:
    """部分名称匹配可定位根类目（如 pet 匹配 Pet Supplies）。"""
    adapter, _ = _adapter(_robots_handler(_pages_handler(_sample_pages())))

    result = adapter.fetch_category_tree("pet", Marketplace.US, depth=1)

    assert result.available is True
    assert [node.name for node in result.tree] == ["Pet Supplies"]
    assert result.tree[0].children == ()
    assert result.confidence is Confidence.MEDIUM


def test_category_adapter_depth_one_does_not_fetch_children() -> None:
    """depth=1 时即使指定类目名称也只请求根类目页。"""
    adapter, recorder = _adapter(_robots_handler(_pages_handler(_sample_pages())))

    result = adapter.fetch_category_tree("Pet Supplies", Marketplace.US, depth=1)

    root = result.tree[0]
    assert root.name == "Pet Supplies"
    assert root.children == ()
    assert _page_urls(recorder) == [ROOT_URL]


def test_category_adapter_unmatched_category_returns_fallback() -> None:
    """类目名称未匹配到时返回空树 fallback/Low，且不再请求子页。"""
    adapter, recorder = _adapter(_robots_handler(_pages_handler(_sample_pages())))

    result = adapter.fetch_category_tree("Outdoor Furniture", Marketplace.US, depth=2)

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.tree == ()
    assert result.category_name == "Outdoor Furniture"
    assert result.depth == 2
    assert "未匹配到类目节点" in result.message
    assert "Outdoor Furniture" in result.message
    assert result.source_name == "Amazon Best Sellers 类目页（amazon.com）"
    assert result.fetched_at == NOW
    assert _page_urls(recorder) == [ROOT_URL]


def test_category_adapter_child_page_blocked_keeps_partial_tree() -> None:
    """子类目页被阻断时保留已匹配节点，标记 Low 并说明获取失败。"""
    child_url = "https://www.amazon.com/gp/bestsellers/pet-supplies/"
    handler = _robots_handler(
        _pages_handler(_sample_pages(), statuses={child_url: 403})
    )
    adapter, recorder = _adapter(handler)

    result = adapter.fetch_category_tree("Pet Supplies", Marketplace.US, depth=2)

    assert result.available is True
    assert result.source is DataSource.LIVE
    assert result.confidence is Confidence.LOW
    assert len(result.tree) == 1
    assert result.tree[0].name == "Pet Supplies"
    assert result.tree[0].children == ()
    assert "获取失败" in result.message
    assert _page_urls(recorder) == [ROOT_URL, child_url]


def test_category_adapter_root_blocked_returns_fallback_without_retry() -> None:
    """根类目页 403 立即返回 fallback/Low，不重试。"""
    adapter, recorder = _adapter(
        _robots_handler(_pages_handler(_sample_pages(), statuses={ROOT_URL: 403}))
    )

    result = adapter.fetch_category_tree("Pet Supplies", Marketplace.US, depth=2)

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.tree == ()
    assert "获取失败" in result.message
    assert _page_urls(recorder) == [ROOT_URL]


def test_category_adapter_respects_robots_disallow() -> None:
    """robots.txt 禁止抓取时不请求类目页，直接返回 fallback/Low。"""
    adapter, recorder = _adapter(
        _robots_handler(
            _pages_handler(_sample_pages()),
            robots_text="User-agent: *\nDisallow: /\n",
        )
    )

    result = adapter.fetch_category_tree("", Marketplace.US, depth=1)

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.tree == ()
    assert "获取失败" in result.message
    assert _page_urls(recorder) == []


@pytest.mark.parametrize(
    "html",
    [
        "",
        "<html><body>no category links</body></html>",
        '<div id="zg_browseRoot"><a href="/gp/bestsellers/">Best Sellers</a></div>',
        '<div id="zg_browseRoot"><a href="/gp/bestsellers/ref=zg_bs_nav">Home</a></div>',
    ],
)
def test_category_adapter_invalid_html_returns_fallback(html: str) -> None:
    """页面缺少可用类目链接时返回空树 fallback/Low 与未解析说明。"""
    adapter, _ = _adapter(_robots_handler(lambda request: httpx.Response(200, text=html)))

    result = adapter.fetch_category_tree("", Marketplace.US, depth=2)

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.tree == ()
    assert "未解析到" in result.message


def test_category_adapter_limits_nodes_to_max() -> None:
    """类目节点数超过上限时按先序截断并说明。"""
    links = "".join(
        f'<li><a href="/gp/bestsellers/cat-{index}/">Category {index}</a></li>'
        for index in range(35)
    )
    html = f'<div id="zg_browseRoot"><ul>{links}</ul></div>'
    adapter, recorder = _adapter(_robots_handler(lambda request: httpx.Response(200, text=html)))

    result = adapter.fetch_category_tree("", Marketplace.US, depth=1)

    assert result.available is True
    assert result.source is DataSource.LIVE
    assert len(result.tree) == 30
    assert result.tree[0].name == "Category 0"
    assert result.tree[-1].name == "Category 29"
    assert "截断" in result.message
    assert _page_urls(recorder) == [ROOT_URL]


def test_category_adapter_uses_domestic_container_for_root_links() -> None:
    """存在 zg_browseRoot 容器时优先解析容器内类目链接，避免页面其他链接干扰。"""
    html = """
    <html><body>
      <a href="/gp/bestsellers/electronics/">Electronics</a>
      <div id="zg_browseRoot"><ul>
        <li><a href="/gp/bestsellers/pet-supplies/">Pet Supplies</a></li>
      </ul></div>
    </body></html>
    """
    adapter, _ = _adapter(_robots_handler(lambda request: httpx.Response(200, text=html)))

    result = adapter.fetch_category_tree("", Marketplace.US, depth=1)

    assert [node.name for node in result.tree] == ["Pet Supplies"]


@pytest.mark.parametrize(
    ("marketplace", "domain"),
    [
        (Marketplace.US, "amazon.com"),
        (Marketplace.UK, "amazon.co.uk"),
        (Marketplace.DE, "amazon.de"),
        (Marketplace.JP, "amazon.co.jp"),
        (Marketplace.CA, "amazon.ca"),
    ],
)
def test_category_adapter_uses_marketplace_domain(
    marketplace: Marketplace, domain: str
) -> None:
    """不同站点请求对应域名的类目页并写入来源名称。"""
    html = '<div id="zg_browseRoot"><a href="/gp/bestsellers/pet-supplies/">Pet Supplies</a></div>'
    adapter, recorder = _adapter(
        _robots_handler(lambda request: httpx.Response(200, text=html))
    )

    result = adapter.fetch_category_tree("", marketplace, depth=1)

    assert result.marketplace is marketplace
    assert result.source_name == f"Amazon Best Sellers 类目页（{domain}）"
    assert _page_urls(recorder) == [f"https://www.{domain}/gp/bestsellers/"]


@pytest.mark.parametrize("depth", [0, -1, True, "2", 1.5, 6])
def test_category_adapter_rejects_invalid_depth(depth: object) -> None:
    """非法深度抛 ValueError 且不发请求。"""
    adapter, recorder = _adapter(_robots_handler(_pages_handler(_sample_pages())))

    with pytest.raises(ValueError):
        adapter.fetch_category_tree("", Marketplace.US, depth=depth)  # type: ignore[arg-type]

    assert recorder.requests == []


def test_category_adapter_rejects_invalid_marketplace() -> None:
    """非法站点抛 ValueError 且不发请求。"""
    adapter, recorder = _adapter(_robots_handler(_pages_handler(_sample_pages())))

    with pytest.raises(ValueError):
        adapter.fetch_category_tree("", "FR", depth=1)  # type: ignore[arg-type]

    assert recorder.requests == []


@pytest.mark.live
def test_category_adapter_live_root_bestsellers() -> None:
    """真实抓取 Amazon Best Sellers 根类目（live，默认跳过，不绕过反爬）。"""
    http = ComplianceHttpClient(CrawlerPolicy(max_retries=0))
    try:
        adapter = AmazonCategoryAdapter(http)
        result = adapter.fetch_category_tree("", Marketplace.US, depth=1)
    finally:
        http.close()

    assert result.marketplace is Marketplace.US
    if result.available:
        assert result.tree
        assert all(node.level == 1 for node in result.tree)
    else:
        assert result.confidence is Confidence.LOW
        assert result.tree == ()
