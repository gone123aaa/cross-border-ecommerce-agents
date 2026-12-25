"""合规优先的 HTTP 抓取客户端。

策略：
- 低频抓取：每次请求前在 [min_delay, max_delay] 内随机延迟；
- 遵守 robots.txt（按站点缓存；404/410 视为允许，401/403/429/5xx/网络错误保守拒绝）；
- 超时、瞬态状态码（408/500/502/504 等其他非 503 的 5xx）与网络异常按 max_retries 有限重试；
- 默认 403/429/503 与疑似验证码/Robot Check 页面立即停止，绝不重试、不绕过；
  开启 policy.retry_blocked_status 后仅对 429/503 做有限重试，403 与验证码页仍立即阻断；
- 可选浏览器请求头（browser_headers=True）与诊断字段（last_status 等），默认保持原行为；
- 抓取失败抛出 CrawlerError 子类，由上层适配器转换为空结构 + Low + 说明。
"""

from __future__ import annotations

import random
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

ROBOTS_AGENT_TOKEN = "CrossBorderResearchBot"
DEFAULT_USER_AGENT = "CrossBorderResearchBot/1.0 (low-frequency product research crawler)"
DEFAULT_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
DEFAULT_ACCEPT_LANGUAGE = "en-US,en;q=0.9"

# 浏览器请求头常量：与参考脚本 amazon_crawler_app.py 保持一致
BROWSER_USER_AGENTS = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
)
BROWSER_ACCEPT = "text/html,application/json,*/*"
BROWSER_ACCEPT_ENCODING = "gzip, deflate"

