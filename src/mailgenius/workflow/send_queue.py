"""Send-later queue with quiet-hours deferral and retry tracking."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, time, timedelta, timezone
from enum import Enum
from typing import Callable


class QueuedSendStatus(str, Enum):
    """Lifecycle states of a queued outbound email."""

    SCHEDULED = "scheduled"
    DISPATCHED = "dispatched"
    CANCELLED = "cancelled"
    FAILED = "failed"


@dataclass(frozen=True)
class QuietHours:
    """Overnight or daytime window during which outbound mail is deferred."""

    start_hour: int = 21
    end_hour: int = 8
    weekend_quiet: bool = True

    def __post_init__(self) -> None:
        if not (0 <= self.start_hour < 24 and 0 <= self.end_hour < 24):
            raise ValueError("QuietHours hours must be in [0, 23]")

    def is_quiet(self, dt: datetime) -> bool:
        """Return True if dt falls inside the configured quiet window."""
        if self.weekend_quiet and dt.weekday() >= 5:
            return True
        hour = dt.hour
        if self.start_hour == self.end_hour:
            return False
        if self.start_hour < self.end_hour:
            return self.start_hour <= hour < self.end_hour
        return hour >= self.start_hour or hour < self.end_hour

    def next_allowed(self, dt: datetime) -> datetime:
        """Return dt unchanged if allowed, else the next end-of-quiet timestamp."""
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        candidate = dt
        tz = dt.tzinfo
        for _ in range(10):
            if not self.is_quiet(candidate):
                return candidate
            if self.weekend_quiet and candidate.weekday() >= 5:
                days_ahead = 7 - candidate.weekday()
                candidate = datetime.combine(
                    candidate.date() + timedelta(days=days_ahead),
                    time(self.end_hour, 0),
                    tzinfo=tz,
                )
            elif candidate.hour >= self.start_hour and self.start_hour > self.end_hour:
                candidate = datetime.combine(
                    candidate.date() + timedelta(days=1),
                    time(self.end_hour, 0),
                    tzinfo=tz,
                )
            else:
                candidate = datetime.combine(
                    candidate.date(),
                    time(self.end_hour, 0),
                    tzinfo=tz,
                )
        return candidate


@dataclass(frozen=True)
class QueuedMessage:
    """Outbound email awaiting scheduled delivery."""

    queue_id: str
    sender: str
    recipients: tuple[str, ...]
    subject: str
    body: str
    scheduled_for: datetime
    created_at: datetime
    status: QueuedSendStatus = QueuedSendStatus.SCHEDULED
    attempts: int = 0
    last_error: str | None = None
    metadata: dict[str, str] = field(default_factory=dict)


class SendLaterQueue:
    """In-memory outbound queue honoring quiet hours and retry limits."""

    def __init__(
        self,
        *,
        quiet_hours: QuietHours | None = None,
        max_attempts: int = 3,
    ) -> None:
        self.quiet_hours = quiet_hours
        self.max_attempts = max_attempts
        self._items: dict[str, QueuedMessage] = {}

    def enqueue(
        self,
        *,
        sender: str,
        recipients: tuple[str, ...],
        subject: str,
        body: str,
        send_at: datetime,
        now: datetime,
        respect_quiet_hours: bool = True,
        metadata: dict[str, str] | None = None,
    ) -> QueuedMessage:
        """Queue an outbound message, optionally deferring past quiet hours."""
        if send_at.tzinfo is None:
            send_at = send_at.replace(tzinfo=timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        effective_time = max(send_at, now)
        if respect_quiet_hours and self.quiet_hours is not None:
            effective_time = self.quiet_hours.next_allowed(effective_time)

        queue_id = uuid.uuid4().hex[:12]
        entry = QueuedMessage(
            queue_id=queue_id,
            sender=sender,
            recipients=recipients,
            subject=subject,
            body=body,
            scheduled_for=effective_time,
            created_at=now,
            metadata=dict(metadata or {}),
        )
        self._items[queue_id] = entry
        return entry

    def cancel(self, queue_id: str) -> bool:
        """Cancel a scheduled message; returns True if cancellation succeeded."""
        entry = self._items.get(queue_id)
        if entry is None or entry.status != QueuedSendStatus.SCHEDULED:
            return False
        self._items[queue_id] = replace(entry, status=QueuedSendStatus.CANCELLED)
        return True

    def reschedule(self, queue_id: str, new_time: datetime) -> QueuedMessage:
        """Move a scheduled message to a new delivery timestamp."""
        entry = self._items.get(queue_id)
        if entry is None:
            raise KeyError(f"Unknown queue_id: {queue_id}")
        if entry.status != QueuedSendStatus.SCHEDULED:
            raise ValueError(f"Cannot reschedule entry in state {entry.status.value}")
        if new_time.tzinfo is None:
            new_time = new_time.replace(tzinfo=timezone.utc)
        if self.quiet_hours is not None:
            new_time = self.quiet_hours.next_allowed(new_time)
        updated = replace(entry, scheduled_for=new_time)
        self._items[queue_id] = updated
        return updated

    def due_entries(self, now: datetime) -> list[QueuedMessage]:
        """Return scheduled entries due at or before now."""
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        return sorted(
            [
                e
                for e in self._items.values()
                if e.status == QueuedSendStatus.SCHEDULED and e.scheduled_for <= now
            ],
            key=lambda e: (e.scheduled_for, e.created_at),
        )

    def dispatch_due(
        self,
        now: datetime,
        sender_fn: Callable[[QueuedMessage], None],
    ) -> list[QueuedMessage]:
        """Deliver all due messages using sender_fn, tracking failures and retries."""
        processed: list[QueuedMessage] = []
        for entry in self.due_entries(now):
            attempts = entry.attempts + 1
            try:
                sender_fn(entry)
            except Exception as exc:  # noqa: BLE001
                new_status = (
                    QueuedSendStatus.FAILED
                    if attempts >= self.max_attempts
                    else QueuedSendStatus.SCHEDULED
                )
                updated = replace(
                    entry,
                    status=new_status,
                    attempts=attempts,
                    last_error=str(exc),
                )
            else:
                updated = replace(
                    entry,
                    status=QueuedSendStatus.DISPATCHED,
                    attempts=attempts,
                    last_error=None,
                )
            self._items[entry.queue_id] = updated
            processed.append(updated)
        return processed

    def get(self, queue_id: str) -> QueuedMessage | None:
        """Retrieve a queued message by ID."""
        return self._items.get(queue_id)
