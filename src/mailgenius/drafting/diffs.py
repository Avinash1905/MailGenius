"""Draft revision history and diff tracker for MailGenius."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import difflib


@dataclass(frozen=True)
class DraftRevision:
    """Immutable snapshot of an email draft at a point in time."""

    version: int
    subject: str
    body: str
    author: str = "user"
    note: str = ""
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def word_count(self) -> int:
        return len(self.body.split())


@dataclass(frozen=True)
class WordChangeSummary:
    """Aggregate word-level additions, removals, and replacements."""

    added: int
    removed: int
    unchanged: int

    @property
    def net_delta(self) -> int:
        return self.added - self.removed


@dataclass(frozen=True)
class RevisionDiff:
    """Comparison between two draft revisions."""

    from_version: int
    to_version: int
    subject_changed: bool
    old_subject: str
    new_subject: str
    unified_diff: str
    word_changes: WordChangeSummary
    similarity: float
    inline_changes: tuple[str, ...] = ()

    @property
    def is_identical(self) -> bool:
        return not self.subject_changed and self.word_changes.added == 0 and self.word_changes.removed == 0


def compute_word_changes(old_text: str, new_text: str) -> WordChangeSummary:
    """Count word-level insertions, deletions, and unchanged tokens."""
    old_words = (old_text or "").split()
    new_words = (new_text or "").split()
    matcher = difflib.SequenceMatcher(a=old_words, b=new_words)
    added = removed = unchanged = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            unchanged += i2 - i1
        elif tag == "insert":
            added += j2 - j1
        elif tag == "delete":
            removed += i2 - i1
        elif tag == "replace":
            removed += i2 - i1
            added += j2 - j1
    return WordChangeSummary(added=added, removed=removed, unchanged=unchanged)


def _inline_markup(old_text: str, new_text: str) -> tuple[str, ...]:
    old_words = (old_text or "").split()
    new_words = (new_text or "").split()
    matcher = difflib.SequenceMatcher(a=old_words, b=new_words)
    chunks: list[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        if tag in ("delete", "replace"):
            chunks.append(f"-{' '.join(old_words[i1:i2])}")
        if tag in ("insert", "replace"):
            chunks.append(f"+{' '.join(new_words[j1:j2])}")
    return tuple(chunks)


def diff_revisions(before: DraftRevision, after: DraftRevision) -> RevisionDiff:
    """Compute a unified diff and metrics between two DraftRevision snapshots."""
    old_lines = before.body.splitlines(keepends=True)
    new_lines = after.body.splitlines(keepends=True)
    unified = "".join(
        difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=f"v{before.version}",
            tofile=f"v{after.version}",
            n=2,
        )
    )
    similarity = round(difflib.SequenceMatcher(a=before.body, b=after.body).ratio(), 4)
    return RevisionDiff(
        from_version=before.version,
        to_version=after.version,
        subject_changed=before.subject != after.subject,
        old_subject=before.subject,
        new_subject=after.subject,
        unified_diff=unified,
        word_changes=compute_word_changes(before.body, after.body),
        similarity=similarity,
        inline_changes=_inline_markup(before.body, after.body),
    )


class DraftHistory:
    """Maintains an append-only revision log for a single email draft."""

    def __init__(self, draft_id: str) -> None:
        self.draft_id = draft_id
        self._revisions: list[DraftRevision] = []

    def commit(self, *, subject: str, body: str, author: str = "user", note: str = "") -> DraftRevision:
        """Record a new draft revision and return it."""
        version = len(self._revisions) + 1
        revision = DraftRevision(version=version, subject=subject, body=body, author=author, note=note)
        self._revisions.append(revision)
        return revision

    @property
    def latest(self) -> DraftRevision | None:
        return self._revisions[-1] if self._revisions else None

    @property
    def count(self) -> int:
        return len(self._revisions)

    def get(self, version: int) -> DraftRevision:
        if version < 1 or version > len(self._revisions):
            raise IndexError(f"Revision v{version} does not exist (available: 1..{len(self._revisions)})")
        return self._revisions[version - 1]

    def list_revisions(self) -> tuple[DraftRevision, ...]:
        return tuple(self._revisions)

    def diff(self, from_version: int, to_version: int) -> RevisionDiff:
        """Compute diff between two revision numbers (1-indexed)."""
        return diff_revisions(self.get(from_version), self.get(to_version))

    def rollback(self, target_version: int, *, author: str = "user") -> DraftRevision:
        """Restore an older revision by appending a new snapshot with its contents."""
        target = self.get(target_version)
        return self.commit(
            subject=target.subject,
            body=target.body,
            author=author,
            note=f"Rollback to v{target_version}",
        )
