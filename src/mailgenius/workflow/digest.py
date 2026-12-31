"""Daily inbox digest builder with Markdown and plain-text rendering."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Sequence

from mailgenius.workflow.base import MessageDirection, WorkflowMessage


@dataclass(frozen=True)
class DigestItem:
    """Compact summary entry included in a digest section."""

    message_id: str
    thread_id: str
    subject: str
    sender: str
    timestamp: datetime
    snippet: str
    labels: tuple[str, ...] = ()


@dataclass(frozen=True)
class DigestSection:
    """Named section inside a daily inbox digest."""

    title: str
    items: tuple[DigestItem, ...]


@dataclass(frozen=True)
class DailyDigest:
    """Structured daily digest summarizing mailbox activity."""

    digest_date: date
    owner_email: str
    total_messages: int
    total_threads: int
    top_senders: tuple[tuple[str, int], ...]
    sections: tuple[DigestSection, ...]
    generated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_markdown(self) -> str:
        """Render the digest as readable Markdown."""
        lines = [
            f"# Daily Inbox Digest - {self.digest_date.isoformat()}",
            "",
            f"**Mailbox:** {self.owner_email}",
            f"**Messages:** {self.total_messages} across {self.total_threads} threads",
            "",
        ]
        if self.top_senders:
            lines.append("## Top Senders")
            for sender, count in self.top_senders:
                lines.append(f"- {sender} ({count})")
            lines.append("")
        for section in self.sections:
            if not section.items:
                continue
            lines.append(f"## {section.title} ({len(section.items)})")
            for item in section.items:
                ts = item.timestamp.strftime("%H:%M")
                lines.append(f"- **{item.subject}** — {item.sender} ({ts})")
                if item.snippet:
                    lines.append(f"  > {item.snippet}")
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    def to_plain_text(self) -> str:
        """Render the digest as compact plain text."""
        lines = [
            f"Daily Inbox Digest ({self.digest_date.isoformat()}) for {self.owner_email}",
            f"Total: {self.total_messages} messages / {self.total_threads} threads",
            "-" * 50,
        ]
        for section in self.sections:
            if not section.items:
                continue
            lines.append(f"[{section.title}] ({len(section.items)})")
            for item in section.items:
                lines.append(f"  * {item.subject} - {item.sender}")
        return "\n".join(lines) + "\n"


class DigestGenerator:
    """Partition inbox messages into prioritized daily digest sections."""

    def __init__(
        self,
        *,
        window_hours: int = 24,
        max_items_per_section: int = 10,
        snippet_length: int = 120,
        vip_senders: frozenset[str] = frozenset(),
    ) -> None:
        self.window_hours = window_hours
        self.max_items_per_section = max_items_per_section
        self.snippet_length = snippet_length
        self.vip_senders = frozenset(s.lower() for s in vip_senders)

    def generate(
        self,
        messages: Sequence[WorkflowMessage],
        *,
        owner_email: str,
        now: datetime,
    ) -> DailyDigest:
        """Build a DailyDigest covering the configured lookback window ending at now."""
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        cutoff = now - timedelta(hours=self.window_hours)
        recent = [
            m
            for m in messages
            if cutoff <= m.timestamp <= now and m.direction == MessageDirection.INBOUND
        ]
        recent.sort(key=lambda m: m.timestamp, reverse=True)

        priority: list[DigestItem] = []
        action_needed: list[DigestItem] = []
        newsletters: list[DigestItem] = []
        updates: list[DigestItem] = []

        sender_counts: Counter[str] = Counter()
        seen_threads: set[str] = set()

        for msg in recent:
            sender_counts[msg.sender] += 1
            seen_threads.add(msg.thread_id)
            item = self._to_item(msg)

            if self._is_priority(msg):
                priority.append(item)
            elif self._is_newsletter(msg):
                newsletters.append(item)
            elif self._needs_action(msg):
                action_needed.append(item)
            else:
                updates.append(item)

        sections = (
            DigestSection("Priority", tuple(priority[: self.max_items_per_section])),
            DigestSection("Needs Action", tuple(action_needed[: self.max_items_per_section])),
            DigestSection("Updates", tuple(updates[: self.max_items_per_section])),
            DigestSection("Newsletters", tuple(newsletters[: self.max_items_per_section])),
        )
        return DailyDigest(
            digest_date=now.date(),
            owner_email=owner_email,
            total_messages=len(recent),
            total_threads=len(seen_threads),
            top_senders=tuple(sender_counts.most_common(5)),
            sections=sections,
            generated_at=now,
        )

    def _to_item(self, msg: WorkflowMessage) -> DigestItem:
        compact = " ".join(msg.body.split())
        snippet = compact[: self.snippet_length]
        if len(compact) > self.snippet_length:
            snippet = snippet.rstrip() + "..."
        return DigestItem(
            message_id=msg.message_id,
            thread_id=msg.thread_id,
            subject=msg.subject,
            sender=msg.sender,
            timestamp=msg.timestamp,
            snippet=snippet,
            labels=tuple(sorted(msg.labels)),
        )

    def _is_priority(self, msg: WorkflowMessage) -> bool:
        return (
            msg.sender.lower() in self.vip_senders
            or msg.has_label("important")
            or msg.has_label("urgent")
            or "urgent" in msg.subject.lower()
        )

    @staticmethod
    def _is_newsletter(msg: WorkflowMessage) -> bool:
        if msg.has_label("newsletter") or msg.has_label("promotions"):
            return True
        return any(k.lower() == "list-unsubscribe" for k in msg.headers)

    @staticmethod
    def _needs_action(msg: WorkflowMessage) -> bool:
        body_lower = msg.body.lower()
        return "?" in msg.body or any(
            cue in body_lower for cue in ("please review", "action required", "todo", "can you")
        )
