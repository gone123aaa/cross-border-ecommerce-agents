"""选品调研 1688/Alibaba 供应商搜索页适配器离线测试（httpx.MockTransport，不触网）。"""

from __future__ import annotations

import random
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest

from contexts.product_research.domain.models import (
    Confidence,
    DataSource,
    SupplierPlatform,
)
from contexts.product_research.domain.rules import SUPPLIER_LEAD_NOTE
from contexts.product_research.infrastructure.compliance_http import (
    ROBOTS_AGENT_TOKEN,
    ComplianceHttpClient,
    CrawlerPolicy,
)
from contexts.product_research.infrastructure.supplier_adapter import (
    SupplierSearchAdapter,
)
from contexts.product_research.infrastructure.supplier_renderer import (
    SupplierRenderError,
)

NOW = datetime(2026, 12, 24, 14, 0, tzinfo=UTC)
DEFAULT_ROBOTS = "User-agent: *\nAllow: /\n"
POLICY = CrawlerPolicy(
    timeout_seconds=5.0,
    max_retries=2,
    min_delay_seconds=1.0,
    max_delay_seconds=2.0,
)

SOURCE_1688 = "1688 供应商搜索页（1688.com）"
SOURCE_ALIBABA = "Alibaba 供应商搜索页（alibaba.com）"

HTML_1688 = """
<html><body>
<div class="offer-list">
  <div class="sm-offer-item" data-offer-id="1001">
    <a class="offer-title" href="//detail.1688.com/offer/1001.html"
       title="宠物饮水机 静音款">宠物饮水机 静音款</a>
    <div class="price">¥12.50</div>
    <div class="moq">起订量 100 件</div>
    <div class="shop-rating">4.8</div>
    <div class="revenue">年营收 500 万</div>
    <div class="contact">联系供应商</div>
  </div>
  <div class="sm-offer-item" data-offer-id="1002">
    <a class="offer-title" href="https://detail.1688.com/offer/1002.html">宠物饮水机 滤芯款</a>
    <div class="price">¥ 8.80 - 10.00</div>
    <div class="moq">起订量 200 件</div>
    <div class="shop-rating">4.6</div>
    <div class="revenue">年营收 200 万</div>
    <div class="contact">联系供应商</div>
  </div>
  <div class="sm-offer-item" data-offer-id="1003">
    <a class="offer-title" href="https://detail.1688.com/offer/1003.html">宠物饮水机 大容量</a>
    <div class="price">¥15.00</div>
    <div class="moq">起订量 50 件</div>
    <div class="shop-rating">4.9</div>
    <div class="revenue">年营收 800 万</div>
    <div class="contact">联系供应商：0571-1234</div>
  </div>
  <div class="sm-offer-item" data-offer-id="1004">
    <a class="offer-title" href="https://detail.1688.com/offer/1004.html">宠物饮水机 便携款</a>
    <div class="price">¥6.00</div>
    <div class="moq">起订量 300 件</div>
    <div class="shop-rating">4.5</div>
    <div class="revenue">年营收 100 万</div>
    <div class="contact">联系供应商</div>
  </div>
  <div class="sm-offer-item" data-offer-id="1005">
    <a class="offer-title" href="https://detail.1688.com/offer/1005.html">宠物饮水机 定制款</a>
    <div class="price">面议</div>
    <div class="moq">起订量 50 件</div>
    <div class="shop-rating">4.4</div>
    <div class="revenue">年营收 50 万</div>
    <div class="contact">联系供应商</div>
  </div>
</div>
</body></html>
"""

