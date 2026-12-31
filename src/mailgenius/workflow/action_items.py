"""Action-item and deadline extraction from email message bodies."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import Enum
from typing import Iterable

from mailgenius.workflow.base import WorkflowMessage

_WEEKDAYS = {
    "monday": 0,
    "mon": 0,
    "tuesday": 1,
    "tue": 1,
    "wednesday": 2,
    "wed": 2,
    "thursday": 3,
    "thu": 3,
    "friday": 4,
    "fri": 4,
    "saturday": 5,
    "sat": 5,
    "sunday": 6,
    "sun": 6,
}

_BULLET_RE = re.compile(r"^\s*(?:[-*•]|\d+[.)]|\[ \])\s+(?P<text>.+)$")
_ACTION_CUE_RE = re.compile(
    r"\b(?:todo|action item|please|can you|could you|need to|needs to|must|should|review|send|prepare|update|fix|submit|approve|schedule|share|follow up)\b",
    re.IGNORECASE,
)
_ISO_DATE_RE = re.compile(r"\b(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})\b")
_RELATIVE_DUE_RE = re.compile(
    r"\b(?:by|before|due(?:\s+on)?)\s+(?P<term>today|tomorrow|eod|eow|end of day|end of week|next week|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tue|wed|thu|fri|sat|sun)\b",
    re.IGNORECASE,
)
_MENTION_RE = re.compile(r"@([a-zA-Z0-9._-]+)")
_URGENT_RE = re.compile(r"\b(?:urgent|asap|immediately|critical|blocker|p0)\b", re.IGNORECASE)
_HIGH_RE = re.compile(r"\b(?:important|high priority|must|deadline|p1)\b", re.IGNORECASE)
_QUOTED_LINE_RE = re.compile(r"^\s*>")


class ActionPriority(str, Enum):
    """Priority level inferred for an extracted action item."""

    URGENT = "urgent"
    HIGH = "high"
    NORMAL = "normal"
    LOW = "low"


@dataclass(frozen=True)
class ActionItem:
    """Single actionable task extracted from an email message."""

    message_id: str
    thread_id: str
    description: str
    due_date: date | None
    assignee: str | None
    priority: ActionPriority
    confidence: float
    source_line: str


class ActionItemExtractor:
    """Rule-based extractor for tasks, assignees, and deadlines in emails."""

    def __init__(self, *, skip_quoted: bool = True, min_confidence: float = 0.45) -> None:
        self.skip_quoted = skip_quoted
        self.min_confidence = min_confidence

    def extract(self, message: WorkflowMessage) -> list[ActionItem]:
        """Extract deduplicated action items from a single WorkflowMessage."""
        items: list[ActionItem] = []
        seen: set[str] = set()
        reference = message.timestamp.date()

        for raw_line in message.body.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if self.skip_quoted and _QUOTED_LINE_RE.match(raw_line):
                continue

            bullet_match = _BULLET_RE.match(raw_line)
            is_bullet = bullet_match is not None
            text = bullet_match.group("text").strip() if bullet_match else line
            cue_match = _ACTION_CUE_RE.search(text)
            due_date = self.parse_deadline(text, reference=reference)

            if not is_bullet and cue_match is None and due_date is None:
                continue

            confidence = self._confidence(is_bullet=is_bullet, has_cue=cue_match is not None, has_due=due_date is not None, text=text)
            if confidence < self.min_confidence:
                continue

            normalized = re.sub(r"\s+", " ", text.lower())
            if normalized in seen:
                continue
            seen.add(normalized)

            assignee = self._extract_assignee(text)
            priority = self._infer_priority(text, due_date=due_date, reference=reference)
            items.append(
                ActionItem(
                    message_id=message.message_id,
                    thread_id=message.thread_id,
                    description=text[:240],
                    due_date=due_date,
                    assignee=assignee,
                    priority=priority,
                    confidence=round(confidence, 3),
                    source_line=raw_line.strip(),
                )
            )
        items.sort(key=lambda i: (i.due_date is None, i.due_date or date.max, -i.confidence))
        return items

    def extract_many(self, messages: Iterable[WorkflowMessage]) -> list[ActionItem]:
        """Extract action items across multiple messages."""
        all_items: list[ActionItem] = []
        for message in messages:
            all_items.extend(self.extract(message))
        return all_items

    def parse_deadline(self, text: str, *, reference: date) -> date | None:
        """Parse an ISO date or relative deadline phrase against reference."""
        iso = _ISO_DATE_RE.search(text)
        if iso:
            try:
                return date(int(iso.group("y")), int(iso.group("m")), int(iso.group("d")))
            except ValueError:
                pass

        rel = _RELATIVE_DUE_RE.search(text)
        if not rel:
            return None

        term = rel.group("term").lower()
        if term in {"today", "eod", "end of day"}:
            return reference
        if term == "tomorrow":
            return reference + timedelta(days=1)
        if term in {"eow", "end of week"}:
            days_to_friday = (4 - reference.weekday()) % 7
            return reference + timedelta(days=days_to_friday)
        if term == "next week":
            return reference + timedelta(days=7)
        if term in _WEEKDAYS:
            target = _WEEKDAYS[term]
            delta = (target - reference.weekday()) % 7
            return reference + timedelta(days=delta or 7)
        return None

    @staticmethod
    def _extract_assignee(text: str) -> str | None:
        mention = _MENTION_RE.search(text)
        if mention:
            return mention.group(1)
        prefix = re.match(r"^(?:TODO|Action item)\s*(?:\(([^)]+)\))?\s*:", text, re.IGNORECASE)
        if prefix and prefix.group(1):
            return prefix.group(1).strip()
        return None

    @staticmethod
    def _infer_priority(text: str, *, due_date: date | None, reference: date) -> ActionPriority:
        if _URGENT_RE.search(text):
            return ActionPriority.URGENT
        if _HIGH_RE.search(text):
            return ActionPriority.HIGH
        if due_date is not None:
            days_left = (due_date - reference).days
            if days_left <= 1:
                return ActionPriority.URGENT
            if days_left <= 3:
                return ActionPriority.HIGH
        return ActionPriority.NORMAL

    @staticmethod
    def _confidence(*, is_bullet: bool, has_cue: bool, has_due: bool, text: str) -> float:
        score = 0.2
        if is_bullet:
            score += 0.3
        if has_cue:
            score += 0.35
        if has_due:
            score += 0.2
        if len(text.split()) < 3:
            score -= 0.15
        return max(0.0, min(score, 1.0))


def default_reference_date(now: datetime) -> date:
    """Helper converting a datetime to its calendar date."""
    return now.date()
