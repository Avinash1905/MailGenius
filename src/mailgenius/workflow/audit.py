"""Tamper-evident append-only audit log using SHA-256 hash chaining."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping

GENESIS_HASH = "0" * 64


@dataclass(frozen=True)
class AuditRecord:
    """Single immutable audit entry linked to its predecessor by SHA-256."""

    sequence: int
    timestamp: str
    actor: str
    action: str
    resource: str
    workspace_id: str
    details: dict[str, Any] = field(default_factory=dict)
    prev_hash: str = GENESIS_HASH
    entry_hash: str = ""

    def canonical_payload(self) -> str:
        """Return deterministic JSON representation excluding entry_hash."""
        payload = {
            "sequence": self.sequence,
            "timestamp": self.timestamp,
            "actor": self.actor,
            "action": self.action,
            "resource": self.resource,
            "workspace_id": self.workspace_id,
            "details": self.details,
            "prev_hash": self.prev_hash,
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"))

    def compute_hash(self) -> str:
        """Compute the SHA-256 digest of the canonical record payload."""
        return hashlib.sha256(self.canonical_payload().encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class IntegrityReport:
    """Verification outcome for an audit log hash chain."""

    valid: bool
    checked_count: int
    broken_at: int | None = None
    reason: str = ""


class HashChainedAuditLog:
    """In-memory tamper-evident audit log with integrity checking and JSONL export."""

    def __init__(self) -> None:
        self._records: list[AuditRecord] = []

    def append(
        self,
        *,
        actor: str,
        action: str,
        resource: str,
        workspace_id: str = "default",
        details: Mapping[str, Any] | None = None,
        timestamp: datetime | None = None,
    ) -> AuditRecord:
        """Append a new chained audit record and return it."""
        ts = timestamp or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        prev_hash = self._records[-1].entry_hash if self._records else GENESIS_HASH
        sequence = len(self._records)
        draft = AuditRecord(
            sequence=sequence,
            timestamp=ts.isoformat(),
            actor=actor,
            action=action,
            resource=resource,
            workspace_id=workspace_id,
            details=dict(details or {}),
            prev_hash=prev_hash,
        )
        final_hash = draft.compute_hash()
        record = AuditRecord(
            sequence=draft.sequence,
            timestamp=draft.timestamp,
            actor=draft.actor,
            action=draft.action,
            resource=draft.resource,
            workspace_id=draft.workspace_id,
            details=draft.details,
            prev_hash=draft.prev_hash,
            entry_hash=final_hash,
        )
        self._records.append(record)
        return record

    def verify(self) -> IntegrityReport:
        """Recompute and validate every link in the hash chain."""
        expected_prev = GENESIS_HASH
        for idx, record in enumerate(self._records):
            if record.sequence != idx:
                return IntegrityReport(
                    valid=False,
                    checked_count=idx,
                    broken_at=idx,
                    reason=f"sequence mismatch: expected {idx}, got {record.sequence}",
                )
            if record.prev_hash != expected_prev:
                return IntegrityReport(
                    valid=False,
                    checked_count=idx,
                    broken_at=idx,
                    reason="prev_hash link mismatch",
                )
            recomputed = record.compute_hash()
            if record.entry_hash != recomputed:
                return IntegrityReport(
                    valid=False,
                    checked_count=idx,
                    broken_at=idx,
                    reason="entry_hash digest mismatch",
                )
            expected_prev = record.entry_hash
        return IntegrityReport(valid=True, checked_count=len(self._records), reason="ok")

    def query(
        self,
        *,
        actor: str | None = None,
        action: str | None = None,
        workspace_id: str | None = None,
    ) -> list[AuditRecord]:
        """Filter audit records by exact actor, action, and/or workspace_id."""
        results = self._records
        if actor is not None:
            results = [r for r in results if r.actor == actor]
        if action is not None:
            results = [r for r in results if r.action == action]
        if workspace_id is not None:
            results = [r for r in results if r.workspace_id == workspace_id]
        return list(results)

    def to_jsonl(self) -> str:
        """Serialize the audit log to newline-delimited JSON."""
        lines = []
        for record in self._records:
            obj = {
                "sequence": record.sequence,
                "timestamp": record.timestamp,
                "actor": record.actor,
                "action": record.action,
                "resource": record.resource,
                "workspace_id": record.workspace_id,
                "details": record.details,
                "prev_hash": record.prev_hash,
                "entry_hash": record.entry_hash,
            }
            lines.append(json.dumps(obj, sort_keys=True))
        return "\n".join(lines) + ("\n" if lines else "")

    def __len__(self) -> int:
        return len(self._records)
