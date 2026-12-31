"""Protocols and base classes for MailGenius ingestion sources."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol, Self, runtime_checkable

from mailgenius.core.models import EmailMessage, utc_now


@dataclass(slots=True)
class SyncCursor:
    """Opaque checkpoint state used for incremental mailbox syncing."""

    source_name: str
    position: str = ""
    uid_validity: int = 0
    last_uid: int = 0
    updated_at: datetime = field(default_factory=utc_now)
    metadata: dict[str, Any] = field(default_factory=dict)

    def advance(
        self,
        *,
        position: str | None = None,
        last_uid: int | None = None,
        uid_validity: int | None = None,
    ) -> None:
        if position is not None:
            self.position = position
        if last_uid is not None:
            self.last_uid = max(self.last_uid, last_uid)
        if uid_validity is not None:
            self.uid_validity = uid_validity
        self.updated_at = utc_now()

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_name": self.source_name,
            "position": self.position,
            "uid_validity": self.uid_validity,
            "last_uid": self.last_uid,
            "updated_at": self.updated_at.isoformat(),
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SyncCursor:
        updated_raw = data.get("updated_at")
        updated_at = datetime.fromisoformat(updated_raw) if isinstance(updated_raw, str) else utc_now()
        return cls(
            source_name=str(data.get("source_name", "unknown")),
            position=str(data.get("position", "")),
            uid_validity=int(data.get("uid_validity", 0)),
            last_uid=int(data.get("last_uid", 0)),
            updated_at=updated_at,
            metadata=dict(data.get("metadata", {})),
        )


@dataclass(slots=True)
class IngestionBatch:
    """Container pairing ingested messages with errors and the updated cursor."""

    messages: list[EmailMessage] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    cursor: SyncCursor | None = None
    skipped_count: int = 0

    @property
    def count(self) -> int:
        return len(self.messages)

    @property
    def has_errors(self) -> bool:
        return bool(self.errors)


@runtime_checkable
class MailSource(Protocol):
    """Structural protocol implemented by all inbound mail sources."""

    @property
    def source_name(self) -> str: ...

    def fetch(self, *, cursor: SyncCursor | None = None, limit: int = 100) -> IngestionBatch: ...

    def iter_messages(self, *, cursor: SyncCursor | None = None, batch_size: int = 50) -> Iterator[EmailMessage]: ...


class BaseMailSource(ABC):
    """Abstract base class providing lifecycle hooks and batched iteration."""

    def __init__(self, name: str) -> None:
        if not name.strip():
            raise ValueError("Mail source name must be non-empty")
        self._source_name = name.strip()
        self._opened = False

    @property
    def source_name(self) -> str:
        return self._source_name

    @property
    def is_open(self) -> bool:
        return self._opened

    def open(self) -> None:
        """Open any underlying file handle or network session."""
        self._opened = True

    def close(self) -> None:
        """Release underlying resources held by the source."""
        self._opened = False

    def __enter__(self) -> Self:
        self.open()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    @abstractmethod
    def fetch(self, *, cursor: SyncCursor | None = None, limit: int = 100) -> IngestionBatch:
        """Fetch up to ``limit`` messages starting after ``cursor``."""

    def iter_messages(
        self,
        *,
        cursor: SyncCursor | None = None,
        batch_size: int = 50,
    ) -> Iterator[EmailMessage]:
        """Yield messages continuously across successive ``fetch`` batches."""
        if batch_size <= 0:
            raise ValueError("batch_size must be positive")
        current = cursor
        while True:
            batch = self.fetch(cursor=current, limit=batch_size)
            if not batch.messages:
                break
            yield from batch.messages
            if len(batch.messages) < batch_size:
                break
            current = batch.cursor
