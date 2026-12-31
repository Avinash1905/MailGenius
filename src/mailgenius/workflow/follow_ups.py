"""Follow-up and unanswered-thread detection for inbox workflows."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Iterable, Sequence

from mailgenius.workflow.base import MessageDirection, WorkflowMessage

_QUESTION_CUE_RE = re.compile(
    r"(\?|\b(?:could you|can you|would you|please confirm|let me know|thoughts\??|waiting for)\b)",
    re.IGNORECASE,
)
_NO_REPLY_RE = re.compile(r"(no[-_]?reply|do[-_]?not[-_]?reply|mailer-daemon)", re.IGNORECASE)


class FollowUpKind(str, Enum):
    """Classification of a thread needing attention."""

    AWAITING_THEIR_REPLY = "awaiting_their_reply"
    AWAITING_MY_REPLY = "awaiting_my_reply"


@dataclass(frozen=True)
class FollowUpPolicy:
    """Thresholds controlling when a thread becomes a follow-up candidate."""

    outbound_wait: timedelta = timedelta(hours=48)
    inbound_wait: timedelta = timedelta(hours=24)
    max_age: timedelta = timedelta(days=30)
    ignored_labels: frozenset[str] = field(
        default_factory=lambda: frozenset({"spam", "trash", "newsletter", "muted", "archived"})
    )
    vip_senders: frozenset[str] = field(default_factory=frozenset)
    ignore_noreply: bool = True


@dataclass(frozen=True)
class FollowUpCandidate:
    """A thread flagged for follow-up or reply."""

    thread_id: str
    last_message_id: str
    kind: FollowUpKind
    subject: str
    counterparty: str
    last_activity: datetime
    waiting_duration: timedelta
    priority_score: float
    has_question: bool
    reason: str


class FollowUpDetector:
    """Analyze message threads to identify overdue follow-ups and replies."""

    def __init__(self, policy: FollowUpPolicy | None = None) -> None:
        self.policy = policy or FollowUpPolicy()

    def detect(
        self,
        messages: Sequence[WorkflowMessage],
        *,
        owner_email: str,
        now: datetime,
    ) -> list[FollowUpCandidate]:
        """Return follow-up candidates sorted by descending priority score."""
        grouped: dict[str, list[WorkflowMessage]] = {}
        for message in messages:
            grouped.setdefault(message.thread_id, []).append(message)

        candidates: list[FollowUpCandidate] = []
        owner = owner_email.lower()
        for thread_id, thread_msgs in grouped.items():
            thread_msgs.sort(key=lambda m: m.timestamp)
            candidate = self._evaluate_thread(thread_id, thread_msgs, owner, now)
            if candidate is not None:
                candidates.append(candidate)

        candidates.sort(key=lambda c: (-c.priority_score, c.last_activity))
        return candidates

    def summarize(self, candidates: Iterable[FollowUpCandidate]) -> dict[str, int]:
        """Aggregate counts by follow-up kind."""
        counts = {
            FollowUpKind.AWAITING_THEIR_REPLY.value: 0,
            FollowUpKind.AWAITING_MY_REPLY.value: 0,
            "total": 0,
        }
        for candidate in candidates:
            counts[candidate.kind.value] += 1
            counts["total"] += 1
        return counts

    def _evaluate_thread(
        self,
        thread_id: str,
        thread_msgs: list[WorkflowMessage],
        owner: str,
        now: datetime,
    ) -> FollowUpCandidate | None:
        last = thread_msgs[-1]
        if last.direction == MessageDirection.DRAFT:
            return None
        if any(last.has_label(lbl) for lbl in self.policy.ignored_labels):
            return None

        waiting = now - last.timestamp
        if waiting < timedelta(0) or waiting > self.policy.max_age:
            return None

        is_outbound = last.direction == MessageDirection.OUTBOUND or last.sender.lower() == owner
        has_question = bool(_QUESTION_CUE_RE.search(last.body))

        if is_outbound:
            if waiting < self.policy.outbound_wait:
                return None
            counterparty = self._pick_counterparty(last.all_recipients, owner)
            kind = FollowUpKind.AWAITING_THEIR_REPLY
            threshold = self.policy.outbound_wait
            reason = f"No reply after {int(waiting.total_seconds() // 3600)}h"
        else:
            if self.policy.ignore_noreply and _NO_REPLY_RE.search(last.sender):
                return None
            if waiting < self.policy.inbound_wait:
                return None
            counterparty = last.sender
            kind = FollowUpKind.AWAITING_MY_REPLY
            threshold = self.policy.inbound_wait
            reason = f"Unanswered inbound message for {int(waiting.total_seconds() // 3600)}h"

        score = self._score(
            waiting=waiting,
            threshold=threshold,
            kind=kind,
            counterparty=counterparty,
            has_question=has_question,
            thread_length=len(thread_msgs),
        )
        return FollowUpCandidate(
            thread_id=thread_id,
            last_message_id=last.message_id,
            kind=kind,
            subject=last.subject,
            counterparty=counterparty,
            last_activity=last.timestamp,
            waiting_duration=waiting,
            priority_score=round(score, 3),
            has_question=has_question,
            reason=reason,
        )

    def _score(
        self,
        *,
        waiting: timedelta,
        threshold: timedelta,
        kind: FollowUpKind,
        counterparty: str,
        has_question: bool,
        thread_length: int,
    ) -> float:
        base_ratio = waiting.total_seconds() / max(threshold.total_seconds(), 1.0)
        score = min(base_ratio, 5.0)
        if kind == FollowUpKind.AWAITING_MY_REPLY:
            score += 1.25
        if has_question:
            score += 0.75
        if counterparty.lower() in {v.lower() for v in self.policy.vip_senders}:
            score += 2.0
        if thread_length >= 3:
            score += 0.5
        return score

    @staticmethod
    def _pick_counterparty(recipients: Sequence[str], owner: str) -> str:
        for addr in recipients:
            if addr.lower() != owner:
                return addr
        return recipients[0] if recipients else ""
