"""Domain models for emails, threads, contacts, attachments, and drafts."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


def utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


def ensure_utc(dt: datetime | None) -> datetime:
    """Normalize a datetime to UTC, assuming UTC when naive."""
    if dt is None:
        return utc_now()
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class PriorityLevel(str, Enum):
    """Normalized priority tiers produced by triage."""

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"


class IntentLabel(str, Enum):
    """Primary actionable intent categories for inbound mail."""

    ASK = "ask"
    FYI = "fyi"
    ACTION = "action"
    APPROVAL = "approval"
    BULK = "bulk"
    UNKNOWN = "unknown"


class DraftStatus(str, Enum):
    """Lifecycle states of a generated reply draft."""

    PENDING = "pending"
    APPROVED = "approved"
    SENT = "sent"
    DISCARDED = "discarded"


@dataclass(frozen=True, slots=True)
class EmailAddress:
    """Structured RFC 5322 mailbox address."""

    address: str
    display_name: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "address", self.address.strip().lower())
        object.__setattr__(self, "display_name", self.display_name.strip())

    @property
    def local_part(self) -> str:
        return self.address.split("@", 1)[0] if "@" in self.address else self.address

    @property
    def domain(self) -> str:
        return self.address.split("@", 1)[1] if "@" in self.address else ""

    def format_header(self) -> str:
        if self.display_name:
            return f"{self.display_name} <{self.address}>"
        return self.address


@dataclass(slots=True)
class Contact:
    """Tracked sender or recipient profile used for importance scoring."""

    email: EmailAddress
    organization: str = ""
    role: str = ""
    is_vip: bool = False
    tags: frozenset[str] = field(default_factory=frozenset)
    interaction_count: int = 0
    response_rate: float = 0.0
    last_seen_at: datetime = field(default_factory=utc_now)

    @property
    def address(self) -> str:
        return self.email.address

    @property
    def domain(self) -> str:
        return self.email.domain


@dataclass(frozen=True, slots=True)
class Attachment:
    """Extracted email attachment metadata and optional raw payload."""

    filename: str
    content_type: str
    size_bytes: int
    content_id: str = ""
    is_inline: bool = False
    sha256: str = ""
    data: bytes = b""
    quarantined: bool = False
    quarantine_reason: str = ""

    @property
    def extension(self) -> str:
        if "." not in self.filename:
            return ""
        return "." + self.filename.rsplit(".", 1)[1].lower()


@dataclass(slots=True)
class EmailMessage:
    """Normalized representation of an ingested email message."""

    message_id: str
    sender: EmailAddress
    subject: str = ""
    recipients: tuple[EmailAddress, ...] = ()
    cc: tuple[EmailAddress, ...] = ()
    bcc: tuple[EmailAddress, ...] = ()
    reply_to: EmailAddress | None = None
    in_reply_to: str = ""
    references: tuple[str, ...] = ()
    sent_at: datetime = field(default_factory=utc_now)
    received_at: datetime = field(default_factory=utc_now)
    body_text: str = ""
    body_html: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    attachments: tuple[Attachment, ...] = ()
    labels: frozenset[str] = field(default_factory=frozenset)
    source: str = "unknown"
    raw_size_bytes: int = 0
    thread_id: str = ""

    def __post_init__(self) -> None:
        self.sent_at = ensure_utc(self.sent_at)
        self.received_at = ensure_utc(self.received_at)

    @property
    def all_recipients(self) -> tuple[EmailAddress, ...]:
        return self.recipients + self.cc + self.bcc

    @property
    def has_attachments(self) -> bool:
        return bool(self.attachments)

    @property
    def is_reply(self) -> bool:
        return bool(self.in_reply_to or self.references)

    @property
    def snippet(self) -> str:
        collapsed = " ".join(self.body_text.split())
        return collapsed[:160] + ("..." if len(collapsed) > 160 else "")

    def get_header(self, name: str, default: str = "") -> str:
        target = name.lower()
        for key, value in self.headers.items():
            if key.lower() == target:
                return value
        return default


@dataclass(slots=True)
class EmailThread:
    """Chronologically ordered collection of messages sharing a conversation."""

    thread_id: str
    subject: str
    messages: list[EmailMessage] = field(default_factory=list)
    participants: set[str] = field(default_factory=set)
    labels: set[str] = field(default_factory=set)
    metadata: dict[str, Any] = field(default_factory=dict)

    def add_message(self, message: EmailMessage) -> None:
        message.thread_id = self.thread_id
        self.messages.append(message)
        self.messages.sort(key=lambda m: (m.sent_at, m.message_id))
        self.participants.add(message.sender.address)
        for recipient in message.all_recipients:
            self.participants.add(recipient.address)

    @property
    def latest_message(self) -> EmailMessage | None:
        return self.messages[-1] if self.messages else None

    @property
    def message_count(self) -> int:
        return len(self.messages)


@dataclass(slots=True)
class DraftReply:
    """Prepared reply draft associated with an inbound message or thread."""

    draft_id: str
    thread_id: str
    in_reply_to: str
    recipients: tuple[EmailAddress, ...]
    subject: str
    body_text: str
    cc: tuple[EmailAddress, ...] = ()
    status: DraftStatus = DraftStatus.PENDING
    confidence: float = 0.0
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)
    metadata: dict[str, Any] = field(default_factory=dict)

    def mark_status(self, status: DraftStatus) -> None:
        self.status = status
        self.updated_at = utc_now()
