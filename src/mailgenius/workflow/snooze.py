"""Snooze scheduler and priority wake-up queue for email threads."""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone
from enum import Enum
from typing import Iterator


class SnoozePreset(str, Enum):
    """Built-in relative snooze presets."""

    LATER_TODAY = "later_today"
    TOMORROW_MORNING = "tomorrow_morning"
    NEXT_WEEK = "next_week"
    IN_THREE_DAYS = "in_three_days"


@dataclass(frozen=True)
class SnoozeEntry:
    """Scheduled wake-up entry for a snoozed thread or message."""

    thread_id: str
    message_id: str
    wake_at: datetime
    snoozed_at: datetime
    note: str = ""
    owner_email: str = ""
    generation: int = 0

    def __post_init__(self) -> None:
        if self.wake_at.tzinfo is None:
            object.__setattr__(self, "wake_at", self.wake_at.replace(tzinfo=timezone.utc))
        if self.snoozed_at.tzinfo is None:
            object.__setattr__(self, "snoozed_at", self.snoozed_at.replace(tzinfo=timezone.utc))


@dataclass(order=True)
class _HeapItem:
    wake_at: datetime
    generation: int
    thread_id: str = field(compare=False)


class SnoozeScheduler:
    """In-memory heap scheduler with lazy invalidation on reschedule/cancel."""

    def __init__(self, *, morning_hour: int = 9, evening_hour: int = 18) -> None:
        if not (0 <= morning_hour < 24 and 0 <= evening_hour < 24):
            raise ValueError("morning_hour and evening_hour must be in [0, 23]")
        self.morning_hour = morning_hour
        self.evening_hour = evening_hour
        self._active: dict[str, SnoozeEntry] = {}
        self._heap: list[_HeapItem] = []
        self._generation = 0

    def compute_preset(self, preset: SnoozePreset, now: datetime) -> datetime:
        """Compute the wake-up datetime for a named preset relative to now."""
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        tz = now.tzinfo
        if preset == SnoozePreset.LATER_TODAY:
            candidate = datetime.combine(now.date(), time(self.evening_hour, 0), tzinfo=tz)
            if candidate <= now:
                candidate = now + timedelta(hours=3)
            return candidate
        if preset == SnoozePreset.TOMORROW_MORNING:
            return datetime.combine(
                now.date() + timedelta(days=1), time(self.morning_hour, 0), tzinfo=tz
            )
        if preset == SnoozePreset.IN_THREE_DAYS:
            return datetime.combine(
                now.date() + timedelta(days=3), time(self.morning_hour, 0), tzinfo=tz
            )
        if preset == SnoozePreset.NEXT_WEEK:
            days_until_monday = (7 - now.weekday()) % 7 or 7
            return datetime.combine(
                now.date() + timedelta(days=days_until_monday),
                time(self.morning_hour, 0),
                tzinfo=tz,
            )
        raise ValueError(f"Unsupported snooze preset: {preset}")

    def snooze(
        self,
        *,
        thread_id: str,
        message_id: str,
        wake_at: datetime,
        now: datetime,
        note: str = "",
        owner_email: str = "",
    ) -> SnoozeEntry:
        """Schedule or reschedule a thread to wake at wake_at."""
        if wake_at.tzinfo is None:
            wake_at = wake_at.replace(tzinfo=timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        if wake_at <= now:
            raise ValueError("wake_at must be in the future relative to now")
        self._generation += 1
        entry = SnoozeEntry(
            thread_id=thread_id,
            message_id=message_id,
            wake_at=wake_at,
            snoozed_at=now,
            note=note,
            owner_email=owner_email,
            generation=self._generation,
        )
        self._active[thread_id] = entry
        heapq.heappush(self._heap, _HeapItem(entry.wake_at, entry.generation, thread_id))
        return entry

    def snooze_with_preset(
        self,
        *,
        thread_id: str,
        message_id: str,
        preset: SnoozePreset,
        now: datetime,
        note: str = "",
        owner_email: str = "",
    ) -> SnoozeEntry:
        """Schedule a thread using a built-in relative preset."""
        wake_at = self.compute_preset(preset, now)
        return self.snooze(
            thread_id=thread_id,
            message_id=message_id,
            wake_at=wake_at,
            now=now,
            note=note,
            owner_email=owner_email,
        )

    def cancel(self, thread_id: str) -> SnoozeEntry | None:
        """Cancel an active snooze and return the removed entry if present."""
        return self._active.pop(thread_id, None)

    def get(self, thread_id: str) -> SnoozeEntry | None:
        """Return the active snooze entry for thread_id, if any."""
        return self._active.get(thread_id)

    def drain_due(self, now: datetime) -> list[SnoozeEntry]:
        """Remove and return all entries whose wake_at <= now in chronological order."""
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        due: list[SnoozeEntry] = []
        while self._heap and self._heap[0].wake_at <= now:
            item = heapq.heappop(self._heap)
            current = self._active.get(item.thread_id)
            if current is None or current.generation != item.generation:
                continue
            self._active.pop(item.thread_id, None)
            due.append(current)
        return due

    def peek_next(self) -> SnoozeEntry | None:
        """Return the earliest active snooze entry without removing it."""
        while self._heap:
            item = self._heap[0]
            current = self._active.get(item.thread_id)
            if current is None or current.generation != item.generation:
                heapq.heappop(self._heap)
                continue
            return current
        return None

    def list_active(self) -> list[SnoozeEntry]:
        """Return all active snooze entries ordered by wake_at."""
        return sorted(self._active.values(), key=lambda e: (e.wake_at, e.thread_id))

    def __len__(self) -> int:
        return len(self._active)

    def __iter__(self) -> Iterator[SnoozeEntry]:
        return iter(self.list_active())
