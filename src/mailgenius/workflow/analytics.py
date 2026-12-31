"""Inbox productivity analytics and response-time statistics."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Sequence

from mailgenius.workflow.base import MessageDirection, WorkflowMessage


def _percentile(sorted_values: Sequence[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = (pct / 100.0) * (len(sorted_values) - 1)
    low = int(rank)
    high = min(low + 1, len(sorted_values) - 1)
    frac = rank - low
    return sorted_values[low] * (1.0 - frac) + sorted_values[high] * frac


@dataclass(frozen=True)
class InboxAnalyticsReport:
    """Computed productivity and communication metrics for a mailbox."""

    owner_email: str
    window_start: datetime | None
    window_end: datetime | None
    inbound_count: int
    outbound_count: int
    thread_count: int
    replied_thread_count: int
    reply_rate: float
    avg_response_minutes: float
    median_response_minutes: float
    p95_response_minutes: float
    peak_hour: int | None
    hourly_volume: tuple[int, ...]
    weekday_volume: tuple[int, ...]
    top_senders: tuple[tuple[str, int], ...]
    top_recipients: tuple[tuple[str, int], ...]
    label_counts: tuple[tuple[str, int], ...]


class InboxAnalytics:
    """Compute volume, timing, and correspondent metrics from message history."""

    def analyze(
        self,
        messages: Sequence[WorkflowMessage],
        *,
        owner_email: str,
        top_n: int = 5,
    ) -> InboxAnalyticsReport:
        """Return an InboxAnalyticsReport over all supplied messages."""
        if not messages:
            return InboxAnalyticsReport(
                owner_email=owner_email,
                window_start=None,
                window_end=None,
                inbound_count=0,
                outbound_count=0,
                thread_count=0,
                replied_thread_count=0,
                reply_rate=0.0,
                avg_response_minutes=0.0,
                median_response_minutes=0.0,
                p95_response_minutes=0.0,
                peak_hour=None,
                hourly_volume=(0,) * 24,
                weekday_volume=(0,) * 7,
                top_senders=(),
                top_recipients=(),
                label_counts=(),
            )

        owner = owner_email.lower()
        ordered = sorted(messages, key=lambda m: m.timestamp)
        hourly = [0] * 24
        weekday = [0] * 7
        senders: Counter[str] = Counter()
        recipients: Counter[str] = Counter()
        labels: Counter[str] = Counter()
        threads: dict[str, list[WorkflowMessage]] = {}

        inbound_count = 0
        outbound_count = 0

        for msg in ordered:
            threads.setdefault(msg.thread_id, []).append(msg)
            hourly[msg.timestamp.hour] += 1
            weekday[msg.timestamp.weekday()] += 1
            for lbl in msg.labels:
                labels[lbl.lower()] += 1

            is_outbound = msg.direction == MessageDirection.OUTBOUND or msg.sender.lower() == owner
            if is_outbound:
                outbound_count += 1
                for rcpt in msg.all_recipients:
                    if rcpt.lower() != owner:
                        recipients[rcpt] += 1
            elif msg.direction == MessageDirection.INBOUND:
                inbound_count += 1
                senders[msg.sender] += 1

        response_minutes: list[float] = []
        inbound_threads = 0
        replied_threads = 0

        for thread_msgs in threads.values():
            first_inbound = next(
                (m for m in thread_msgs if m.direction == MessageDirection.INBOUND and m.sender.lower() != owner),
                None,
            )
            if first_inbound is None:
                continue
            inbound_threads += 1
            first_reply = next(
                (
                    m
                    for m in thread_msgs
                    if m.timestamp >= first_inbound.timestamp
                    and (m.direction == MessageDirection.OUTBOUND or m.sender.lower() == owner)
                ),
                None,
            )
            if first_reply is not None:
                replied_threads += 1
                delta = max(first_reply.timestamp - first_inbound.timestamp, timedelta(0))
                response_minutes.append(delta.total_seconds() / 60.0)

        response_minutes.sort()
        avg_resp = sum(response_minutes) / len(response_minutes) if response_minutes else 0.0
        med_resp = _percentile(response_minutes, 50.0)
        p95_resp = _percentile(response_minutes, 95.0)
        reply_rate = (replied_threads / inbound_threads) if inbound_threads else 0.0
        peak_hour = max(range(24), key=lambda h: hourly[h]) if any(hourly) else None

        return InboxAnalyticsReport(
            owner_email=owner_email,
            window_start=ordered[0].timestamp,
            window_end=ordered[-1].timestamp,
            inbound_count=inbound_count,
            outbound_count=outbound_count,
            thread_count=len(threads),
            replied_thread_count=replied_threads,
            reply_rate=round(reply_rate, 4),
            avg_response_minutes=round(avg_resp, 2),
            median_response_minutes=round(med_resp, 2),
            p95_response_minutes=round(p95_resp, 2),
            peak_hour=peak_hour,
            hourly_volume=tuple(hourly),
            weekday_volume=tuple(weekday),
            top_senders=tuple(senders.most_common(top_n)),
            top_recipients=tuple(recipients.most_common(top_n)),
            label_counts=tuple(labels.most_common(top_n)),
        )