BLOCKED_STATUS_CODES = frozenset({403, 429, 503})
# 开启 retry_blocked_status 后允许有限重试的阻断状态（403 与验证码页永不重试）
RETRYABLE_BLOCKED_STATUS_CODES = frozenset({429, 503})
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
    retry_blocked_status: bool = False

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
        user_agent: 请求 User-Agent；为 None 时默认标识抓取机器人，
            browser_headers=True 时改为从 BROWSER_USER_AGENTS 随机选一个并在实例内固定。
        browser_headers: 是否使用浏览器风格请求头，默认 False（保持原请求头不变）。
        respect_robots: 是否检查 robots.txt，默认 True。
        follow_redirects: 是否跟随重定向，默认 True。
        proxy_url: 可选代理 URL（如 http://user:pass@host:port）；为空/None 时不启用代理。
    """

    def __init__(
        self,
        policy: CrawlerPolicy | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
        user_agent: str | None = None,
        browser_headers: bool = False,
        respect_robots: bool = True,
        follow_redirects: bool = True,
        proxy_url: str | None = None,
    ) -> None:
        self._policy = policy or CrawlerPolicy()
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._respect_robots = respect_robots
        # 诊断信息：最近一次 fetch_text 的状态码、字节数、最终 URL、错误与请求次数
        self.last_status: int | None = None
        self.last_response_bytes = 0
        self.last_final_url = ""
        self.last_error = ""
        self.request_attempts = 0
        # 解析请求头：browser_headers=True 时每个客户端实例固定一个浏览器 UA
        if user_agent is None:
            if browser_headers:
                user_agent = self._rng.choice(BROWSER_USER_AGENTS)
            else:
                user_agent = DEFAULT_USER_AGENT
        if browser_headers:
            headers = {
                "User-Agent": user_agent,
                "Accept": BROWSER_ACCEPT,
                "Accept-Language": DEFAULT_ACCEPT_LANGUAGE,
                "Accept-Encoding": BROWSER_ACCEPT_ENCODING,
            }
        else:
            headers = {
                "User-Agent": user_agent,
                "Accept": DEFAULT_ACCEPT,
                "Accept-Language": DEFAULT_ACCEPT_LANGUAGE,
            }
        # 按 origin 缓存 robots 解析器；None 表示允许全部（404/410 或其他 4xx）
        self._robots_cache: dict[str, RobotFileParser | None] = {}
        # 仅允许非空白字符串启用代理；代理凭据只在 httpx 客户端内部使用，不写入日志
        proxy = proxy_url.strip() if isinstance(proxy_url, str) else ""
        self._client = httpx.Client(
            timeout=self._policy.timeout_seconds,
            transport=transport,
            follow_redirects=follow_redirects,
            headers=headers,
            proxy=proxy or None,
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
            CrawlerBlockedError: robots 禁止、403、验证码页，或开启阻断重试后 429/503 耗尽。
            CrawlerFetchError: 网络异常、超时或非成功状态码重试后仍失败。
        """
        # 每次调用重置诊断信息，避免残留上一次抓取状态
        self.last_status = None
        self.last_response_bytes = 0
        self.last_final_url = ""
        self.last_error = ""
        self.request_attempts = 0
        if self._respect_robots:
            self._ensure_robots_allowed(url)

        total_attempts = 1 + self._policy.max_retries
        last_error = ""
        blocked_retry_exhausted = False
        for attempt in range(total_attempts):
            self._delay()
            self.request_attempts += 1
            blocked_retry_exhausted = False
            try:
                response = self._client.get(url)
            except httpx.TimeoutException as exc:
                last_error = f"请求超时（{type(exc).__name__}）"
                self.last_error = last_error
            except httpx.RequestError as exc:
                last_error = f"网络请求失败（{type(exc).__name__}）"
                self.last_error = last_error
            else:
                status = response.status_code
                self.last_status = status
                self.last_response_bytes = len(response.content)
                self.last_final_url = str(response.url)
                if status == 200:
                    text = response.text
                    if is_block_page(text):
                        message = "页面疑似验证码/Robot Check，未尝试绕过"
                        self.last_error = message
                        raise CrawlerBlockedError(message)
                    self.last_error = ""
                    return text
                # 非 200 响应提取正文摘要，供错误诊断使用
                summary = self._summarize_body(response.text)
                reason = response.reason_phrase or ""
                status_text = f"HTTP {status} {reason}".strip()
                if status in BLOCKED_STATUS_CODES:
                    can_retry = (
                        self._policy.retry_blocked_status
                        and status in RETRYABLE_BLOCKED_STATUS_CODES
                    )
                    if not can_retry:
                        message = self._with_summary(
                            f"HTTP {status}，未尝试绕过", summary
                        )
                        self.last_error = message
                        raise CrawlerBlockedError(message)
                    last_error = self._with_summary(status_text, summary)
                    self.last_error = last_error
                    blocked_retry_exhausted = True
                elif self._is_retryable_status(status):
                    last_error = self._with_summary(status_text, summary)
                    self.last_error = last_error
                else:
                    message = self._with_summary(status_text, summary)
                    self.last_error = message
                    raise CrawlerFetchError(message)

            if attempt + 1 >= total_attempts:
                if blocked_retry_exhausted:
                    message = (
                        f"{last_error}（已重试 {self._policy.max_retries} 次），未尝试绕过"
                    )
                    self.last_error = message
                    raise CrawlerBlockedError(message)
                message = f"{last_error}（已重试 {self._policy.max_retries} 次）"
                self.last_error = message
                raise CrawlerFetchError(message)
        raise CrawlerFetchError(last_error)  # pragma: no cover

    @staticmethod
    def _summarize_body(text: str) -> str:
        """提取非 200 响应正文摘要：去标签、压缩空白并截断到 220 字符。

        Args:
            text: 响应正文文本。

        Returns:
            压缩后的正文摘要；无可见文本时返回空字符串。
        """
        extracted = BeautifulSoup(text[:12000], "html.parser").get_text(
            " ", strip=True
        )
        return re.sub(r"\s+", " ", extracted)[:220]

    @staticmethod
    def _with_summary(message: str, summary: str) -> str:
        """在错误消息后附加响应摘要；摘要为空时原样返回。

        Args:
            message: 基础错误消息。
            summary: 响应正文摘要。

        Returns:
            带摘要的错误消息。
        """
        if not summary:
            return message
        return f"{message}；响应摘要：{summary}"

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
