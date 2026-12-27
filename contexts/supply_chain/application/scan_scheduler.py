"""应用内补货定时扫描调度器：随后端生命周期运行的单进程后台线程。

说明：
- 仅支持单进程 uvicorn；多 worker 部署可能重复触发（首期按单进程使用，见文档限制）。
- 每日固定时间触发一次；应用重启后错过的执行不补跑（从当前时间计算下一次执行）。
- 定时扫描配置暂停或已有扫描运行时由服务层跳过，不调用 ERP。
- 使用标准库 threading，不引入新依赖；时钟/调度读取/触发函数均可注入，便于离线测试。
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime

from contexts.supply_chain.domain.models import ReplenishmentScanSchedule
from contexts.supply_chain.domain.rules import compute_next_scan_run

logger = logging.getLogger(__name__)


class ReplenishmentScanScheduler:
    """补货定时扫描后台调度器。"""

    def __init__(
        self,
        *,
        load_schedule: Callable[[], ReplenishmentScanSchedule | None],
        run_due: Callable[[], object],
        timezone: str = "Asia/Shanghai",
        clock: Callable[[], datetime] | None = None,
        poll_seconds: float = 30.0,
    ) -> None:
        """注入配置读取/触发函数、时区与时钟（测试可注入假时钟）。"""
        self._load_schedule = load_schedule
        self._run_due = run_due
        self._timezone = timezone
        self._clock = clock or (lambda: datetime.now(UTC))
        self._poll_seconds = max(0.1, float(poll_seconds))
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._fingerprint: tuple[bool, str, object] | None = None
        self._next_run_at: datetime | None = None

    @property
    def is_running(self) -> bool:
        """返回后台线程是否仍在运行。"""
        thread = self._thread
        return thread is not None and thread.is_alive()

    def start(self) -> None:
        """启动后台守护线程（已运行时不重复启动）。"""
        if self.is_running:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._loop,
            name="replenishment-scan-scheduler",
            daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        """通知后台线程停止并等待其退出。"""
        self._stop_event.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=timeout)
        self._thread = None

    def run_once(self) -> float:
        """执行一次调度检查并返回建议等待秒数（线程循环与离线测试共用）。"""
        now = self._clock()
        wait_seconds = self._poll_seconds
        try:
            schedule = self._load_schedule()
            if schedule is None or not schedule.enabled:
                self._fingerprint = None
                self._next_run_at = None
                return wait_seconds
            fingerprint = (True, schedule.daily_time, schedule.as_of)
            if fingerprint != self._fingerprint or self._next_run_at is None:
                self._fingerprint = fingerprint
                self._next_run_at = compute_next_scan_run(
                    schedule.daily_time, now=now, timezone=self._timezone
                )
            if self._next_run_at is not None and now >= self._next_run_at:
                try:
                    self._run_due()
                except Exception:
                    logger.exception("定时补货扫描执行失败，已跳过本次")
                after = self._clock()
                self._next_run_at = compute_next_scan_run(
                    schedule.daily_time, now=after, timezone=self._timezone
                )
            if self._next_run_at is not None:
                remaining = (self._next_run_at - self._clock()).total_seconds()
                wait_seconds = max(0.1, min(self._poll_seconds, remaining))
        except Exception:
            logger.exception("定时补货扫描调度检查失败，将在下一轮重试")
            self._fingerprint = None
            self._next_run_at = None
        return wait_seconds

    def _loop(self) -> None:
        """后台线程主循环：每轮检查并等待下一次到期或轮询间隔。"""
        while not self._stop_event.is_set():
            wait_seconds = self.run_once()
            if self._stop_event.wait(wait_seconds):
                break
