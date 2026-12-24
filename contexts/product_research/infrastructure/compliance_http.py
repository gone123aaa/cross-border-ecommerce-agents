"""合规优先的 HTTP 抓取客户端。

策略：
- 低频抓取：每次请求前在 [min_delay, max_delay] 内随机延迟；
- 遵守 robots.txt（按站点缓存；404/410 视为允许，401/403/429/5xx/网络错误保守拒绝）；
- 超时、瞬态状态码（408/500/502/504 等其他非 503 的 5xx）与网络异常按 max_retries 有限重试；
- 403/429/503 与疑似验证码/Robot Check 页面立即停止，绝不重试、不绕过；
- 抓取失败抛出 CrawlerError 子类，由上层适配器转换为空结构 + Low + 说明。
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

ROBOTS_AGENT_TOKEN = "CrossBorderResearchBot"
DEFAULT_USER_AGENT = "CrossBorderResearchBot/1.0 (low-frequency product research crawler)"
DEFAULT_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
DEFAULT_ACCEPT_LANGUAGE = "en-US,en;q=0.9"

BLOCKED_STATUS_CODES = frozenset({403, 429, 503})
BLOCK_PAGE_MARKERS = (
    "captcha",
    "robot check",
    "enter the characters you see below",
)


@dataclass(frozen=True)
class CrawlerPolicy:
    """爬虫合规与超时策略（来自配置，测试可显式构造）。"""

    timeout_seconds: float = 10.0
    max_retries: int = 2
    min_delay_seconds: float = 1.0
    max_delay_seconds: float = 3.0

    def __post_init__(self) -> None:
        if self.timeout_seconds <= 0:
            raise ValueError("爬虫超时时间必须大于 0")
        if self.max_retries < 0:
            raise ValueError("爬虫最大重试次数不能为负数")
        if self.min_delay_seconds < 0 or self.max_delay_seconds < 0:
            raise ValueError("爬虫请求延迟不能为负数")
        if self.min_delay_seconds > self.max_delay_seconds:
            raise ValueError("爬虫最小延迟不能大于最大延迟")


class CrawlerError(RuntimeError):
    """爬虫错误基类。"""


class CrawlerBlockedError(CrawlerError):
    """被 robots.txt、访问控制、限流或验证码阻断（不重试、不绕过）。"""


class CrawlerFetchError(CrawlerError):
    """网络异常、超时或非成功状态码导致抓取失败（重试后仍失败）。"""


def is_block_page(html: str) -> bool:
    """判断页面是否为疑似验证码/Robot Check 拦截页。"""
    lowered = html.lower()
    return any(marker in lowered for marker in BLOCK_PAGE_MARKERS)


class ComplianceHttpClient:
    """带限速、robots 检查与有限重试的 HTTP 客户端。

    参数:
        policy: 爬虫策略；默认 CrawlerPolicy()。
        transport: 可注入的 httpx 传输层（测试用 MockTransport）。
        sleep: 延迟函数（测试可注入假睡眠）。
        rng: 随机数源（测试可注入固定种子）。
        user_agent: 请求 User-Agent，默认标识抓取机器人。
        respect_robots: 是否检查 robots.txt，默认 True。
        follow_redirects: 是否跟随重定向，默认 True。
    """

    def __init__(
        self,
        policy: CrawlerPolicy | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
        user_agent: str = DEFAULT_USER_AGENT,
        respect_robots: bool = True,
        follow_redirects: bool = True,
    ) -> None:
        self._policy = policy or CrawlerPolicy()
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._respect_robots = respect_robots
        # 按 origin 缓存 robots 解析器；None 表示允许全部（404/410 或其他 4xx）
        self._robots_cache: dict[str, RobotFileParser | None] = {}
        self._client = httpx.Client(
            timeout=self._policy.timeout_seconds,
            transport=transport,
            follow_redirects=follow_redirects,
            headers={
                "User-Agent": user_agent,
                "Accept": DEFAULT_ACCEPT,
                "Accept-Language": DEFAULT_ACCEPT_LANGUAGE,
            },
        )

    def __enter__(self) -> ComplianceHttpClient:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> None:
        """关闭底层 HTTP 客户端。"""
        self._client.close()

    def fetch_text(self, url: str) -> str:
        """合规获取页面文本。

        Args:
            url: 目标页面地址。

        Returns:
            页面 HTML 文本。

        Raises:
            CrawlerBlockedError: robots 禁止、403/429/503 或验证码页。
            CrawlerFetchError: 网络异常、超时或非成功状态码重试后仍失败。
        """
        if self._respect_robots:
            self._ensure_robots_allowed(url)

        total_attempts = 1 + self._policy.max_retries
        last_error = ""
        for attempt in range(total_attempts):
            self._delay()
            try:
                response = self._client.get(url)
            except httpx.TimeoutException as exc:
                last_error = f"请求超时（{type(exc).__name__}）"
            except httpx.RequestError as exc:
                last_error = f"网络请求失败（{type(exc).__name__}）"
            else:
                status = response.status_code
                if status == 200:
                    text = response.text
                    if is_block_page(text):
                        raise CrawlerBlockedError("页面疑似验证码/Robot Check，未尝试绕过")
                    return text
                if status in BLOCKED_STATUS_CODES:
                    raise CrawlerBlockedError(f"HTTP {status}，未尝试绕过")
                reason = response.reason_phrase or ""
                status_text = f"HTTP {status} {reason}".strip()
                if self._is_retryable_status(status):
                    last_error = status_text
                else:
                    raise CrawlerFetchError(status_text)

            if attempt + 1 >= total_attempts:
                raise CrawlerFetchError(
                    f"{last_error}（已重试 {self._policy.max_retries} 次）"
                )
        raise CrawlerFetchError(last_error)  # pragma: no cover

    def _delay(self) -> None:
        """请求前随机延迟，降低抓取频率。"""
        min_delay = self._policy.min_delay_seconds
        max_delay = self._policy.max_delay_seconds
        if max_delay <= 0 and min_delay <= 0:
            return
        self._sleep(self._rng.uniform(min_delay, max_delay))

    @staticmethod
    def _is_retryable_status(status: int) -> bool:
        """仅 408 与除 503 外的 5xx 视为可重试瞬态状态。"""
        if status == 408:
            return True
        return 500 <= status < 600 and status != 503

    def _ensure_robots_allowed(self, url: str) -> None:
        """检查 robots.txt 是否允许抓取该 URL。"""
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots_cache:
            self._robots_cache[origin] = self._fetch_robots(origin)
        parser = self._robots_cache[origin]
        if parser is not None and not parser.can_fetch(ROBOTS_AGENT_TOKEN, url):
            path = parts.path or "/"
            raise CrawlerBlockedError(f"robots.txt 禁止抓取路径 {path}，已停止")

    def _fetch_robots(self, origin: str) -> RobotFileParser | None:
        """获取并解析 robots.txt；不可判定时按合规优先返回拒绝。"""
        robots_url = f"{origin}/robots.txt"
        self._delay()
        try:
            response = self._client.get(robots_url)
        except httpx.TimeoutException as exc:
            raise CrawlerBlockedError(
                f"robots.txt 请求超时（{type(exc).__name__}），按合规优先不抓取"
            ) from exc
        except httpx.RequestError as exc:
            raise CrawlerBlockedError(
                f"robots.txt 获取失败（{type(exc).__name__}），按合规优先不抓取"
            ) from exc

        status = response.status_code
        if status == 200:
            parser = RobotFileParser()
            parser.parse(response.text.splitlines())
            return parser
        if status in (404, 410):
            return None
        if status in (401, 403, 429) or status >= 500:
            raise CrawlerBlockedError(
                f"robots.txt 不可用（HTTP {status}），按合规优先不抓取"
            )
        # 其他 4xx 视为未提供 robots 规则
        return None
