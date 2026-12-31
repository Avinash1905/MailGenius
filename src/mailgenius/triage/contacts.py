"""Sender frequency tracker and contact relationship graph for triage."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
import math
from typing import Iterable, Sequence


def _normalize_email(address: str) -> str:
    cleaned = (address or "").strip().lower()
    if "<" in cleaned and ">" in cleaned:
        cleaned = cleaned.split("<", 1)[1].split(">", 1)[0].strip()
    return cleaned


@dataclass(frozen=True)
class InteractionEvent:
    """Recorded email interaction between sender and recipients."""

    sender: str
    recipients: tuple[str, ...]
    timestamp: datetime
    thread_id: str = ""
    cc: tuple[str, ...] = ()


@dataclass
class ContactStats:
    """Aggregate communication statistics for a single email address."""

    address: str
    sent_count: int = 0
    received_count: int = 0
    cc_count: int = 0
    last_seen: datetime | None = None
    first_seen: datetime | None = None
    threads: set[str] = field(default_factory=set)

    @property
    def total_interactions(self) -> int:
        return self.sent_count + self.received_count + self.cc_count

    @property
    def reciprocity(self) -> float:
        """Balance score in [0, 1]; 1.0 indicates equal sent and received volume."""
        direct = self.sent_count + self.received_count
        if direct == 0:
            return 0.0
        return round(min(self.sent_count, self.received_count) / max(self.sent_count, self.received_count), 3)

    def domain(self) -> str:
        return self.address.rsplit("@", 1)[1] if "@" in self.address else ""

    def engagement_score(self, *, now: datetime | None = None, half_life_days: float = 30.0) -> float:
        """Recency-decayed engagement score combining frequency, threads, and reciprocity."""
        if self.total_interactions == 0:
            return 0.0
        ref = now or datetime.now(timezone.utc)
        if self.last_seen is not None:
            last = self.last_seen if self.last_seen.tzinfo else self.last_seen.replace(tzinfo=timezone.utc)
            ref_utc = ref if ref.tzinfo else ref.replace(tzinfo=timezone.utc)
            age_days = max(0.0, (ref_utc - last).total_seconds() / 86400.0)
            recency = math.exp(-math.log(2) * age_days / max(1.0, half_life_days))
        else:
            recency = 0.5
        volume = math.log1p(self.total_interactions) * 18.0
        thread_bonus = min(20.0, len(self.threads) * 2.5)
        reciprocity_bonus = self.reciprocity * 25.0
        return round(min(100.0, (volume + thread_bonus + reciprocity_bonus) * (0.4 + 0.6 * recency)), 2)


class ContactGraph:
    """Builds a weighted relationship graph from observed email events."""

    def __init__(self, owner_address: str) -> None:
        self.owner = _normalize_email(owner_address)
        self._contacts: dict[str, ContactStats] = {}
        self._edges: dict[tuple[str, str], int] = defaultdict(int)
        self._adj: dict[str, set[str]] = defaultdict(set)

    def _ensure(self, address: str, ts: datetime) -> ContactStats:
        stats = self._contacts.get(address)
        if stats is None:
            stats = ContactStats(address=address, first_seen=ts, last_seen=ts)
            self._contacts[address] = stats
        else:
            if stats.first_seen is None or ts < stats.first_seen:
                stats.first_seen = ts
            if stats.last_seen is None or ts > stats.last_seen:
                stats.last_seen = ts
        return stats

    def _add_edge(self, a: str, b: str) -> None:
        if not a or not b or a == b:
            return
        key = (a, b) if a < b else (b, a)
        self._edges[key] += 1
        self._adj[a].add(b)
        self._adj[b].add(a)

    def record(self, event: InteractionEvent) -> None:
        """Ingest one email interaction into contact stats and graph edges."""
        sender = _normalize_email(event.sender)
        rcpts = tuple(_normalize_email(r) for r in event.recipients if _normalize_email(r))
        ccs = tuple(_normalize_email(c) for c in event.cc if _normalize_email(c))
        if not sender:
            return

        if sender == self.owner:
            for rcpt in rcpts:
                stats = self._ensure(rcpt, event.timestamp)
                stats.sent_count += 1
                if event.thread_id:
                    stats.threads.add(event.thread_id)
                self._add_edge(sender, rcpt)
            for cc in ccs:
                stats = self._ensure(cc, event.timestamp)
                stats.cc_count += 1
                self._add_edge(sender, cc)
        else:
            stats = self._ensure(sender, event.timestamp)
            stats.received_count += 1
            if event.thread_id:
                stats.threads.add(event.thread_id)
            for rcpt in rcpts:
                self._add_edge(sender, rcpt)
            for cc in ccs:
                self._add_edge(sender, cc)

        participants = [p for p in dict.fromkeys((*rcpts, *ccs)) if p != self.owner]
        for i in range(len(participants)):
            for j in range(i + 1, len(participants)):
                self._add_edge(participants[i], participants[j])

    def record_many(self, events: Iterable[InteractionEvent]) -> None:
        for event in events:
            self.record(event)

    def get_stats(self, address: str) -> ContactStats | None:
        return self._contacts.get(_normalize_email(address))

    def top_contacts(self, limit: int = 10, *, now: datetime | None = None) -> list[tuple[ContactStats, float]]:
        ranked = [(stats, stats.engagement_score(now=now)) for stats in self._contacts.values()]
        ranked.sort(key=lambda pair: (pair[1], pair[0].total_interactions), reverse=True)
        return ranked[:limit]

    def vip_candidates(self, *, min_score: float = 55.0, min_reciprocity: float = 0.25, now: datetime | None = None) -> list[str]:
        result: list[tuple[float, str]] = []
        for stats in self._contacts.values():
            score = stats.engagement_score(now=now)
            if score >= min_score and stats.reciprocity >= min_reciprocity:
                result.append((score, stats.address))
        result.sort(reverse=True)
        return [addr for _, addr in result]

    def mutual_connections(self, a: str, b: str) -> list[str]:
        na, nb = _normalize_email(a), _normalize_email(b)
        return sorted(self._adj.get(na, set()) & self._adj.get(nb, set()))

    def edge_weight(self, a: str, b: str) -> int:
        na, nb = _normalize_email(a), _normalize_email(b)
        key = (na, nb) if na < nb else (nb, na)
        return self._edges.get(key, 0)

    def shortest_path(self, source: str, target: str) -> list[str]:
        """Return shortest relationship path between two addresses using BFS."""
        src, dst = _normalize_email(source), _normalize_email(target)
        if src == dst:
            return [src] if src in self._adj else []
        visited = {src}
        queue: deque[list[str]] = deque([[src]])
        while queue:
            path = queue.popleft()
            node = path[-1]
            for neighbor in sorted(self._adj.get(node, ())):
                if neighbor == dst:
                    return [*path, neighbor]
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append([*path, neighbor])
        return []

    def domain_summary(self) -> dict[str, int]:
        counts: dict[str, int] = defaultdict(int)
        for stats in self._contacts.values():
            dom = stats.domain()
            if dom:
                counts[dom] += stats.total_interactions
        return dict(sorted(counts.items(), key=lambda pair: pair[1], reverse=True))

    def is_first_time_sender(self, address: str) -> bool:
        stats = self.get_stats(address)
        return stats is None or stats.received_count <= 1
