"""1688 搜索页无头浏览器渲染器（方案 A，由配置开关控制，默认不启用）。

仅用于需要前端 JS 渲染的 1688 搜索页：驱动系统已安装的 Microsoft Edge
（playwright channel="msedge"）单次加载页面并返回渲染后的 HTML。不重试、不翻页、
不绕过登录或风控验证；同一实例两次渲染之间保留最小间隔，降低触发风控/封号风险。
playwright 在首次渲染时才延迟导入，关闭开关时不影响应用启动。
Cookie 仅从配置读取，错误信息不回显 Cookie 值。
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from typing import Protocol

from contexts.product_research.infrastructure.compliance_http import (
    BROWSER_USER_AGENTS,
)

# 1688 登录 Cookie 注入域与默认浏览器配置
_COOKIE_DOMAIN = ".1688.com"
_DEFAULT_LOCALE = "zh-CN"
_VIEWPORT = {"width": 1440, "height": 900}


class SupplierRenderError(RuntimeError):
    """供应商页面浏览器渲染失败（消息已脱敏，不含 Cookie 值）。"""


class SupplierPageRenderer(Protocol):
    """供应商搜索页渲染器协议（测试可注入假实现）。"""

    def render(self, url: str, *, wait_selector: str | None = None) -> str:
        """渲染给定 URL 并返回页面 HTML。"""
        ...


def _parse_cookie_string(raw: str) -> list[dict[str, str]]:
    """把 Cookie 请求头字符串解析为 Playwright Cookie 列表（忽略非法片段）。"""
    cookies: list[dict[str, str]] = []
    for part in (raw or "").split(";"):
        segment = part.strip()
        if not segment or "=" not in segment:
            continue
        name, value = segment.split("=", 1)
        name = name.strip()
        value = value.strip()
        if not name:
            continue
        cookies.append(
            {
                "name": name,
                "value": value,
                "domain": _COOKIE_DOMAIN,
                "path": "/",
            }
        )
    return cookies


def _load_sync_playwright():
    """延迟导入 playwright 的 sync_playwright 入口（测试可替换此函数）。"""
    from playwright.sync_api import sync_playwright

    return sync_playwright


class PlaywrightSupplierRenderer:
    """基于 playwright + 系统 Edge 的单次页面渲染器。"""

    def __init__(
        self,
        *,
        cookie: str = "",
        timeout_seconds: float = 30.0,
        min_interval_seconds: float = 60.0,
        now: Callable[[], float] | None = None,
        browser_channel: str = "msedge",
        user_agent: str = BROWSER_USER_AGENTS[0],
        headless: bool = True,
    ) -> None:
        """初始化渲染器（不启动浏览器、不导入 playwright）。

        Args:
            cookie: 1688 登录 Cookie 请求头字符串；为空时渲染直接失败。
            timeout_seconds: 单次页面导航/等待超时（秒），必须为正数。
            min_interval_seconds: 两次渲染之间的最小间隔（秒），不得为负数。
            now: 单调时钟函数，默认 time.monotonic（测试可注入）。
            browser_channel: 浏览器通道，默认使用系统 Edge（msedge）。
            user_agent: 浏览器 User-Agent，默认复用爬虫层浏览器 UA。
            headless: 是否无头运行，默认 True。

        Raises:
            ValueError: 超时非正数或最小间隔为负数。
        """
        if timeout_seconds <= 0:
            raise ValueError("渲染超时必须是正数")
        if min_interval_seconds < 0:
            raise ValueError("渲染最小间隔不能为负数")
        self._cookie = (cookie or "").strip()
        self._cookies = _parse_cookie_string(self._cookie)
        # 仅保存非空 Cookie 值用于错误信息脱敏
        self._secret_values = [c["value"] for c in self._cookies if c["value"]]
        self._timeout_seconds = float(timeout_seconds)
        self._min_interval_seconds = float(min_interval_seconds)
        self._now = now or time.monotonic
        self._browser_channel = browser_channel
        self._user_agent = user_agent
        self._headless = headless
        self._last_render_at: float | None = None

    def render(self, url: str, *, wait_selector: str | None = None) -> str:
        """启动无头 Edge 单次加载 URL；等待选择器出现后返回渲染后的 HTML。

        Args:
            url: 待渲染的页面地址。
            wait_selector: 可选的等待选择器（如商品卡片），等待到元素出现。

        Returns:
            渲染后的页面 HTML 字符串。

        Raises:
            SupplierRenderError: 未配置 Cookie、请求过于频繁或渲染过程失败。
        """
        if not self._cookies:
            raise SupplierRenderError(
                "未配置 1688 登录 Cookie（SUPPLIER_1688_COOKIE），无法渲染 1688 搜索页"
            )
        now = self._now()
        if self._last_render_at is not None and self._min_interval_seconds > 0:
            elapsed = now - self._last_render_at
            if elapsed < self._min_interval_seconds:
                remaining = math.ceil(self._min_interval_seconds - elapsed)
                raise SupplierRenderError(
                    f"1688 页面渲染请求过于频繁，请 {remaining} 秒后再试"
                )
        # 先记录时间：即使本次失败也计入最小间隔，避免失败时被连续重试
        self._last_render_at = now
        timeout_ms = int(self._timeout_seconds * 1000)
        try:
            sync_playwright = _load_sync_playwright()
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    channel=self._browser_channel, headless=self._headless
                )
                try:
                    context = browser.new_context(
                        user_agent=self._user_agent,
                        locale=_DEFAULT_LOCALE,
                        viewport=_VIEWPORT,
                    )
                    context.add_cookies(self._cookies)
                    page = context.new_page()
                    page.goto(
                        url, wait_until="domcontentloaded", timeout=timeout_ms
                    )
                    if wait_selector:
                        page.wait_for_selector(wait_selector, timeout=timeout_ms)
                    return page.content() or ""
                finally:
                    browser.close()
        except Exception as exc:
            detail = self._sanitize(f"{exc.__class__.__name__}: {exc}")
            raise SupplierRenderError(f"1688 页面渲染失败：{detail}") from None

    def _sanitize(self, text: str) -> str:
        """脱敏错误信息：替换 Cookie 值并截断过长内容。"""
        cleaned = text
        for secret in self._secret_values:
            cleaned = cleaned.replace(secret, "***")
        if len(cleaned) > 200:
            cleaned = f"{cleaned[:200]}…"
        return cleaned
