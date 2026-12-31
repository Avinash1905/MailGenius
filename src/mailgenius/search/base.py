"""Core dataclasses, protocols, and base class for MailGenius inbox search."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Mapping, Protocol, Sequence, runtime_checkable


class SearchSort(str, Enum):
    """Supported result ordering strategies."""

    RELEVANCE = "relevance"
    NEWEST = "newest"
    OLDEST = "oldest"


@dataclass(frozen=True)
class EmailDocument:
    """Indexable representation of a single email message."""

    doc_id: str
    thread_id: str
    subject: str
    body: str
    sender: str
    recipients: tuple[str, ...]
    timestamp: datetime
    cc: tuple[str, ...] = ()
    labels: frozenset[str] = field(default_factory=frozenset)
    has_attachments: bool = False
    is_unread: bool = False
    headers: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.timestamp.tzinfo is None:
            object.__setattr__(self, "timestamp", self.timestamp.replace(tzinfo=timezone.utc))

    @property
    def full_text(self) -> str:
        """Return concatenated searchable text across headers and body."""
        return f"{self.subject}\n{self.sender}\n{' '.join(self.recipients)}\n{self.body}"

    def field_map(self) -> dict[str, str]:
        """Return normalized field name to text mapping for multi-field indexing."""
        return {
            "subject": self.subject,
            "body": self.body,
            "from": self.sender,
            "to": " ".join(self.recipients),
            "cc": " ".join(self.cc),
            "labels": " ".join(sorted(self.labels)),
        }


@dataclass(frozen=True)
class SearchQuery:
    """Structured search request passed to search backends."""

    text: str
    top_k: int = 10
    offset: int = 0
    sort: SearchSort = SearchSort.RELEVANCE
    filters: Mapping[str, Any] = field(default_factory=dict)
    include_snippets: bool = True

    def __post_init__(self) -> None:
        if self.top_k < 0:
            raise ValueError("top_k must be non-negative")
        if self.offset < 0:
            raise ValueError("offset must be non-negative")


@dataclass(frozen=True)
class SearchHit:
    """Single scored document returned from a search query."""

    doc_id: str
    score: float
    document: EmailDocument | None = None
    snippet: str = ""
    source: str = ""
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SearchResponse:
    """Search result envelope including total matches and hits."""

    query: str
    total_matches: int
    hits: tuple[SearchHit, ...]
    took_ms: float = 0.0
    facets: Mapping[str, Sequence[tuple[str, int]]] = field(default_factory=dict)


@runtime_checkable
class SearchIndexProtocol(Protocol):
    """Protocol implemented by lexical, vector, and hybrid search indexes."""

    def add(self, document: EmailDocument) -> None:
        """Add or replace a single document in the index."""

    def remove(self, doc_id: str) -> bool:
        """Delete a document by ID; return True if it existed."""

    def search(self, query: SearchQuery) -> SearchResponse:
        """Execute a search query and return scored hits."""

    def __len__(self) -> int:
        """Return the number of indexed documents."""


class BaseSearchIndex(ABC):
    """Abstract base index providing batch indexing and document storage helpers."""

    def __init__(self) -> None:
        self._documents: dict[str, EmailDocument] = {}

    def add_many(self, documents: Sequence[EmailDocument]) -> int:
        """Index multiple documents and return count added."""
        for doc in documents:
            self.add(doc)
        return len(documents)

    def get(self, doc_id: str) -> EmailDocument | None:
        """Retrieve a stored EmailDocument by ID."""
        return self._documents.get(doc_id)

    def clear(self) -> None:
        """Remove all indexed documents."""
        self._documents.clear()

    @abstractmethod
    def add(self, document: EmailDocument) -> None:
        """Add or replace a single document."""

    @abstractmethod
    def remove(self, doc_id: str) -> bool:
        """Remove a document by ID."""

    @abstractmethod
    def search(self, query: SearchQuery) -> SearchResponse:
        """Run a search query against the index."""

    def __len__(self) -> int:
        return len(self._documents)

    def __contains__(self, doc_id: object) -> bool:
        return isinstance(doc_id, str) and doc_id in self._documents
