"""Core drafting engine protocol, base class, and data contracts."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import time
from typing import Any, Mapping, Protocol, runtime_checkable


class DraftTone(str, Enum):
    """Supported tone presets for generated email drafts."""

    PROFESSIONAL = "professional"
    FRIENDLY = "friendly"
    CONCISE = "concise"
    FORMAL = "formal"
    EMPATHETIC = "empathetic"
    ASSERTIVE = "assertive"


class DraftStatus(str, Enum):
    """Lifecycle status of a draft generation response."""

    DRAFT = "draft"
    NEEDS_REVIEW = "needs_review"
    READY = "ready"
    FALLBACK = "fallback"
    FAILED = "failed"


class DraftError(Exception):
    """Base exception for drafting failures."""


class DraftValidationError(DraftError):
    """Raised when a DraftRequest fails pre-generation validation."""


class DraftGenerationError(DraftError):
    """Raised when a drafting backend fails to produce content."""


@dataclass(frozen=True)
class ThreadMessage:
    """Single message within an email thread used as drafting context."""

    sender: str
    recipients: tuple[str, ...]
    subject: str
    body: str
    sent_at: datetime | None = None
    message_id: str = ""


@dataclass(frozen=True)
class DraftContext:
    """Contextual metadata supplied alongside a drafting request."""

    thread: tuple[ThreadMessage, ...] = ()
    sender_name: str = ""
    sender_email: str = ""
    recipient_name: str = ""
    language: str = "en"
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @property
    def latest_message(self) -> ThreadMessage | None:
        return self.thread[-1] if self.thread else None


@dataclass(frozen=True)
class DraftRequest:
    """Input specification for generating an email reply or new message."""

    instruction: str
    subject: str = ""
    tone: DraftTone = DraftTone.PROFESSIONAL
    max_words: int = 250
    include_signature: bool = True
    context: DraftContext = field(default_factory=DraftContext)
    extra: Mapping[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        """Validate request invariants before invoking a drafting backend."""
        if not self.instruction or not self.instruction.strip():
            raise DraftValidationError("Draft instruction must not be empty")
        if self.max_words < 10 or self.max_words > 2000:
            raise DraftValidationError(f"max_words must be between 10 and 2000, got {self.max_words}")


@dataclass(frozen=True)
class DraftResponse:
    """Structured output returned by any MailGenius drafting engine."""

    subject: str
    body: str
    tone: DraftTone
    status: DraftStatus = DraftStatus.DRAFT
    engine_name: str = ""
    latency_ms: float = 0.0
    warnings: tuple[str, ...] = ()
    generated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @property
    def word_count(self) -> int:
        return len(self.body.split())

    def with_warning(self, warning: str) -> "DraftResponse":
        return DraftResponse(
            subject=self.subject,
            body=self.body,
            tone=self.tone,
            status=self.status,
            engine_name=self.engine_name,
            latency_ms=self.latency_ms,
            warnings=(*self.warnings, warning),
            generated_at=self.generated_at,
            metadata=self.metadata,
        )


@runtime_checkable
class DraftEngine(Protocol):
    """Structural interface implemented by all MailGenius drafting engines."""

    name: str

    def generate(self, request: DraftRequest) -> DraftResponse:
        """Produce a drafted email matching the supplied request."""
        ...


class BaseDraftEngine(ABC):
    """Abstract base class adding validation, subject defaulting, and timing."""

    name: str = "base"

    def generate(self, request: DraftRequest) -> DraftResponse:
        request.validate()
        started = time.perf_counter()
        try:
            response = self._generate_impl(request)
        except DraftError:
            raise
        except Exception as exc:
            raise DraftGenerationError(f"{self.name} failed: {exc}") from exc

        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        subject = response.subject or self._default_subject(request)
        warnings = list(response.warnings)
        if response.word_count > request.max_words:
            warnings.append(f"Draft exceeds max_words ({response.word_count} > {request.max_words})")

        return DraftResponse(
            subject=subject,
            body=response.body,
            tone=response.tone,
            status=response.status,
            engine_name=response.engine_name or self.name,
            latency_ms=elapsed_ms,
            warnings=tuple(warnings),
            generated_at=response.generated_at,
            metadata=response.metadata,
        )

    def _default_subject(self, request: DraftRequest) -> str:
        if request.subject:
            return request.subject
        latest = request.context.latest_message
        if latest and latest.subject:
            return latest.subject if latest.subject.lower().startswith("re:") else f"Re: {latest.subject}"
        return "Follow-up"

    @abstractmethod
    def _generate_impl(self, request: DraftRequest) -> DraftResponse:
        """Subclasses implement concrete draft generation logic here."""