HTML_ALIBABA = """
<html><body>
<div class="search-result-list">
  <div class="fy23-search-card" data-offer-id="ali-1">
    <a class="search-card-e-title"
       href="//www.alibaba.com/product-detail/pet-fountain_1001.html">
      Pet Water Fountain Stainless Steel
    </a>
    <div class="search-card-e-price-main">US$1,280.00</div>
    <div class="search-card-e-minimum-order">Min. order: 50 pieces</div>
    <div class="search-card-e-supplier-rating">4.9</div>
    <div class="search-card-e-revenue">US$5M+</div>
    <div class="search-card-e-contact">Contact supplier</div>
  </div>
  <div class="fy23-search-card" data-offer-id="ali-2">
    <a class="search-card-e-title"
       href="/product-detail/pet-fountain_1002.html">Pet Fountain Quiet</a>
    <div class="search-card-e-price-main">US$3.20</div>
    <div class="search-card-e-minimum-order">Min. order: 100 pieces</div>
    <div class="search-card-e-supplier-rating">4.7</div>
    <div class="search-card-e-revenue">US$1M+</div>
    <div class="search-card-e-contact">Contact supplier</div>
  </div>
</div>
</body></html>
"""

HTML_EDGE_CARDS = """
<html><body>
  <div class="sm-offer-item" data-offer-id="x1">
    <a class="offer-title" href="https://detail.1688.com/offer/x1.html">   </a>
    <div class="price">¥9.90</div>
  </div>
  <div class="sm-offer-item" data-offer-id="x2">
    <a class="offer-title" href="javascript:void(0)"> 便携  饮水机 </a>
    <div class="price">面议</div>
  </div>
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


class _FakeRenderer:
    """记录渲染调用的假渲染器；按预设返回 HTML 或抛异常。"""

    def __init__(
        self,
        *,
        html: str = "",
        error: Exception | None = None,
    ) -> None:
        self._html = html
        self._error = error
        self.calls: list[dict] = []

    def render(self, url: str, *, wait_selector: str | None = None) -> str:
        self.calls.append({"url": url, "wait_selector": wait_selector})
        if self._error is not None:
            raise self._error
        return self._html


def _adapter(
    handler,
    *,
    policy: CrawlerPolicy = POLICY,
    recorder: _Recorder | None = None,
    renderer: object | None = None,
) -> tuple[SupplierSearchAdapter, _Recorder]:
    """构造注入假睡眠与预设随机源的供应商适配器。"""
    recorder = recorder or _Recorder()
    http = ComplianceHttpClient(
        policy,
        transport=_transport(recorder, handler),
        sleep=recorder.sleeps.append,
        rng=random.Random(7),
    )
    return SupplierSearchAdapter(
        http, now=lambda: NOW, renderer=renderer
    ), recorder


def _robots_handler(
    handler, *, robots_status: int = 200, robots_text: str = DEFAULT_ROBOTS
):
    """返回先响应 robots.txt、其余交给业务处理器的处理器。"""
    robots = httpx.Response(robots_status, text=robots_text)
    return lambda request: robots if request.url.path == "/robots.txt" else handler(request)


def _page_handler(html: str, *, status: int = 200):
    """返回固定 HTML 或状态码的处理器。"""

    def handler(request: httpx.Request) -> httpx.Response:
        if status != 200:
            return httpx.Response(status, text="error")
        return httpx.Response(200, text=html)

    return handler


def _page_requests(recorder: _Recorder) -> list[httpx.Request]:
    return [r for r in recorder.requests if r.url.path != "/robots.txt"]


def test_supplier_adapter_parses_1688_cards_sorted_by_price() -> None:
    """解析 1688 公开搜索页：字段归一化、缺失价格置后、按价格升序并合规请求。"""
    adapter, recorder = _adapter(
        _robots_handler(_page_handler(HTML_1688))
    )

    result = adapter.search_suppliers("宠物饮水机")

    assert result.available is True
    assert result.source is DataSource.LIVE
    assert result.confidence is Confidence.HIGH
    assert result.product_name == "宠物饮水机"
    assert result.platform is SupplierPlatform.ALIBABA_1688
    assert result.source_name == SOURCE_1688
    assert result.fetched_at == NOW
    assert "按价格升序" in result.message
    assert SUPPLIER_LEAD_NOTE in result.message
    assert [item.name for item in result.suppliers] == [
        "宠物饮水机 便携款",
        "宠物饮水机 滤芯款",
        "宠物饮水机 静音款",
        "宠物饮水机 大容量",
        "宠物饮水机 定制款",
    ]

    first = result.suppliers[0]
    assert first.platform is SupplierPlatform.ALIBABA_1688
    assert first.price == Decimal("6.00")
    assert first.min_order_quantity == 300
    assert first.shop_rating == 4.5
    assert first.revenue == "年营收 100 万"
    assert first.contact == "联系供应商"
    assert first.url == "https://detail.1688.com/offer/1004.html"
    assert first.currency == "CNY"

    range_card = result.suppliers[1]
    assert range_card.price == Decimal("8.80")
    assert range_card.min_order_quantity == 200

    protocol_relative = result.suppliers[2]
    assert protocol_relative.price == Decimal("12.50")
    assert protocol_relative.shop_rating == 4.8
    assert protocol_relative.url == "https://detail.1688.com/offer/1001.html"

    missing_price = result.suppliers[4]
    assert missing_price.price is None
    assert missing_price.min_order_quantity == 50

    robots_request = recorder.requests[0]
    assert robots_request.url.path == "/robots.txt"
    assert ROBOTS_AGENT_TOKEN in robots_request.headers["user-agent"]

    page_requests = _page_requests(recorder)
    assert len(page_requests) == 1
    search = page_requests[0]
    assert search.url.scheme == "https"
    assert search.url.host == "s.1688.com"
    assert search.url.path == "/selloffer/offer_search.htm"
    # 1688 搜索词按 GBK 编码（UTF-8 会被站点误解码导致返回无关商品）
    assert search.url.query == b"keywords=%B3%E8%CE%EF%D2%FB%CB%AE%BB%FA"

    assert len(recorder.sleeps) == 2
    assert all(1.0 <= delay <= 2.0 for delay in recorder.sleeps)


def test_supplier_adapter_parses_alibaba_cards_with_usd() -> None:
    """解析 Alibaba 公开搜索页：美元报价、相对链接补全与中等置信度。"""
    adapter, recorder = _adapter(
        _robots_handler(_page_handler(HTML_ALIBABA))
    )

    result = adapter.search_suppliers(
        "pet water fountain", SupplierPlatform.ALIBABA
    )

    assert result.available is True
    assert result.source is DataSource.LIVE
    assert result.confidence is Confidence.MEDIUM
    assert result.platform is SupplierPlatform.ALIBABA
    assert result.source_name == SOURCE_ALIBABA
    assert result.fetched_at == NOW
    assert [item.name for item in result.suppliers] == [
        "Pet Fountain Quiet",
        "Pet Water Fountain Stainless Steel",
    ]

    quiet = result.suppliers[0]
    assert quiet.platform is SupplierPlatform.ALIBABA
    assert quiet.price == Decimal("3.20")
    assert quiet.min_order_quantity == 100
    assert quiet.shop_rating == 4.7
    assert quiet.revenue == "US$1M+"
    assert quiet.contact == "Contact supplier"
    assert quiet.url == "https://www.alibaba.com/product-detail/pet-fountain_1002.html"
    assert quiet.currency == "USD"

    steel = result.suppliers[1]
    assert steel.price == Decimal("1280.00")
    assert steel.min_order_quantity == 50
    assert steel.shop_rating == 4.9
    assert steel.revenue == "US$5M+"
    assert steel.url == "https://www.alibaba.com/product-detail/pet-fountain_1001.html"
    assert steel.currency == "USD"

    page_requests = _page_requests(recorder)
    assert len(page_requests) == 1
    search = page_requests[0]
    assert search.url.host == "www.alibaba.com"
    assert search.url.path == "/trade/search"
    assert search.url.params["SearchText"] == "pet water fountain"


def test_supplier_adapter_filters_by_price_range_moq_and_limit() -> None:
    """按目标价格区间、起订量上限过滤，排序后截断到 limit。"""
    adapter, _ = _adapter(_robots_handler(_page_handler(HTML_1688)))

    result = adapter.search_suppliers(
        "宠物饮水机",
        min_price=Decimal("5"),
        max_price=Decimal("13"),
        min_order_quantity=250,
        limit=2,
    )

    assert result.available is True
    assert result.source is DataSource.LIVE
    assert result.confidence is Confidence.MEDIUM
    assert [item.name for item in result.suppliers] == [
        "宠物饮水机 滤芯款",
        "宠物饮水机 静音款",
    ]
    assert [item.price for item in result.suppliers] == [
        Decimal("8.80"),
        Decimal("12.50"),
    ]


def test_supplier_adapter_moq_filter_keeps_none_price_after_priced() -> None:
    """起订量筛选只保留起订量不高于目标值的供应商，缺失价格仍排最后。"""
    adapter, _ = _adapter(_robots_handler(_page_handler(HTML_1688)))

    result = adapter.search_suppliers("宠物饮水机", min_order_quantity=60)

    assert [item.name for item in result.suppliers] == [
        "宠物饮水机 大容量",
        "宠物饮水机 定制款",
    ]
    assert result.suppliers[0].price == Decimal("15.00")
    assert result.suppliers[1].price is None


def test_supplier_adapter_returns_fallback_when_filters_exclude_all() -> None:
    """筛选后无匹配供应商时返回空结构 + fallback + Low 并说明原因。"""
    adapter, recorder = _adapter(_robots_handler(_page_handler(HTML_1688)))

    result = adapter.search_suppliers("宠物饮水机", min_price=Decimal("100"))

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.suppliers == ()
    assert result.fetched_at == NOW
    assert "筛选后无匹配" in result.message
    assert len(_page_requests(recorder)) == 1


def test_supplier_adapter_skips_cards_without_name_and_normalizes_optional_fields() -> None:
    """无名称卡片跳过；缺失字段保持 None/空串，非法链接置空，空白名称合并。"""
    adapter, _ = _adapter(_robots_handler(_page_handler(HTML_EDGE_CARDS)))

    result = adapter.search_suppliers("饮水机")

    assert result.available is True
    assert result.confidence is Confidence.MEDIUM
    assert len(result.suppliers) == 1
    item = result.suppliers[0]
    assert item.name == "便携 饮水机"
    assert item.platform is SupplierPlatform.ALIBABA_1688
    assert item.price is None
    assert item.min_order_quantity is None
    assert item.shop_rating is None
    assert item.revenue == ""
    assert item.contact == ""
    assert item.url == ""
    assert item.currency == "CNY"


HTML_1688_RENDERED = """
<html><body>
<div class="offerList--FsydnV_n">
  <div class="gridCell--PjMmdJiZ" data-offer-grid-cell="true"
       data-offer-expose-id="1071464947851" data-complete-offer-id="1071464947851">
    <a class="offerCard--dMshu5T4"
       href="http://detail.1688.com/offer/1071464947851.html?trace_log=normal">
      <div class="offerImgWrapper--PPeb9zrY"><span class="actionItem--DR279qxy">找相似</span></div>
      <div class="titleRow--yU3JSAPp">
        <div class="titleText--R1FHVG6p">不锈钢厨房水槽过滤弹跳芯下水器</div>
      </div>
      <div class="priceRow--NNjRRNPe">
        <div class="priceItem--bNS5jF6F">
          <span class="priceSign--nAa0s13U">¥</span>
          <span class="priceMain--gOVM3HWw">12</span>
          <span class="priceSub--cRZNE4GV">.50</span>
        </div>
      </div>
      <div class="tagRow--Z7OOke3e">退货包运费</div>
      <div class="shopRow--QU6RrAOK">
        <div class="colLeft--yp2ZcHxR">义乌市测试供应商有限公司</div>
      </div>
    </a>
  </div>
