"""Email retention, archiving, legal-hold, and purge planning manager."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Callable, Sequence

from mailgenius.workflow.base import WorkflowMessage


class RetentionAction(str, Enum):
    """Disposition chosen for a message under retention rules."""

    KEEP = "keep"
    HOLD = "hold"
    ARCHIVE = "archive"
    PURGE = "purge"


@dataclass(frozen=True)
class RetentionRule:
    """Retention rule matching messages by label and age threshold."""

    rule_id: str
    max_age: timedelta
    action: RetentionAction
    label: str | None = None
    priority: int = 0

    def __post_init__(self) -> None:
        if self.max_age < timedelta(0):
            raise ValueError("max_age must be non-negative")

    def matches(self, message: WorkflowMessage, now: datetime) -> bool:
        """Return True when message satisfies label and age criteria."""
        if self.label is not None and not message.has_label(self.label):
            return False
        age = now - message.timestamp
        return age >= self.max_age


@dataclass(frozen=True)
class RetentionDecision:
    """Disposition assigned to a single message."""

    message_id: str
    thread_id: str
    action: RetentionAction
    rule_id: str | None
    age_days: int
    reason: str


@dataclass(frozen=True)
class RetentionPlan:
    """Summary plan produced before executing archive or purge callbacks."""

    evaluated_at: datetime
    decisions: tuple[RetentionDecision, ...]
    dry_run: bool = True

    def ids_for(self, action: RetentionAction) -> list[str]:
        """Return message IDs assigned the specified RetentionAction."""
        return [d.message_id for d in self.decisions if d.action == action]

    def counts(self) -> dict[str, int]:
        """Return per-action counts."""
        summary = {action.value: 0 for action in RetentionAction}
        for decision in self.decisions:
            summary[decision.action.value] += 1
        return summary


@dataclass
class RetentionManager:
    """Evaluate retention policies while respecting legal holds."""

    rules: list[RetentionRule] = field(default_factory=list)
    legal_hold_threads: set[str] = field(default_factory=set)
    legal_hold_senders: set[str] = field(default_factory=set)
    legal_hold_labels: frozenset[str] = field(default_factory=lambda: frozenset({"legal-hold"}))

    def add_rule(self, rule: RetentionRule) -> None:
        """Register a new retention rule."""
        self.rules.append(rule)

    def place_thread_hold(self, thread_id: str) -> None:
        """Protect all messages in thread_id from archiving or purging."""
        self.legal_hold_threads.add(thread_id)

    def release_thread_hold(self, thread_id: str) -> None:
        """Remove a legal hold from thread_id."""
        self.legal_hold_threads.discard(thread_id)

    def is_under_hold(self, message: WorkflowMessage) -> bool:
        """Return True if message is protected by any legal hold."""
        if message.thread_id in self.legal_hold_threads:
            return True
        if message.sender.lower() in {s.lower() for s in self.legal_hold_senders}:
            return True
        return any(message.has_label(lbl) for lbl in self.legal_hold_labels)

    def plan(
        self,
        messages: Sequence[WorkflowMessage],
        *,
        now: datetime,
        dry_run: bool = True,
    ) -> RetentionPlan:
        """Compute retention decisions for all messages without mutating storage."""
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        sorted_rules = sorted(
            self.rules,
            key=lambda r: (r.priority, r.action == RetentionAction.PURGE),
            reverse=True,
        )
        decisions: list[RetentionDecision] = []
        for msg in messages:
            age = max(now - msg.timestamp, timedelta(0))
            age_days = age.days
            if self.is_under_hold(msg):
                decisions.append(
                    RetentionDecision(
                        message_id=msg.message_id,
                        thread_id=msg.thread_id,
                        action=RetentionAction.HOLD,
                        rule_id=None,
                        age_days=age_days,
                        reason="protected by legal hold",
                    )
                )
                continue

            matched = next((r for r in sorted_rules if r.matches(msg, now)), None)
            if matched is None:
                decisions.append(
                    RetentionDecision(
                        message_id=msg.message_id,
                        thread_id=msg.thread_id,
                        action=RetentionAction.KEEP,
                        rule_id=None,
                        age_days=age_days,
                        reason="no matching retention rule",
                    )
                )
            else:
                decisions.append(
                    RetentionDecision(
                        message_id=msg.message_id,
                        thread_id=msg.thread_id,
                        action=matched.action,
                        rule_id=matched.rule_id,
                        age_days=age_days,
                        reason=f"matched rule '{matched.rule_id}'",
                    )
                )

        return RetentionPlan(
            evaluated_at=now,
            decisions=tuple(decisions),
            dry_run=dry_run,
        )

    def execute(
        self,
        plan: RetentionPlan,
        *,
        archive_fn: Callable[[list[str]], int] | None = None,
        purge_fn: Callable[[list[str]], int] | None = None,
    ) -> dict[str, int]:
        """Apply a non-dry-run retention plan using caller-provided callbacks."""
        if plan.dry_run:
            return {"archived": 0, "purged": 0}
        archived = archive_fn(plan.ids_for(RetentionAction.ARCHIVE)) if archive_fn else 0
        purged = purge_fn(plan.ids_for(RetentionAction.PURGE)) if purge_fn else 0
        return {"archived": archived, "purged": purged}
