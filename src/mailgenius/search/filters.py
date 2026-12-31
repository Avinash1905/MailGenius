"""Composable filter AST and predicate compiler for EmailDocument filtering."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Iterable, Sequence

from mailgenius.search.base import EmailDocument

FilterPredicate = Callable[[EmailDocument], bool]


class FilterNode:
    """Base node in the email search filter AST."""

    def compile(self) -> FilterPredicate:
        """Compile this node into a callable EmailDocument predicate."""
        raise NotImplementedError

    def __and__(self, other: "FilterNode") -> "AndFilter":
        return AndFilter((self, other))

    def __or__(self, other: "FilterNode") -> "OrFilter":
        return OrFilter((self, other))

    def __invert__(self) -> "NotFilter":
        return NotFilter(self)


@dataclass(frozen=True)
class MatchAllFilter(FilterNode):
    """Identity filter matching every document."""

    def compile(self) -> FilterPredicate:
        return lambda _doc: True


@dataclass(frozen=True)
class AndFilter(FilterNode):
    """Logical conjunction of child filter nodes."""

    children: tuple[FilterNode, ...]

    def compile(self) -> FilterPredicate:
        preds = tuple(child.compile() for child in self.children)
        return lambda doc: all(pred(doc) for pred in preds)


@dataclass(frozen=True)
class OrFilter(FilterNode):
    """Logical disjunction of child filter nodes."""

    children: tuple[FilterNode, ...]

    def compile(self) -> FilterPredicate:
        preds = tuple(child.compile() for child in self.children)
        if not preds:
            return lambda _doc: False
        return lambda doc: any(pred(doc) for pred in preds)


@dataclass(frozen=True)
class NotFilter(FilterNode):
    """Logical negation of a child filter node."""

    child: FilterNode

    def compile(self) -> FilterPredicate:
        pred = self.child.compile()
        return lambda doc: not pred(doc)


@dataclass(frozen=True)
class SenderFilter(FilterNode):
    """Match emails whose sender contains the given address or domain substring."""

    value: str

    def compile(self) -> FilterPredicate:
        needle = self.value.strip().lower()
        return lambda doc: needle in doc.sender.lower()


@dataclass(frozen=True)
class RecipientFilter(FilterNode):
    """Match emails where any To or Cc recipient contains value."""

    value: str

    def compile(self) -> FilterPredicate:
        needle = self.value.strip().lower()
        return lambda doc: any(needle in addr.lower() for addr in (doc.recipients + doc.cc))


@dataclass(frozen=True)
class LabelFilter(FilterNode):
    """Match emails carrying the specified label (case-insensitive)."""

    label: str

    def compile(self) -> FilterPredicate:
        target = self.label.strip().lower()
        return lambda doc: any(lbl.lower() == target for lbl in doc.labels)


@dataclass(frozen=True)
class HasAttachmentFilter(FilterNode):
    """Match emails by attachment presence."""

    expected: bool = True

    def compile(self) -> FilterPredicate:
        return lambda doc: doc.has_attachments is self.expected


@dataclass(frozen=True)
class UnreadFilter(FilterNode):
    """Match emails by unread state."""

    expected: bool = True

    def compile(self) -> FilterPredicate:
        return lambda doc: doc.is_unread is self.expected


@dataclass(frozen=True)
class DateRangeFilter(FilterNode):
    """Match emails with timestamps within [after, before]."""

    after: datetime | None = None
    before: datetime | None = None

    def compile(self) -> FilterPredicate:
        lower = _ensure_utc(self.after) if self.after is not None else None
        upper = _ensure_utc(self.before) if self.before is not None else None

        def _check(doc: EmailDocument) -> bool:
            ts = _ensure_utc(doc.timestamp)
            if lower is not None and ts < lower:
                return False
            if upper is not None and ts > upper:
                return False
            return True

        return _check


@dataclass(frozen=True)
class SubjectContainsFilter(FilterNode):
    """Match emails whose subject contains a substring (case-insensitive)."""

    text: str

    def compile(self) -> FilterPredicate:
        needle = self.text.strip().lower()
        return lambda doc: needle in doc.subject.lower()


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class FilterCompiler:
    """Helper compiling FilterNode trees and applying them to document collections."""

    def compile(self, node: FilterNode | None) -> FilterPredicate:
        """Compile node (or MatchAllFilter when None) to a predicate."""
        if node is None:
            return MatchAllFilter().compile()
        return node.compile()

    def apply(self, node: FilterNode | None, documents: Iterable[EmailDocument]) -> list[EmailDocument]:
        """Return documents satisfying node."""
        predicate = self.compile(node)
        return [doc for doc in documents if predicate(doc)]

    @staticmethod
    def combine_and(nodes: Sequence[FilterNode]) -> FilterNode:
        """Collapse zero, one, or many filter nodes into an AND node."""
        if not nodes:
            return MatchAllFilter()
        if len(nodes) == 1:
            return nodes[0]
        return AndFilter(tuple(nodes))
