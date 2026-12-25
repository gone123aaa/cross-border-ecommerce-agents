"""1688 无头浏览器渲染器离线测试（假 playwright，不启动浏览器、不触网）。"""

from __future__ import annotations

import pytest

from contexts.product_research.infrastructure import supplier_renderer
from contexts.product_research.infrastructure.amazon_review_renderer import (
    AmazonReviewPageRenderer,
)
from contexts.product_research.infrastructure.supplier_renderer import (
    PlaywrightSupplierRenderer,
    SupplierRenderError,
)


class _Recorder:
    """记录假 playwright 的调用参数与顺序。"""

    def __init__(self) -> None:
        self.launch_kwargs: list[dict] = []
        self.context_kwargs: list[dict] = []
        self.cookies: list[dict] = []
        self.goto_calls: list[dict] = []
        self.wait_calls: list[dict] = []
        self.closed = 0
        self.exited = 0
        self.new_page_calls = 0


class _FakePage:
    def __init__(
        self,
        recorder: _Recorder,
        html: str,
        *,
        goto_error: Exception | None = None,
        wait_error: Exception | None = None,
    ) -> None:
        self._recorder = recorder
        self._html = html
        self._goto_error = goto_error
        self._wait_error = wait_error

    def goto(self, url: str, **kwargs) -> None:
        self._recorder.goto_calls.append({"url": url, **kwargs})
        if self._goto_error is not None:
            raise self._goto_error

    def wait_for_selector(self, selector: str, **kwargs) -> None:
        self._recorder.wait_calls.append({"selector": selector, **kwargs})
        if self._wait_error is not None:
            raise self._wait_error

    def content(self) -> str:
        return self._html


class _FakeContext:
    def __init__(self, recorder: _Recorder, page: _FakePage) -> None:
        self._recorder = recorder
        self._page = page

    def add_cookies(self, cookies: list[dict]) -> None:
        self._recorder.cookies.extend(cookies)

    def new_page(self) -> _FakePage:
        self._recorder.new_page_calls += 1
        return self._page


class _FakeBrowser:
    def __init__(self, recorder: _Recorder, context: _FakeContext) -> None:
        self._recorder = recorder
        self._context = context

    def new_context(self, **kwargs) -> _FakeContext:
        self._recorder.context_kwargs.append(kwargs)
        return self._context

    def close(self) -> None:
        self._recorder.closed += 1


class _FakeChromium:
    def __init__(self, recorder: _Recorder, browser: _FakeBrowser) -> None:
        self._recorder = recorder
        self._browser = browser

    def launch(self, **kwargs) -> _FakeBrowser:
        self._recorder.launch_kwargs.append(kwargs)
        return self._browser


class _FakePlaywright:
    def __init__(self, chromium: _FakeChromium) -> None:
        self.chromium = chromium


class _FakeSyncPlaywright:
    """模拟 sync_playwright() 上下文管理器。"""

    def __init__(self, recorder: _Recorder, page: _FakePage) -> None:
        self._recorder = recorder
        self._page = page

    def __call__(self) -> _FakeSyncPlaywright:
        return self

    def __enter__(self) -> _FakePlaywright:
        context = _FakeContext(self._recorder, self._page)
        browser = _FakeBrowser(self._recorder, context)
        chromium = _FakeChromium(self._recorder, browser)
        return _FakePlaywright(chromium)

    def __exit__(self, exc_type, exc, tb) -> None:
        self._recorder.exited += 1


def _install_fake(
    monkeypatch,
    *,
    html: str = "<html><body>rendered</body></html>",
    goto_error: Exception | None = None,
    wait_error: Exception | None = None,
) -> _Recorder:
    """替换 playwright 延迟加载入口，返回调用记录器。"""
    recorder = _Recorder()
    page = _FakePage(
        recorder, html, goto_error=goto_error, wait_error=wait_error
    )
    fake = _FakeSyncPlaywright(recorder, page)
    monkeypatch.setattr(supplier_renderer, "_load_sync_playwright", lambda: fake)
    return recorder


def _clock(values: list[float]):
    """按顺序返回预设时间点的假时钟。"""
    iterator = iter(values)
    return lambda: next(iterator)


