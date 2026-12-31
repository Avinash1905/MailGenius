"""Inbox search primitives and protocols for MailGenius."""

from mailgenius.search.base import (
    BaseSearchIndex,
    EmailDocument,
    SearchHit,
    SearchIndexProtocol,
    SearchQuery,
    SearchResponse,
    SearchSort,
)

__all__ = [
    "BaseSearchIndex",
    "EmailDocument",
    "SearchHit",
    "SearchIndexProtocol",
    "SearchQuery",
    "SearchResponse",
    "SearchSort",
]
