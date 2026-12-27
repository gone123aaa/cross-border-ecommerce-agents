"""应用内补货定时扫描调度器单元测试：假时钟与假服务，不触网、不依赖 .env。"""

from __future__ import annotations

from datetime import UTC, date, datetime

from contexts.supply_chain.application.scan_scheduler import ReplenishmentScanScheduler
from contexts.supply_chain.domain.models import ReplenishmentScanSchedule


class _FakeClock:
    """可手动推进的假时钟（UTC aware）。"""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def test_scheduler_triggers_once_at_due_time_and_respects_pause() -> None:
    """未到点不触发；到点触发一次并推到次日；暂停后不触发。"""
    schedule = ReplenishmentScanSchedule(enabled=False)
    calls: list[str] = []
    clock = _FakeClock(datetime(2026, 12, 26, 23, 59, tzinfo=UTC))  # 上海 07:59
    scheduler = ReplenishmentScanScheduler(
        load_schedule=lambda: schedule,
        run_due=lambda: calls.append("run"),
        timezone="Asia/Shanghai",
        clock=clock,
        poll_seconds=5,
    )

    scheduler.run_once()
    assert calls == []

    schedule = ReplenishmentScanSchedule(
        enabled=True, daily_time="08:00", as_of=date(2026, 11, 19)
    )
    wait_seconds = scheduler.run_once()
    assert calls == []
    assert 0 < wait_seconds <= 5

    clock.now = datetime(2026, 12, 27, 0, 0, tzinfo=UTC)  # 上海 08:00 到点
    scheduler.run_once()
    assert calls == ["run"]
    scheduler.run_once()
    assert calls == ["run"]

    clock.now = datetime(2026, 12, 28, 0, 0, tzinfo=UTC)  # 次日 08:00
    scheduler.run_once()
    assert calls == ["run", "run"]

    schedule = ReplenishmentScanSchedule(enabled=False, daily_time="08:00")
    clock.now = datetime(2026, 12, 29, 0, 0, tzinfo=UTC)
    scheduler.run_once()
    assert calls == ["run", "run"]


def test_scheduler_recomputes_on_schedule_change_and_survives_errors() -> None:
    """修改执行时间后从当前时间重算下次触发；触发或读取失败不会让调度循环崩溃。"""
    schedule = ReplenishmentScanSchedule(enabled=True, daily_time="08:00")
    calls: list[str] = []
    clock = _FakeClock(datetime(2026, 12, 26, 23, 59, tzinfo=UTC))  # 上海 07:59

    def _failing_trigger() -> None:
        calls.append("boom")
        raise RuntimeError("scan failed")

    scheduler = ReplenishmentScanScheduler(
        load_schedule=lambda: schedule,
        run_due=_failing_trigger,
        timezone="Asia/Shanghai",
        clock=clock,
        poll_seconds=5,
    )
    scheduler.run_once()
    assert calls == []
    clock.now = datetime(2026, 12, 27, 0, 0, tzinfo=UTC)  # 上海 08:00 到点
    scheduler.run_once()
    assert calls == ["boom"]

    schedule = ReplenishmentScanSchedule(enabled=True, daily_time="09:30")
    clock.now = datetime(2026, 12, 27, 1, 31, tzinfo=UTC)  # 上海 09:31，已过 09:30
    scheduler.run_once()
    assert calls == ["boom"]

    def _broken_load() -> ReplenishmentScanSchedule:
        raise RuntimeError("db down")

    broken = ReplenishmentScanScheduler(
        load_schedule=_broken_load,
        run_due=lambda: None,
        clock=clock,
        poll_seconds=5,
    )
    assert broken.run_once() > 0


def test_scheduler_start_and_stop_background_thread() -> None:
    """后台线程可启动与停止（使用短轮询间隔，不触网）。"""
    schedule = ReplenishmentScanSchedule(enabled=False)
    scheduler = ReplenishmentScanScheduler(
        load_schedule=lambda: schedule,
        run_due=lambda: None,
        poll_seconds=0.05,
    )
    scheduler.start()
    assert scheduler.is_running is True
    scheduler.stop(timeout=2)
    assert scheduler.is_running is False
