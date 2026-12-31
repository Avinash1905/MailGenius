"""Unsubscribe recommendation engine based on sender volume and engagement."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

from mailgenius.workflow.base import MessageDirection, WorkflowMessage

_UNSUB_HEADER_URL_RE = re.compile(r"<(https?://[^>]+|mailto:[^>]+)>")
_UNSUB_BODY_RE = re.compile(r"\b(?:unsubscribe|manage preferences|opt out|email preferences)\b", re.IGNORECASE)
_PROTECTED_RE = re.compile(r"\b(?:receipt|invoice|security alert|password reset|verification code|statement)\b", re.IGNORECASE)


@dataclass(frozen=True)
class UnsubscribeRecommendation:
    """Recommendation to unsubscribe from a noisy, low-engagement sender."""

    sender: str
    domain: str
    message_count: int
    reply_count: int
    score: float
    method: str
    unsubscribe_target: str | None
    reason: str


@dataclass
class _SenderStats:
    sender: str
    inbound_count: int = 0
    replied_count: int = 0
    has_list_header: bool = False
    list_target: str | None = None
    body_unsub_hits: int = 0
    newsletter_label_hits: int = 0
    protected_hits: int = 0


class UnsubscribeRecommender:
    """Identify senders suitable for one-click or mailto unsubscribe."""

    def __init__(
        self,
        *,
        min_messages: int = 3,
        min_score: float = 0.6,
        allowlist_domains: frozenset[str] = frozenset(),
    ) -> None:
        self.min_messages = min_messages
        self.min_score = min_score
        self.allowlist_domains = frozenset(d.lower() for d in allowlist_domains)

    def recommend(
        self,
        messages: Sequence[WorkflowMessage],
        *,
        owner_email: str,
    ) -> list[UnsubscribeRecommendation]:
        """Analyze mailbox history and return ranked unsubscribe recommendations."""
        owner = owner_email.lower()
        replied_threads = {
            m.thread_id
            for m in messages
            if m.direction == MessageDirection.OUTBOUND or m.sender.lower() == owner
        }

        stats_by_sender: dict[str, _SenderStats] = {}
        for msg in messages:
            if msg.direction != MessageDirection.INBOUND or msg.sender.lower() == owner:
                continue
            key = msg.sender.lower()
            stats = stats_by_sender.setdefault(key, _SenderStats(sender=msg.sender))
            stats.inbound_count += 1
            if msg.thread_id in replied_threads:
                stats.replied_count += 1

            target = self._extract_header_target(msg)
            if target is not None:
                stats.has_list_header = True
                stats.list_target = stats.list_target or target

            if _UNSUB_BODY_RE.search(msg.body):
                stats.body_unsub_hits += 1
            if msg.has_label("newsletter") or msg.has_label("promotions"):
                stats.newsletter_label_hits += 1
            if _PROTECTED_RE.search(f"{msg.subject}\n{msg.body}"):
                stats.protected_hits += 1

        recommendations: list[UnsubscribeRecommendation] = []
        for stats in stats_by_sender.values():
            rec = self._score_sender(stats)
            if rec is not None:
                recommendations.append(rec)

        recommendations.sort(key=lambda r: (-r.score, -r.message_count, r.sender))
        return recommendations

    def _score_sender(self, stats: _SenderStats) -> UnsubscribeRecommendation | None:
        if stats.inbound_count < self.min_messages:
            return None
        domain = self._domain_of(stats.sender)
        if domain in self.allowlist_domains:
            return None
        if stats.protected_hits > 0:
            return None

        reply_ratio = stats.replied_count / max(stats.inbound_count, 1)
        if reply_ratio > 0.25:
            return None

        score = 0.0
        reasons: list[str] = []
        if stats.has_list_header:
            score += 0.4
            reasons.append("List-Unsubscribe header present")
        if stats.body_unsub_hits > 0:
            score += 0.2
            reasons.append("unsubscribe wording in body")
        if stats.newsletter_label_hits > 0:
            score += 0.15
            reasons.append("categorized as newsletter/promotions")
        if stats.replied_count == 0:
            score += 0.2
            reasons.append("zero replies")
        volume_bonus = min((stats.inbound_count - self.min_messages) * 0.05, 0.25)
        score += volume_bonus
        score = round(min(score, 1.0), 3)

        if score < self.min_score:
            return None

        method = "list-unsubscribe" if stats.has_list_header else "manual"
        return UnsubscribeRecommendation(
            sender=stats.sender,
            domain=domain,
            message_count=stats.inbound_count,
            reply_count=stats.replied_count,
            score=score,
            method=method,
            unsubscribe_target=stats.list_target,
            reason="; ".join(reasons) or "high volume low engagement",
        )

    @staticmethod
    def _extract_header_target(msg: WorkflowMessage) -> str | None:
        for key, value in msg.headers.items():
            if key.lower() == "list-unsubscribe":
                match = _UNSUB_HEADER_URL_RE.search(value)
                if match:
                    return match.group(1)
                return value.strip() or None
        return None

    @staticmethod
    def _domain_of(address: str) -> str:
        if "<" in address and ">" in address:
            address = address.split("<", 1)[1].split(">", 1)[0]
        if "@" in address:
            return address.rsplit("@", 1)[1].strip().lower()
        return address.strip().lower()
