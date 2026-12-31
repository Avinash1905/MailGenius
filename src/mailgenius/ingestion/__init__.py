"""Email ingestion sources, parsers, sanitizers, deduplicators, and threaders."""

from __future__ import annotations

from mailgenius.ingestion.base import (
    BaseMailSource,
    IngestionBatch,
    MailSource,
    SyncCursor,
)

__all__ = [
    "BaseMailSource",
    "IngestionBatch",
    "MailSource",
    "SyncCursor",
]
