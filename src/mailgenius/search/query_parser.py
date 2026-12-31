"""Parser for Gmail-style inbox search queries with structured operators."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone

from mailgenius.search.filters import (
    DateRangeFilter,
    FilterCompiler,
    FilterNode,
    HasAttachmentFilter,
    LabelFilter,
    NotFilter,
    RecipientFilter,
    SenderFilter,
    SubjectContainsFilter,
    UnreadFilter,
)

_TOKEN_RE = re.compile(
    r'(?P<neg>-)?(?P<key>[a-zA-Z_]+):(?:"(?P<qval>[^"]*)"|(?P<val>\S+))|'
    r'"(?P<phrase>[^"]*)"|'
    r'(?P<negword>-\S+)|'
    r'(?P<word>\S+)'
)


def _parse_iso_datetime(value: str, *, end_of_day: bool = False) -> datetime | None:
    raw = value.strip()
    try:
        if len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
            base = datetime.strptime(raw, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            if end_of_day:
                return base.replace(hour=23, minute=59, second=59)
            return base
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


@dataclass(frozen=True)
class ParsedQuery:
    """Structured representation produced by QueryParser.parse."""

    raw_query: str
    text: str
    filter_ast: FilterNode
    phrases: tuple[str, ...] = ()
    excluded_terms: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


class QueryParser:
    """Parse structured email search operators into text terms and a FilterNode AST."""

    def parse(self, raw_query: str) -> ParsedQuery:
        """Parse a user query such as `from:alice@acme.com has:attachment budget`."""
        terms: list[str] = []
        phrases: list[str] = []
        excluded: list[str] = []
        filters: list[FilterNode] = []
        warnings: list[str] = []

        for match in _TOKEN_RE.finditer(raw_query or ""):
            key = match.group("key")
            if key:
                negated = bool(match.group("neg"))
                val = match.group("qval") if match.group("qval") is not None else match.group("val")
                node, warning = self._compile_operator(key.lower(), val)
                if warning:
                    warnings.append(warning)
                if node is not None:
                    filters.append(NotFilter(node) if negated else node)
                continue

            phrase = match.group("phrase")
            if phrase is not None:
                if phrase.strip():
                    phrases.append(phrase.strip())
                    terms.append(phrase.strip())
                continue

            negword = match.group("negword")
            if negword is not None:
                term = negword[1:].strip()
                if term:
                    excluded.append(term)
                continue

            word = match.group("word")
            if word:
                terms.append(word)

        ast = FilterCompiler.combine_and(filters)
        return ParsedQuery(
            raw_query=raw_query,
            text=" ".join(terms).strip(),
            filter_ast=ast,
            phrases=tuple(phrases),
            excluded_terms=tuple(excluded),
            warnings=tuple(warnings),
        )

    def _compile_operator(self, key: str, value: str) -> tuple[FilterNode | None, str | None]:
        val = value.strip()
        if not val:
            return None, f"Empty value for operator '{key}:'"

        if key == "from":
            return SenderFilter(val), None
        if key in {"to", "cc", "recipient"}:
            return RecipientFilter(val), None
        if key in {"label", "in", "tag"}:
            return LabelFilter(val), None
        if key == "subject":
            return SubjectContainsFilter(val), None
        if key == "has":
            low = val.lower()
            if low in {"attachment", "attachments", "file"}:
                return HasAttachmentFilter(True), None
            return None, f"Unsupported has: value '{val}'"
        if key == "is":
            low = val.lower()
            if low == "unread":
                return UnreadFilter(True), None
            if low == "read":
                return UnreadFilter(False), None
            return None, f"Unsupported is: value '{val}'"
        if key == "after":
            dt = _parse_iso_datetime(val, end_of_day=False)
            if dt is None:
                return None, f"Invalid after: date '{val}'"
            return DateRangeFilter(after=dt), None
        if key == "before":
            dt = _parse_iso_datetime(val, end_of_day=True)
            if dt is None:
                return None, f"Invalid before: date '{val}'"
            return DateRangeFilter(before=dt), None
        return None, f"Unknown operator '{key}:'"
