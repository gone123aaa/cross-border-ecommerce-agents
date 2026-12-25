"""Amazon 评论页无头浏览器渲染器（方案 1，仅在配置登录 Cookie 时启用）。

复用通用 Playwright 渲染器：驱动系统 Edge（channel="msedge"）、注入 .amazon.com Cookie、
单次导航并等待评论卡片选择器、不重试、最小间隔限流、错误信息脱敏。
不配置 Cookie 时保持现有 HTTP 路径不变；不涉及真实外部调用（由测试注入假 playwright）。
"""

from __future__ import annotations

from collections.abc import Callable

from contexts.product_research.infrastructure.supplier_renderer import (
    PlaywrightSupplierRenderer,
)

# Amazon 评论页 Cookie 注入域、提示环境变量与推荐的最小渲染间隔（秒）
_AMAZON_COOKIE_DOMAIN = ".amazon.com"
_AMAZON_COOKIE_ENV = "AMAZON_REVIEW_COOKIE"
_AMAZON_SERVICE_LABEL = "Amazon 评论页"
# 评论步骤可能连续读取多个 ASIN；页面渲染本身需数秒，间隔设 5 秒兼顾频率与可用性
_DEFAULT_MIN_INTERVAL_SECONDS = 5.0


class AmazonReviewPageRenderer(PlaywrightSupplierRenderer):
    """Amazon 评论页渲染器：复用通用 Playwright 渲染器并固定 Amazon 站点参数。"""

    def __init__(
        self,
        *,
        cookie: str = "",
        timeout_seconds: float = 60.0,
        min_interval_seconds: float = _DEFAULT_MIN_INTERVAL_SECONDS,
        now: Callable[[], float] | None = None,
        proxy_url: str | None = None,
    ) -> None:
        """初始化 Amazon 评论页渲染器（不启动浏览器、不导入 playwright）。

        Args:
            cookie: Amazon 登录 Cookie 请求头字符串；为空时渲染直接失败。
            timeout_seconds: 单次页面导航/等待超时（秒），必须为正数。
            min_interval_seconds: 两次渲染之间的最小间隔（秒），不得为负数。
            now: 单调时钟函数，默认 time.monotonic（测试可注入）。
            proxy_url: 可选浏览器代理 URL（如本机代理 127.0.0.1:10808）。

        Raises:
            ValueError: 超时非正数或最小间隔为负数。
        """
        super().__init__(
            cookie=cookie,
            timeout_seconds=timeout_seconds,
            min_interval_seconds=min_interval_seconds,
            now=now,
            cookie_domain=_AMAZON_COOKIE_DOMAIN,
            service_label=_AMAZON_SERVICE_LABEL,
            cookie_env_name=_AMAZON_COOKIE_ENV,
            proxy_url=proxy_url,
        )
