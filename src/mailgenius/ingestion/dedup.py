"""Message-ID and canonical content-fingerprint deduplicator."""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass

from mailgenius.core.cache import content_fingerprint
from mailgenius.core.models import EmailMessage
from mailgenius.core.utils import normalize_message_id, normalize_subject


def compute_message_fingerprint(message: EmailMessage) -> str:
    """Compute a stable content fingerprint independent of delivery headers."""
    return content_fingerprint(
        {
            "sender": message.sender.address,
            "subject": normalize_subject(message.subject).lower(),
            "body": " ".join(message.body_text.lower().split())[:2000],
            "sent_bucket": message.sent_at.strftime("%Y-%m-%dT%H:%M"),
            "attachments": sorted(att.sha256 or att.filename for att in message.attachments),
        }
    )


@dataclass(frozen=True, slots=True)
class DedupDecision:
    """Outcome of checking a message against seen IDs and fingerprints."""

    is_duplicate: bool
    reason: str = ""
    message_id: str = ""
    fingerprint: str = ""


@dataclass(slots=True)
class DedupStats:
    """Counters summarizing deduplication throughput."""

    inspected: int = 0
    accepted: int = 0
    duplicates_by_id: int = 0
    duplicates_by_fingerprint: int = 0

    @property
    def duplicate_total(self) -> int:
        return self.duplicates_by_id + self.duplicates_by_fingerprint


class MessageDeduplicator:
    """Bounded LRU deduplicator using Message-ID and content fingerprinting."""

    def __init__(
        self,
        *,
        window_size: int = 10_000,
        check_fingerprint: bool = True,
    ) -> None:
        if window_size <= 0:
            raise ValueError("window_size must be positive")
        self.window_size = window_size
        self.check_fingerprint = check_fingerprint
        self._lock = threading.Lock()
        self._seen_ids: OrderedDict[str, None] = OrderedDict()
        self._seen_fingerprints: OrderedDict[str, None] = OrderedDict()
        self._stats = DedupStats()

    def check_and_record(self, message: EmailMessage) -> DedupDecision:
        """Inspect ``message``, mark it seen if unique, and return a decision."""
        msg_id = normalize_message_id(message.message_id)
        fingerprint = compute_message_fingerprint(message) if self.check_fingerprint else ""

        with self._lock:
            self._stats.inspected += 1

            if msg_id and msg_id in self._seen_ids:
                self._seen_ids.move_to_end(msg_id)
                self._stats.duplicates_by_id += 1
                return DedupDecision(
                    is_duplicate=True,
                    reason="message_id",
                    message_id=msg_id,
                    fingerprint=fingerprint,
                )

            if self.check_fingerprint and fingerprint in self._seen_fingerprints:
                self._seen_fingerprints.move_to_end(fingerprint)
                self._stats.duplicates_by_fingerprint += 1
                return DedupDecision(
                    is_duplicate=True,
                    reason="content_fingerprint",
                    message_id=msg_id,
                    fingerprint=fingerprint,
                )

            if msg_id:
                self._record(self._seen_ids, msg_id)
            if self.check_fingerprint and fingerprint:
                self._record(self._seen_fingerprints, fingerprint)
            self._stats.accepted += 1
            return DedupDecision(
                is_duplicate=False,
                message_id=msg_id,
                fingerprint=fingerprint,
            )

    def is_duplicate(self, message: EmailMessage) -> bool:
        """Return True if the message is already known without recording it."""
        msg_id = normalize_message_id(message.message_id)
        fingerprint = compute_message_fingerprint(message) if self.check_fingerprint else ""
        with self._lock:
            if msg_id and msg_id in self._seen_ids:
                return True
            if self.check_fingerprint and fingerprint in self._seen_fingerprints:
                return True
            return False

    def filter_unique(self, messages: Iterable[EmailMessage]) -> list[EmailMessage]:
        """Return only first-seen messages in original iteration order."""
        return [msg for msg in messages if not self.check_and_record(msg).is_duplicate]

    def stats(self) -> DedupStats:
        with self._lock:
            return DedupStats(
                inspected=self._stats.inspected,
                accepted=self._stats.accepted,
                duplicates_by_id=self._stats.duplicates_by_id,
                duplicates_by_fingerprint=self._stats.duplicates_by_fingerprint,
            )

    def clear(self) -> None:
        with self._lock:
            self._seen_ids.clear()
            self._seen_fingerprints.clear()
            self._stats = DedupStats()

    def _record(self, store: OrderedDict[str, None], key: str) -> None:
        if key in store:
            store.move_to_end(key)
        store[key] = None
        while len(store) > self.window_size:
            store.popitem(last=False)