def test_render_launches_system_edge_injects_cookie_and_returns_html(monkeypatch):
    """单次渲染：启动系统 Edge（msedge）、注入 1688 Cookie、导航并等待卡片选择器。"""
    recorder = _install_fake(
        monkeypatch, html="<html><body><div data-offer-grid-cell='true'></div></body></html>"
    )
    renderer = PlaywrightSupplierRenderer(
        cookie="cookie2=abc123; sgcookie=xyz==; malformed; =noname",
        timeout_seconds=12.5,
        min_interval_seconds=60,
    )

    html = renderer.render(
        "https://s.1688.com/selloffer/offer_search.htm?keywords=x",
        wait_selector='[data-offer-grid-cell="true"]',
    )

    assert html == (
        "<html><body><div data-offer-grid-cell='true'></div></body></html>"
    )
    assert len(recorder.launch_kwargs) == 1
    assert recorder.launch_kwargs[0]["channel"] == "msedge"
    assert recorder.launch_kwargs[0]["headless"] is True
    assert recorder.context_kwargs[0]["locale"] == "zh-CN"
    assert "Mozilla/5.0" in recorder.context_kwargs[0]["user_agent"]
    assert recorder.cookies == [
        {"name": "cookie2", "value": "abc123", "domain": ".1688.com", "path": "/"},
        {"name": "sgcookie", "value": "xyz==", "domain": ".1688.com", "path": "/"},
    ]
    assert recorder.goto_calls == [
        {
            "url": "https://s.1688.com/selloffer/offer_search.htm?keywords=x",
            "wait_until": "domcontentloaded",
            "timeout": 12500,
        }
    ]
    assert recorder.wait_calls == [
        {"selector": '[data-offer-grid-cell="true"]', "timeout": 12500}
    ]
    assert recorder.closed == 1
    assert recorder.exited == 1


def test_render_without_cookie_fails_fast_without_launching(monkeypatch):
    """未配置 Cookie 时直接抛明确错误，不启动浏览器、不发起任何请求。"""
    recorder = _install_fake(monkeypatch)
    renderer = PlaywrightSupplierRenderer(cookie="  ; ; ")

    with pytest.raises(SupplierRenderError) as excinfo:
        renderer.render("https://s.1688.com/x")

    assert "Cookie" in str(excinfo.value)
    assert recorder.launch_kwargs == []
    assert recorder.exited == 0


def test_render_blocks_rapid_second_call_within_min_interval(monkeypatch):
    """同一实例两次渲染间隔小于最小间隔时拒绝第二次，且不启动浏览器。"""
    recorder = _install_fake(monkeypatch)
    renderer = PlaywrightSupplierRenderer(
        cookie="a=1",
        min_interval_seconds=60,
        now=_clock([100.0, 130.0, 161.0]),
    )

    assert renderer.render("https://s.1688.com/1") == (
        "<html><body>rendered</body></html>"
    )
    with pytest.raises(SupplierRenderError) as excinfo:
        renderer.render("https://s.1688.com/2")

    assert "频繁" in str(excinfo.value)
    assert len(recorder.launch_kwargs) == 1

    # 超过最小间隔后允许再次渲染
    assert renderer.render("https://s.1688.com/3") == (
        "<html><body>rendered</body></html>"
    )
    assert len(recorder.launch_kwargs) == 2


def test_render_with_zero_interval_allows_consecutive_calls(monkeypatch):
    """最小间隔为 0 时连续渲染不受限制（配置显式放开）。"""
    recorder = _install_fake(monkeypatch)
    renderer = PlaywrightSupplierRenderer(
        cookie="a=1", min_interval_seconds=0, now=lambda: 1.0
    )

    renderer.render("https://s.1688.com/1")
    renderer.render("https://s.1688.com/2")

    assert len(recorder.launch_kwargs) == 2


def test_render_wraps_errors_and_redacts_cookie_values(monkeypatch):
    """渲染异常转换为 SupplierRenderError：消息不泄露 Cookie 值，且关闭浏览器。"""
    secret = "super-secret-cookie-value"
    recorder = _install_fake(
        monkeypatch, goto_error=RuntimeError(f"page crashed with {secret}")
    )
    renderer = PlaywrightSupplierRenderer(cookie=f"sgcookie={secret}")

    with pytest.raises(SupplierRenderError) as excinfo:
        renderer.render("https://s.1688.com/1")

    message = str(excinfo.value)
    assert "渲染失败" in message
    assert secret not in message
    assert "RuntimeError" in message
    assert recorder.closed == 1
    assert recorder.exited == 1


