"""Business-hours-aware SLA response-time tracking."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone
from enum import Enum
from typing import Mapping, Sequence

from mailgenius.workflow.base import MessageDirection, WorkflowMessage


class SLAState(str, Enum):
    """Current SLA compliance state for a thread."""

    MET = "met"
    ON_TRACK = "on_track"
    AT_RISK = "at_risk"
    BREACHED = "breached"


@dataclass(frozen=True)
class BusinessHours:
    """Weekly business-hours calendar used to compute elapsed SLA time."""

    start_hour: int = 9
    end_hour: int = 17
    workdays: frozenset[int] = field(default_factory=lambda: frozenset({0, 1, 2, 3, 4}))

    def elapsed(self, start: datetime, end: datetime) -> timedelta:
        """Return total business time between start and end."""
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)
        if end <= start:
            return timedelta(0)

        total = timedelta(0)
        cursor_date = start.date()
        end_date = end.date()
        tz = start.tzinfo
        while cursor_date <= end_date:
            if cursor_date.weekday() in self.workdays:
                window_start = datetime.combine(cursor_date, time(self.start_hour, 0), tzinfo=tz)
                window_end = datetime.combine(cursor_date, time(self.end_hour, 0), tzinfo=tz)
                seg_start = max(start, window_start)
                seg_end = min(end, window_end)
                if seg_end > seg_start:
                    total += seg_end - seg_start
            cursor_date += timedelta(days=1)
        return total


@dataclass(frozen=True)
class SLAPolicy:
    """Response-time target configuration for a label or default queue."""

    name: str
    target_response: timedelta
    warning_ratio: float = 0.75
    business_hours: BusinessHours | None = None

    def __post_init__(self) -> None:
        if self.target_response <= timedelta(0):
            raise ValueError("target_response must be positive")
        if not (0.0 < self.warning_ratio < 1.0):
            raise ValueError("warning_ratio must lie strictly between 0 and 1")


@dataclass(frozen=True)
class SLAThreadStatus:
    """Computed SLA status for a single email thread."""

    thread_id: str
    policy_name: str
    state: SLAState
    opened_at: datetime
    responded_at: datetime | None
    elapsed: timedelta
    target: timedelta
    remaining: timedelta


@dataclass(frozen=True)
class SLAReport:
    """Aggregate SLA compliance statistics across evaluated threads."""

    total_threads: int
    met_count: int
    on_track_count: int
    at_risk_count: int
    breached_count: int
    compliance_rate: float
    average_response_seconds: float
    statuses: tuple[SLAThreadStatus, ...]


class SLATracker:
    """Evaluate email threads against default and label-specific SLA policies."""

    def __init__(
        self,
        default_policy: SLAPolicy,
        label_policies: Mapping[str, SLAPolicy] | None = None,
    ) -> None:
        self.default_policy = default_policy
        self.label_policies: dict[str, SLAPolicy] = {
            k.lower(): v for k, v in (label_policies or {}).items()
        }

    def select_policy(self, message: WorkflowMessage) -> SLAPolicy:
        """Pick the strictest matching label policy, or the default policy."""
        matching = [
            policy
            for label, policy in self.label_policies.items()
            if message.has_label(label)
        ]
        if not matching:
            return self.default_policy
        return min(matching, key=lambda p: p.target_response)

    def evaluate_thread(
        self,
        thread_id: str,
        messages: Sequence[WorkflowMessage],
        *,
        owner_email: str,
        now: datetime,
    ) -> SLAThreadStatus | None:
        """Evaluate first-response SLA for a single thread."""
        ordered = sorted(messages, key=lambda m: m.timestamp)
        owner = owner_email.lower()
        first_inbound = next(
            (m for m in ordered if m.direction == MessageDirection.INBOUND and m.sender.lower() != owner),
            None,
        )
        if first_inbound is None:
            return None

        policy = self.select_policy(first_inbound)
        first_reply = next(
            (
                m
                for m in ordered
                if m.timestamp >= first_inbound.timestamp
                and (m.direction == MessageDirection.OUTBOUND or m.sender.lower() == owner)
            ),
            None,
        )
        end_time = first_reply.timestamp if first_reply is not None else now
        elapsed = (
            policy.business_hours.elapsed(first_inbound.timestamp, end_time)
            if policy.business_hours is not None
            else max(end_time - first_inbound.timestamp, timedelta(0))
        )
        remaining = max(policy.target_response - elapsed, timedelta(0))
        ratio = elapsed.total_seconds() / policy.target_response.total_seconds()

        if first_reply is not None:
            state = SLAState.MET if elapsed <= policy.target_response else SLAState.BREACHED
        elif elapsed > policy.target_response:
            state = SLAState.BREACHED
        elif ratio >= policy.warning_ratio:
            state = SLAState.AT_RISK
        else:
            state = SLAState.ON_TRACK

        return SLAThreadStatus(
            thread_id=thread_id,
            policy_name=policy.name,
            state=state,
            opened_at=first_inbound.timestamp,
            responded_at=first_reply.timestamp if first_reply else None,
            elapsed=elapsed,
            target=policy.target_response,
            remaining=remaining,
        )

    def build_report(
        self,
        messages: Sequence[WorkflowMessage],
        *,
        owner_email: str,
        now: datetime,
    ) -> SLAReport:
        """Compute SLA statuses and aggregate compliance metrics."""
        grouped: dict[str, list[WorkflowMessage]] = {}
        for msg in messages:
            grouped.setdefault(msg.thread_id, []).append(msg)

        statuses: list[SLAThreadStatus] = []
        for thread_id, thread_msgs in grouped.items():
            status = self.evaluate_thread(thread_id, thread_msgs, owner_email=owner_email, now=now)
            if status is not None:
                statuses.append(status)

        statuses.sort(key=lambda s: (s.state != SLAState.BREACHED, s.remaining))
        met = sum(1 for s in statuses if s.state == SLAState.MET)
        on_track = sum(1 for s in statuses if s.state == SLAState.ON_TRACK)
        at_risk = sum(1 for s in statuses if s.state == SLAState.AT_RISK)
        breached = sum(1 for s in statuses if s.state == SLAState.BREACHED)
        total = len(statuses)
        compliance_rate = ((total - breached) / total) if total else 1.0
        responded = [s.elapsed.total_seconds() for s in statuses if s.responded_at is not None]
        avg_seconds = (sum(responded) / len(responded)) if responded else 0.0

        return SLAReport(
            total_threads=total,
            met_count=met,
            on_track_count=on_track,
            at_risk_count=at_risk,
            breached_count=breached,
            compliance_rate=round(compliance_rate, 4),
            average_response_seconds=round(avg_seconds, 2),
            statuses=tuple(statuses),
        )
