"""补货定时扫描规则与配置模型单元测试（纯标准库，无 IO）。"""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from contexts.supply_chain.domain.models import ReplenishmentScanSchedule
from contexts.supply_chain.domain.rules import compute_next_scan_run, parse_daily_time


def test_parse_daily_time_accepts_valid_and_rejects_invalid() -> None:
    """HH:MM 严格格式：合法时间返回 (时, 分)，非法格式或超范围抛 ValueError。"""
    assert parse_daily_time("08:00") == (8, 0)
    assert parse_daily_time("00:00") == (0, 0)
    assert parse_daily_time("23:59") == (23, 59)
    assert parse_daily_time(" 09:05 ") == (9, 5)
    for bad in ("", "8:00", "24:00", "08:60", "0800", "08:00:00", "ab:cd", None):
        with pytest.raises(ValueError):
            parse_daily_time(bad)  # type: ignore[arg-type]


def test_compute_next_scan_run_uses_timezone_and_next_day() -> None:
    """下次执行时间按指定时区计算：未到今日时间取今日，已到或已过取次日（返回 UTC）。"""
    tz = "Asia/Shanghai"
    # 上海 07:59（UTC 前一天 23:59）→ 当天 08:00（UTC 00:00）
    now = datetime(2026, 12, 26, 23, 59, tzinfo=UTC)
    assert compute_next_scan_run("08:00", now=now, timezone=tz) == datetime(
        2026, 12, 27, 0, 0, tzinfo=UTC
    )
    # 上海正好 08:00 → 次日 08:00
    now = datetime(2026, 12, 27, 0, 0, tzinfo=UTC)
    assert compute_next_scan_run("08:00", now=now, timezone=tz) == datetime(
        2026, 12, 28, 0, 0, tzinfo=UTC
    )
    # 上海 10:00，已过 09:30 → 次日 09:30
    now = datetime(2026, 12, 27, 2, 0, tzinfo=UTC)
    assert compute_next_scan_run("09:30", now=now, timezone=tz) == datetime(
        2026, 12, 28, 1, 30, tzinfo=UTC
    )
    with pytest.raises(ValueError):
        compute_next_scan_run("08:00", now=now, timezone="Not/AZone")
    with pytest.raises(ValueError):
        compute_next_scan_run("25:00", now=now, timezone=tz)


def test_schedule_model_defaults_and_validation() -> None:
    """定时扫描配置默认暂停、每日 08:00、观察日为空；非法时间拒绝。"""
    schedule = ReplenishmentScanSchedule()
    assert schedule.schedule_id == "default"
    assert schedule.enabled is False
    assert schedule.daily_time == "08:00"
    assert schedule.as_of is None
    assert schedule.updated_by == "system"
    assert schedule.updated_at is None

    with pytest.raises(ValueError):
        ReplenishmentScanSchedule(daily_time="24:00")
    with pytest.raises(ValueError):
        ReplenishmentScanSchedule(schedule_id="  ")

    enabled = ReplenishmentScanSchedule(
        enabled=True,
        daily_time="09:30",
        as_of=date(2026, 11, 19),
        updated_by="planner",
    )
    assert enabled.enabled is True
    assert enabled.daily_time == "09:30"
    assert enabled.as_of == date(2026, 11, 19)
    assert enabled.updated_by == "planner"
