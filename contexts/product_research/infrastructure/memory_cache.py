"""选品调研内存缓存适配器：进程内 TTL 缓存运行结果快照。

只保存调研结果快照（步骤/报告/回答等），不保存爬虫原始页面；
默认 TTL 为 6 小时，过期条目在读取或统计时自动清理。
线程安全由内部锁保证，可在同一进程内的多个请求会话之间共享。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from threading import Lock

from contexts.product_research.domain.models import (
    ResearchCacheEntry,
    ResearchCacheStats,
    ResearchRunRecord,
)
from contexts.product_research.domain.rules import (
    DEFAULT_RESEARCH_CACHE_TTL_HOURS,
    is_cache_expired,
)


def _utc_now() -> datetime:
    """返回当前 UTC 时间。"""
    return datetime.now(UTC)


class MemoryResearchCache:
    """选品调研结果内存缓存：按缓存键读写带 TTL 的运行结果快照。"""

    def __init__(
        self,
        *,
        ttl_hours: float = DEFAULT_RESEARCH_CACHE_TTL_HOURS,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        """初始化内存缓存。

        Args:
            ttl_hours: 缓存有效期（小时），必须大于 0。
            now: 时钟函数（测试注入固定时间）。

        Raises:
            ValueError: TTL 非正数。
        """
        if ttl_hours <= 0:
            raise ValueError("缓存 TTL 必须大于 0")
        self._ttl_hours = float(ttl_hours)
        self._now = now
        self._entries: dict[str, ResearchCacheEntry] = {}
        self._hits = 0
        self._misses = 0
        self._lock = Lock()

    def get(self, key: str) -> ResearchCacheEntry | None:
        """按缓存键读取未过期条目并累计命中/未命中；过期条目自动删除。

        Args:
            key: 缓存键。

        Returns:
            命中且未过期时返回命中次数已递增的条目；未命中或已过期返回 None。
        """
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                self._misses += 1
                return None
            if is_cache_expired(entry.created_at, entry.ttl_hours, self._now()):
                del self._entries[key]
                self._misses += 1
                return None
            updated = replace(entry, hit_count=entry.hit_count + 1)
            self._entries[key] = updated
            self._hits += 1
            return updated

    def set(self, key: str, record: ResearchRunRecord) -> ResearchCacheEntry:
        """写入或覆盖缓存条目，命中次数归零并从当前时间重新计时。

        Args:
            key: 缓存键，不能为空白。
            record: 运行结果快照。

        Returns:
            新写入的缓存条目。

        Raises:
            ValueError: 缓存键为空白。
        """
        if not isinstance(key, str) or not key.strip():
            raise ValueError("缓存键不能为空")
        with self._lock:
            entry = ResearchCacheEntry(
                key=key,
                record=record,
                created_at=self._now(),
                ttl_hours=self._ttl_hours,
                hit_count=0,
            )
            self._entries[key] = entry
            return entry

    def delete(self, key: str) -> bool:
        """删除指定缓存条目。

        Args:
            key: 缓存键。

        Returns:
            存在并删除返回 True，否则 False。
        """
        with self._lock:
            return self._entries.pop(key, None) is not None

    def clear(self) -> int:
        """清空全部缓存条目（保留累计命中/未命中统计）。

        Returns:
            清除的条目数量。
        """
        with self._lock:
            count = len(self._entries)
            self._entries.clear()
            return count

    def stats(self) -> ResearchCacheStats:
        """返回当前有效条目数、累计命中/未命中次数与 TTL（顺带清理过期条目）。

        Returns:
            缓存统计视图。
        """
        with self._lock:
            now = self._now()
            expired = [
                key
                for key, entry in self._entries.items()
                if is_cache_expired(entry.created_at, entry.ttl_hours, now)
            ]
            for key in expired:
                del self._entries[key]
            return ResearchCacheStats(
                entries=len(self._entries),
                hits=self._hits,
                misses=self._misses,
                ttl_hours=self._ttl_hours,
            )
