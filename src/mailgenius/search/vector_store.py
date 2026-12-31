"""In-memory flat vector store with exact cosine similarity search."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from mailgenius.search.embeddings import l2_normalize


@dataclass(frozen=True)
class VectorRecord:
    """Stored vector entry with optional metadata payload."""

    doc_id: str
    vector: tuple[float, ...]
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class VectorMatch:
    """Scored nearest-neighbor match returned by FlatVectorStore."""

    doc_id: str
    score: float
    metadata: dict[str, Any]


class FlatVectorStore:
    """Exact cosine-similarity flat vector store with JSON serialization."""

    def __init__(self, dim: int, *, normalize_on_insert: bool = True) -> None:
        if dim <= 0:
            raise ValueError("dim must be positive")
        self.dim = dim
        self.normalize_on_insert = normalize_on_insert
        self._records: dict[str, VectorRecord] = {}

    def upsert(
        self,
        doc_id: str,
        vector: Sequence[float],
        metadata: Mapping[str, Any] | None = None,
    ) -> None:
        """Insert or replace a vector record."""
        if len(vector) != self.dim:
            raise ValueError(f"Expected vector of dim {self.dim}, got {len(vector)}")
        data = [float(x) for x in vector]
        if self.normalize_on_insert:
            data = l2_normalize(data)
        self._records[doc_id] = VectorRecord(
            doc_id=doc_id,
            vector=tuple(data),
            metadata=dict(metadata or {}),
        )

    def upsert_many(
        self,
        items: Sequence[tuple[str, Sequence[float], Mapping[str, Any] | None]],
    ) -> int:
        """Insert multiple (doc_id, vector, metadata) entries."""
        for doc_id, vector, metadata in items:
            self.upsert(doc_id, vector, metadata)
        return len(items)

    def delete(self, doc_id: str) -> bool:
        """Delete a vector by doc_id; return True if removed."""
        return self._records.pop(doc_id, None) is not None

    def get(self, doc_id: str) -> VectorRecord | None:
        """Retrieve a VectorRecord by doc_id."""
        return self._records.get(doc_id)

    def search(
        self,
        query_vector: Sequence[float],
        *,
        top_k: int = 10,
        min_score: float = -1.0,
        filter_fn: Callable[[dict[str, Any]], bool] | None = None,
    ) -> list[VectorMatch]:
        """Return top_k exact cosine matches ordered by descending score."""
        if len(query_vector) != self.dim:
            raise ValueError(f"Expected query vector of dim {self.dim}, got {len(query_vector)}")
        if top_k <= 0 or not self._records:
            return []

        q = l2_normalize([float(x) for x in query_vector])
        q_norm = math.sqrt(sum(v * v for v in q))
        if q_norm == 0.0:
            return []

        matches: list[VectorMatch] = []
        for record in self._records.values():
            if filter_fn is not None and not filter_fn(record.metadata):
                continue
            if self.normalize_on_insert:
                score = sum(a * b for a, b in zip(q, record.vector))
            else:
                r_norm = math.sqrt(sum(v * v for v in record.vector))
                if r_norm == 0.0:
                    continue
                score = sum(a * b for a, b in zip(q, record.vector)) / r_norm
            if score >= min_score:
                matches.append(
                    VectorMatch(
                        doc_id=record.doc_id,
                        score=round(score, 6),
                        metadata=dict(record.metadata),
                    )
                )

        matches.sort(key=lambda m: (-m.score, m.doc_id))
        return matches[:top_k]

    def save_json(self, path: str | Path) -> None:
        """Persist store contents to a UTF-8 JSON file."""
        payload = {
            "dim": self.dim,
            "normalize_on_insert": self.normalize_on_insert,
            "records": [
                {
                    "doc_id": r.doc_id,
                    "vector": list(r.vector),
                    "metadata": r.metadata,
                }
                for r in self._records.values()
            ],
        }
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload), encoding="utf-8")

    @classmethod
    def load_json(cls, path: str | Path) -> "FlatVectorStore":
        """Restore a FlatVectorStore from a JSON file created by save_json."""
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        store = cls(
            dim=int(payload["dim"]),
            normalize_on_insert=bool(payload.get("normalize_on_insert", True)),
        )
        for item in payload.get("records", []):
            store.upsert(item["doc_id"], item["vector"], item.get("metadata"))
        return store

    def __len__(self) -> int:
        return len(self._records)

    def __contains__(self, doc_id: object) -> bool:
        return isinstance(doc_id, str) and doc_id in self._records
