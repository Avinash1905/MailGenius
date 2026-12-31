"""Facet aggregation and query-term snippet highlighting for email search."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Iterable, Sequence

from mailgenius.search.base import EmailDocument


@dataclass(frozen=True)
class FacetBucket:
    """Single value-count entry inside a facet distribution."""

    value: str
    count: int


@dataclass(frozen=True)
class FacetResult:
    """Aggregated facet buckets computed over a set of matching emails."""

    total_documents: int
    senders: tuple[FacetBucket, ...]
    domains: tuple[FacetBucket, ...]
    labels: tuple[FacetBucket, ...]
    months: tuple[FacetBucket, ...]
    has_attachments: tuple[FacetBucket, ...]
    unread_state: tuple[FacetBucket, ...]

    def as_dict(self) -> dict[str, list[tuple[str, int]]]:
        """Convert facets into a JSON-friendly mapping."""
        return {
            "senders": [(b.value, b.count) for b in self.senders],
            "domains": [(b.value, b.count) for b in self.domains],
            "labels": [(b.value, b.count) for b in self.labels],
            "months": [(b.value, b.count) for b in self.months],
            "has_attachments": [(b.value, b.count) for b in self.has_attachments],
            "unread_state": [(b.value, b.count) for b in self.unread_state],
        }


class FacetAggregator:
    """Compute sender, domain, label, time, and flag facets from documents."""

    def __init__(self, *, max_buckets: int = 10) -> None:
        self.max_buckets = max(1, max_buckets)

    def aggregate(self, documents: Iterable[EmailDocument]) -> FacetResult:
        """Aggregate facet counts across all supplied EmailDocuments."""
        senders: Counter[str] = Counter()
        domains: Counter[str] = Counter()
        labels: Counter[str] = Counter()
        months: Counter[str] = Counter()
        attachments: Counter[str] = Counter()
        unread: Counter[str] = Counter()
        total = 0

        for doc in documents:
            total += 1
            senders[doc.sender.lower()] += 1
            domains[self._extract_domain(doc.sender)] += 1
            for lbl in doc.labels:
                labels[lbl.lower()] += 1
            months[doc.timestamp.strftime("%Y-%m")] += 1
            attachments["true" if doc.has_attachments else "false"] += 1
            unread["unread" if doc.is_unread else "read"] += 1

        return FacetResult(
            total_documents=total,
            senders=self._top(senders),
            domains=self._top(domains),
            labels=self._top(labels),
            months=tuple(FacetBucket(k, months[k]) for k in sorted(months, reverse=True)[: self.max_buckets]),
            has_attachments=self._top(attachments),
            unread_state=self._top(unread),
        )

    def _top(self, counter: Counter[str]) -> tuple[FacetBucket, ...]:
        items = sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[: self.max_buckets]
        return tuple(FacetBucket(value=k, count=v) for k, v in items)

    @staticmethod
    def _extract_domain(address: str) -> str:
        if "<" in address and ">" in address:
            address = address.split("<", 1)[1].split(">", 1)[0]
        if "@" in address:
            return address.rsplit("@", 1)[1].strip().lower()
        return address.strip().lower()


class SnippetHighlighter:
    """Extract compact context windows and highlight matched query terms."""

    def __init__(
        self,
        *,
        window_size: int = 160,
        open_tag: str = "<mark>",
        close_tag: str = "</mark>",
    ) -> None:
        self.window_size = max(20, window_size)
        self.open_tag = open_tag
        self.close_tag = close_tag

    def highlight(self, text: str, query_terms: Sequence[str]) -> str:
        """Return a trimmed snippet with matching terms wrapped in highlight tags."""
        clean = " ".join(text.split())
        if not clean:
            return ""
        terms = sorted({t.strip() for t in query_terms if t.strip()}, key=len, reverse=True)
        if not terms:
            return clean[: self.window_size] + ("..." if len(clean) > self.window_size else "")

        pattern = re.compile(
            "(" + "|".join(re.escape(term) for term in terms) + ")",
            re.IGNORECASE,
        )
        first = pattern.search(clean)
        if first is None or len(clean) <= self.window_size:
            snippet = clean[: self.window_size]
            suffix = "..." if len(clean) > self.window_size else ""
            return pattern.sub(lambda m: f"{self.open_tag}{m.group(0)}{self.close_tag}", snippet) + suffix

        start = max(0, first.start() - self.window_size // 3)
        end = min(len(clean), start + self.window_size)
        if start > 0:
            next_space = clean.find(" ", start)
            if 0 < next_space < first.start():
                start = next_space + 1
        if end < len(clean):
            prev_space = clean.rfind(" ", first.end(), end)
            if prev_space > first.end():
                end = prev_space

        window = clean[start:end].strip()
        highlighted = pattern.sub(lambda m: f"{self.open_tag}{m.group(0)}{self.close_tag}", window)
        prefix = "..." if start > 0 else ""
        suffix = "..." if end < len(clean) else ""
        return f"{prefix}{highlighted}{suffix}"