def test_render_closes_browser_when_wait_selector_fails(monkeypatch):
    """等待卡片选择器超时等异常也会关闭浏览器并抛出脱敏错误。"""
    recorder = _install_fake(
        monkeypatch, wait_error=TimeoutError("waiting for selector failed")
    )
    renderer = PlaywrightSupplierRenderer(cookie="a=1")

    with pytest.raises(SupplierRenderError) as excinfo:
        renderer.render("https://s.1688.com/1", wait_selector="[data-x]")

    assert "渲染失败" in str(excinfo.value)
    assert recorder.closed == 1
    assert recorder.exited == 1


def test_render_without_wait_selector_skips_wait(monkeypatch):
    """未指定等待选择器时不调用 wait_for_selector。"""
    recorder = _install_fake(monkeypatch)
    renderer = PlaywrightSupplierRenderer(cookie="a=1")

    renderer.render("https://s.1688.com/1")

    assert recorder.wait_calls == []
    assert recorder.closed == 1


@pytest.mark.parametrize(
    "kwargs",
    [
        {"timeout_seconds": 0},
        {"timeout_seconds": -5},
        {"min_interval_seconds": -1},
    ],
)
def test_renderer_rejects_invalid_timing_params(kwargs):
    """超时必须为正数、最小间隔不得为负数。"""
    with pytest.raises(ValueError):
        PlaywrightSupplierRenderer(cookie="a=1", **kwargs)


def test_amazon_renderer_uses_amazon_cookie_domain_and_selector(monkeypatch):
    """Amazon 评论渲染器把 Cookie 注入 .amazon.com 并等待评论卡片选择器。"""
    recorder = _install_fake(
        monkeypatch, html="<html><body><div data-hook='review'></div></body></html>"
    )
    renderer = AmazonReviewPageRenderer(cookie="session-id=abc; x-main=xyz==")

    html = renderer.render(
        "https://www.amazon.com/product-reviews/B001",
        wait_selector='[data-hook="review"]',
    )

    assert "data-hook" in html
    assert recorder.cookies == [
        {"name": "session-id", "value": "abc", "domain": ".amazon.com", "path": "/"},
        {"name": "x-main", "value": "xyz==", "domain": ".amazon.com", "path": "/"},
    ]
    assert recorder.goto_calls[0]["url"] == "https://www.amazon.com/product-reviews/B001"
    assert recorder.wait_calls == [
        {"selector": '[data-hook="review"]', "timeout": 60000}
    ]
    assert recorder.closed == 1


def test_amazon_renderer_without_cookie_fails_with_amazon_env_hint(monkeypatch):
    """未配置 Amazon 评论 Cookie 时明确提示 AMAZON_REVIEW_COOKIE 且不启动浏览器。"""
    recorder = _install_fake(monkeypatch)
    renderer = AmazonReviewPageRenderer(cookie="")

    with pytest.raises(SupplierRenderError) as excinfo:
        renderer.render("https://www.amazon.com/product-reviews/B001")

    assert "AMAZON_REVIEW_COOKIE" in str(excinfo.value)
    assert recorder.launch_kwargs == []


def test_renderer_passes_optional_browser_proxy_to_edge(monkeypatch):
    """配置浏览器代理时通过 Playwright launch proxy 使用代理访问目标站点。"""
    recorder = _install_fake(monkeypatch)
    renderer = PlaywrightSupplierRenderer(
        cookie="a=1", proxy_url="http://127.0.0.1:10808"
    )

    renderer.render("https://www.amazon.com/product-reviews/B001")

    assert recorder.launch_kwargs[0]["proxy"] == {"server": "http://127.0.0.1:10808"}


def test_renderer_without_proxy_does_not_set_launch_proxy(monkeypatch):
    """未配置浏览器代理时 launch 不附加 proxy 参数。"""
    recorder = _install_fake(monkeypatch)
    renderer = PlaywrightSupplierRenderer(cookie="a=1")

    renderer.render("https://www.amazon.com/product-reviews/B001")

    assert "proxy" not in recorder.launch_kwargs[0]