</div>
</body></html>
"""


def test_supplier_adapter_parses_modern_1688_rendered_dom_cards() -> None:
    """解析新版 1688 渲染 DOM：gridCell 卡片、titleText、priceMain/priceSub 与 offerCard 链接。"""
    adapter, _ = _adapter(_robots_handler(_page_handler(HTML_1688_RENDERED)))

    result = adapter.search_suppliers("宠物饮水机")

    assert result.available is True
    assert result.source is DataSource.LIVE
    assert result.platform is SupplierPlatform.ALIBABA_1688
    assert len(result.suppliers) == 1
    item = result.suppliers[0]
    assert item.name == "不锈钢厨房水槽过滤弹跳芯下水器"
    assert item.price == Decimal("12.50")
    assert item.currency == "CNY"
    assert item.url == (
        "http://detail.1688.com/offer/1071464947851.html?trace_log=normal"
    )
    assert result.fetched_at == NOW


def test_supplier_adapter_uses_renderer_for_1688_without_http_requests() -> None:
    """注入渲染器后 1688 走单次浏览器渲染，不发任何 HTTP 请求（含 robots）。"""
    renderer = _FakeRenderer(html=HTML_1688_RENDERED)
    adapter, recorder = _adapter(
        _robots_handler(_page_handler(HTML_1688)), renderer=renderer
    )

    result = adapter.search_suppliers("宠物饮水机")

    assert result.available is True
    assert result.source is DataSource.LIVE
    assert result.platform is SupplierPlatform.ALIBABA_1688
    assert len(result.suppliers) == 1
    assert result.suppliers[0].price == Decimal("12.50")
    assert renderer.calls == [
        {
            "url": (
                "https://s.1688.com/selloffer/offer_search.htm"
                "?keywords=%B3%E8%CE%EF%D2%FB%CB%AE%BB%FA"
            ),
            "wait_selector": '[data-offer-grid-cell="true"]',
        }
    ]
    assert recorder.requests == []


def test_supplier_adapter_returns_fallback_when_renderer_fails_once() -> None:
    """渲染失败时仅尝试一次并返回 fallback + 明确说明，不回退到 HTTP。"""
    renderer = _FakeRenderer(
        error=SupplierRenderError("1688 页面渲染失败：TimeoutError: timeout")
    )
    adapter, recorder = _adapter(
        _robots_handler(_page_handler(HTML_1688)), renderer=renderer
    )

    result = adapter.search_suppliers("宠物饮水机")

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.suppliers == ()
    assert result.fetched_at == NOW
    assert SOURCE_1688 in result.message
    assert "获取失败（浏览器渲染）" in result.message
    assert "TimeoutError" in result.message
    assert len(renderer.calls) == 1
    assert recorder.requests == []


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        (
            '<html><head><link rel="preload" as="script" '
            'href="https://g.alicdn.com/1688-search/offer_search/0.2.94/js/main.js" />'
            "</head><body><div id=\"app\"></div></body></html>",
            "前端渲染",
        ),
        (
            '<script>window._config_ = {"action": "login", '
            '"url": "https://login.1688.com/member/signin.htm"}</script>',
            "要求登录或风控验证",
        ),
    ],
)
def test_supplier_adapter_renderer_output_detects_spa_shell_and_login_wall(
    html: str, expected: str
) -> None:
    """渲染后的页面仍是壳页或登录墙时，返回对应的明确降级说明。"""
    renderer = _FakeRenderer(html=html)
    adapter, recorder = _adapter(
        _robots_handler(_page_handler(HTML_1688)), renderer=renderer
    )

    result = adapter.search_suppliers("宠物饮水机")

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.suppliers == ()
    assert expected in result.message
    assert "页面结构可能变化" not in result.message
    assert len(renderer.calls) == 1
    assert recorder.requests == []


def test_supplier_adapter_renderer_does_not_affect_alibaba_http_path() -> None:
    """注入渲染器只影响 1688；Alibaba 仍走原纯 HTTP 路径且不调用渲染器。"""
    renderer = _FakeRenderer(html=HTML_1688_RENDERED)
    adapter, recorder = _adapter(
        _robots_handler(_page_handler(HTML_ALIBABA)), renderer=renderer
    )

    result = adapter.search_suppliers(
        "pet water fountain", SupplierPlatform.ALIBABA
    )

    assert result.available is True
    assert result.platform is SupplierPlatform.ALIBABA
    assert [item.name for item in result.suppliers] == [
        "Pet Fountain Quiet",
        "Pet Water Fountain Stainless Steel",
    ]
    assert renderer.calls == []
    assert len(_page_requests(recorder)) == 1


def test_supplier_adapter_renderer_not_called_on_invalid_params() -> None:
    """参数非法时在渲染前抛出 ValueError，不启动浏览器也不发请求。"""
    renderer = _FakeRenderer(html=HTML_1688_RENDERED)
    adapter, recorder = _adapter(
        _robots_handler(_page_handler(HTML_1688)), renderer=renderer
    )

    with pytest.raises(ValueError):
        adapter.search_suppliers("")

    assert renderer.calls == []
    assert recorder.requests == []


def test_supplier_adapter_prefers_detail_offer_link_over_ad_redirect() -> None:
    """同一卡片同时有推广跳转链接与 detail.1688.com/offer/ 链接时优先商品详情链接。"""
    html = """
    <html><body>
      <div data-offer-grid-cell="true" data-complete-offer-id="12345">
        <a href="https://dj.1688.com/ci_bb?a=1">推广</a>
        <a href="https://detail.1688.com/offer/12345.html"
           class="titleText--x">宠物饮水机 静音款</a>
      </div>
    </body></html>
    """
    adapter, _ = _adapter(_robots_handler(_page_handler(html)))

    result = adapter.search_suppliers("宠物饮水机")

    assert result.available is True
    assert result.suppliers[0].url == "https://detail.1688.com/offer/12345.html"


@pytest.mark.parametrize(
    ("attrs", "expected_id"),
    [
        (
            'data-complete-offer-id="1071464947851" data-offer-expose-id="999"',
            "1071464947851",
        ),
        ('data-offer-expose-id="1071464947852"', "1071464947852"),
    ],
)
def test_supplier_adapter_builds_canonical_offer_url_from_card_id(
    attrs: str, expected_id: str
) -> None:
    """仅有关联推广链接时，用卡片 data-*-offer-id 构造 detail.1688.com 商品链接。"""
    html = f"""
    <html><body>
      <div data-offer-grid-cell="true" {attrs}>
        <a href="https://dj.1688.com/ci_bb?a=1">
          <div class="titleText--x">宠物饮水机 静音款</div>
        </a>
      </div>
    </body></html>
    """
    adapter, _ = _adapter(_robots_handler(_page_handler(html)))

    result = adapter.search_suppliers("宠物饮水机")

    assert result.available is True
    assert result.suppliers[0].url == (
        f"https://detail.1688.com/offer/{expected_id}.html"
    )


def test_supplier_adapter_falls_back_to_ad_link_when_offer_id_not_numeric() -> None:
    """卡片 ID 非纯数字时不构造商品链接，保留原有合法链接兜底。"""
    html = """
    <html><body>
      <div data-offer-grid-cell="true" data-complete-offer-id="abc">
        <a href="https://dj.1688.com/ci_bb?a=1">
          <div class="titleText--x">宠物饮水机 静音款</div>
        </a>
      </div>
    </body></html>
    """
    adapter, _ = _adapter(_robots_handler(_page_handler(html)))

    result = adapter.search_suppliers("宠物饮水机")

    assert result.available is True
    assert result.suppliers[0].url == "https://dj.1688.com/ci_bb?a=1"


def test_supplier_adapter_does_not_build_1688_url_for_alibaba_card() -> None:
    """Alibaba 卡片即使带纯数字 data-offer-id 也不会被构造成 1688 详情链接。"""
    html = """
    <html><body>
      <div class="fy23-search-card" data-offer-id="12345">
        <h2>Pet Water Fountain</h2>
      </div>
    </body></html>
    """
    adapter, _ = _adapter(_robots_handler(_page_handler(html)))

    result = adapter.search_suppliers(
        "pet water fountain", SupplierPlatform.ALIBABA
    )

    assert result.available is True
    assert result.suppliers[0].url == ""


def _rendered_card_with_text(text: str) -> str:
    """构造只含给定卡片文本的新版 1688 渲染卡片（无 MOQ 专用选择器类名）。"""
    return f"""
    <html><body>
      <div data-offer-grid-cell="true" data-complete-offer-id="1">
        <a href="https://detail.1688.com/offer/1.html">
          <div class="titleText--x">宠物饮水机</div>
          <div class="priceMain--x">9.90</div>
          <div class="tagRow--x">{text}</div>
        </a>
      </div>
    </body></html>
    """


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2件起批", 2),
        ("100个起订", 100),
        ("≥50件起批", 50),
        ("起批 20 件", 20),
        ("起订量：300件", 300),
        ("1,000件起批", 1000),
        ("满2件包邮", None),
        ("2件装 包邮", None),
        ("¥9.90", None),
    ],
)
def test_supplier_adapter_parses_moq_from_card_text_without_false_positive(
    text: str, expected: int | None
) -> None:
    """无 MOQ 专用节点时从卡片文本识别「N件起批/起订」等表达，不误识别满减/包装/价格。"""
    adapter, _ = _adapter(
        _robots_handler(_page_handler(_rendered_card_with_text(text)))
    )

    result = adapter.search_suppliers("宠物饮水机")

    assert result.available is True
    assert result.suppliers[0].min_order_quantity == expected


def test_supplier_adapter_reports_spa_shell_requires_browser_rendering() -> None:
    """1688 返回前端渲染壳页（无商品卡片）时给出需浏览器渲染/登录会话的明确说明。"""
    html = (
        '<html><head><link rel="preload" as="script" '
        'href="https://g.alicdn.com/1688-search/offer_search/0.2.94/js/main.js" />'
        '</head><body><div id="app"></div></body></html>'
    )
    adapter, _ = _adapter(_robots_handler(_page_handler(html)))

    result = adapter.search_suppliers("宠物饮水机")

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.suppliers == ()
    assert "前端渲染" in result.message
    assert "浏览器渲染" in result.message
    assert "页面结构可能变化" not in result.message


def test_supplier_adapter_returns_fallback_when_no_cards_parsed() -> None:
    """页面结构不含可解析卡片时返回空结构 + fallback + Low。"""
    html = "<html><body><div class='empty'>暂无相关供应商</div></body></html>"
    adapter, _ = _adapter(_robots_handler(_page_handler(html)))

    result = adapter.search_suppliers("water fountain")

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.suppliers == ()
    assert result.product_name == "water fountain"
    assert result.platform is SupplierPlatform.ALIBABA_1688
    assert result.fetched_at == NOW
    assert SOURCE_1688 in result.message
    assert "未解析到" in result.message


@pytest.mark.parametrize(
    "html",
    [
        '<script>window._config_ = {"action": "login", "url": "https://login.1688.com/member/signin.htm"}</script>',
        '<script>location.href="https://s.1688.com/selloffer/offer_search.htm/_____tmd_____/page/login_jump?rand=x"</script>',
        '<script>window._config_ = { "action" : "login" }</script>',
    ],
)
def test_supplier_adapter_detects_login_wall_and_reports_clear_reason(html: str) -> None:
    """1688/Alibaba 返回登录/风控跳转页时返回 fallback + 明确登录说明，不误报结构变化。"""
    adapter, _ = _adapter(_robots_handler(_page_handler(html)))

    result = adapter.search_suppliers("宠物饮水机")

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.suppliers == ()
    assert SOURCE_1688 in result.message
    assert "要求登录或风控验证" in result.message
    assert "页面结构可能变化" not in result.message


@pytest.mark.parametrize("status", [403, 429, 503])
def test_supplier_adapter_does_not_retry_blocked_status(status: int) -> None:
    """403/429/503 视为反爬阻断，不重试、不绕过，直接降级。"""
    adapter, recorder = _adapter(
        _robots_handler(_page_handler("", status=status))
    )

    result = adapter.search_suppliers("water fountain")

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.suppliers == ()
    assert result.fetched_at == NOW
    assert "获取失败" in result.message
    assert len(_page_requests(recorder)) == 1


def test_supplier_adapter_respects_robots_disallow() -> None:
    """robots.txt 禁止抓取时不请求搜索页，返回降级空结构。"""
    adapter, recorder = _adapter(
        _robots_handler(
            _page_handler(HTML_1688),
            robots_text="User-agent: *\nDisallow: /\n",
        )
    )

    result = adapter.search_suppliers("宠物饮水机")

    assert result.available is False
    assert result.source is DataSource.FALLBACK
    assert result.confidence is Confidence.LOW
    assert result.suppliers == ()
    assert "获取失败" in result.message
    assert _page_requests(recorder) == []
    assert any(r.url.path == "/robots.txt" for r in recorder.requests)
    assert len(recorder.sleeps) == 1


def test_supplier_adapter_respects_disallow_for_alibaba_host() -> None:
    """Alibaba 站点同样先检查 robots.txt 禁止规则。"""
    adapter, recorder = _adapter(
        _robots_handler(
            _page_handler(HTML_ALIBABA),
            robots_text="User-agent: *\nDisallow: /trade/\n",
        )
    )

    result = adapter.search_suppliers(
        "pet water fountain", SupplierPlatform.ALIBABA
    )

    assert result.available is False
    assert result.suppliers == ()
    assert _page_requests(recorder) == []


@pytest.mark.parametrize(
    "call",
    [
        lambda a: a.search_suppliers(""),
        lambda a: a.search_suppliers("   "),
        lambda a: a.search_suppliers("water fountain", "amazon"),
        lambda a: a.search_suppliers("water fountain", 1688),
        lambda a: a.search_suppliers("water fountain", min_price=Decimal("-0.01")),
        lambda a: a.search_suppliers("water fountain", max_price=Decimal("-1")),
        lambda a: a.search_suppliers(
            "water fountain", min_price=Decimal("10"), max_price=Decimal("5")
        ),
        lambda a: a.search_suppliers("water fountain", min_price=Decimal("NaN")),
        lambda a: a.search_suppliers("water fountain", max_price=Decimal("Infinity")),
        lambda a: a.search_suppliers("water fountain", min_order_quantity=0),
        lambda a: a.search_suppliers("water fountain", min_order_quantity=True),
        lambda a: a.search_suppliers("water fountain", limit=0),
        lambda a: a.search_suppliers("water fountain", limit=True),
    ],
)
def test_supplier_adapter_rejects_invalid_params_without_requests(call) -> None:
    """非法产品名、平台、价格区间或数量在发请求前抛 ValueError。"""
    adapter, recorder = _adapter(_robots_handler(_page_handler(HTML_1688)))

    with pytest.raises(ValueError):
        call(adapter)

    assert recorder.requests == []


@pytest.mark.live
def test_supplier_adapter_live_public_search() -> None:
    """真实 1688 公开搜索页连通性测试（live，默认跳过，需显式运行）。"""
    policy = CrawlerPolicy(
        timeout_seconds=10.0,
        max_retries=1,
        min_delay_seconds=1.0,
        max_delay_seconds=2.0,
    )
    http = ComplianceHttpClient(policy)
    try:
        adapter = SupplierSearchAdapter(http)
        result = adapter.search_suppliers(
            "宠物饮水机", SupplierPlatform.ALIBABA_1688, limit=3
        )
    finally:
        http.close()

    assert result.product_name == "宠物饮水机"
    assert result.source_name.startswith("1688 供应商搜索页")
    assert isinstance(result.available, bool)
    assert result.fetched_at.tzinfo == UTC
    assert isinstance(result.message, str)
