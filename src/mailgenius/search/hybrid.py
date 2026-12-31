"""Hybrid BM25 + vector retriever using Reciprocal Rank Fusion (RRF)."""

from __future__ import annotations

from collections import defaultdict
from time import perf_counter
from typing import Sequence

from mailgenius.search.base import (
    BaseSearchIndex,
    EmailDocument,
    SearchHit,
    SearchQuery,
    SearchResponse,
    SearchSort,
)
from mailgenius.search.bm25 import BM25Index
from mailgenius.search.embeddings import HashingEmbeddingProvider
from mailgenius.search.vector_store import FlatVectorStore


def reciprocal_rank_fusion(
    rankings: Sequence[tuple[str, Sequence[str], float]],
    *,
    k: int = 60,
) -> list[tuple[str, float, dict[str, int]]]:
    """Fuse multiple ranked doc_id lists using weighted Reciprocal Rank Fusion.

    Each element of rankings is (source_name, ordered_doc_ids, weight).
    Returns sorted list of (doc_id, fused_score, per_source_ranks).
    """
    if k <= 0:
        raise ValueError("k must be positive")
    scores: dict[str, float] = defaultdict(float)
    ranks: dict[str, dict[str, int]] = defaultdict(dict)

    for source_name, doc_ids, weight in rankings:
        if weight <= 0.0:
            continue
        for rank_idx, doc_id in enumerate(doc_ids, start=1):
            scores[doc_id] += weight / (k + rank_idx)
            ranks[doc_id][source_name] = rank_idx

    fused = [(doc_id, score, ranks[doc_id]) for doc_id, score in scores.items()]
    fused.sort(key=lambda item: (-item[1], item[0]))
    return fused


class HybridEmailRetriever(BaseSearchIndex):
    """Combine Okapi BM25 lexical retrieval with hashing vector cosine search."""

    def __init__(
        self,
        *,
        bm25_index: BM25Index | None = None,
        embedder: HashingEmbeddingProvider | None = None,
        vector_store: FlatVectorStore | None = None,
        bm25_weight: float = 1.0,
        vector_weight: float = 1.0,
        rrf_k: int = 60,
        candidate_multiplier: int = 3,
    ) -> None:
        super().__init__()
        self.bm25 = bm25_index or BM25Index()
        self.embedder = embedder or HashingEmbeddingProvider()
        self.vector_store = vector_store or FlatVectorStore(dim=self.embedder.dim)
        self.bm25_weight = bm25_weight
        self.vector_weight = vector_weight
        self.rrf_k = rrf_k
        self.candidate_multiplier = max(1, candidate_multiplier)

    def add(self, document: EmailDocument) -> None:
        """Index document in both BM25 and vector store."""
        self._documents[document.doc_id] = document
        self.bm25.add(document)
        vec = self.embedder.embed_document(document)
        self.vector_store.upsert(
            document.doc_id,
            vec,
            metadata={"thread_id": document.thread_id, "sender": document.sender},
        )

    def remove(self, doc_id: str) -> bool:
        """Remove document from both BM25 and vector store."""
        existed = self._documents.pop(doc_id, None) is not None
        self.bm25.remove(doc_id)
        self.vector_store.delete(doc_id)
        return existed

    def clear(self) -> None:
        """Clear all indexed documents from both backends."""
        doc_ids = list(self._documents)
        super().clear()
        self.bm25.clear()
        for doc_id in doc_ids:
            self.vector_store.delete(doc_id)

    def search(self, query: SearchQuery) -> SearchResponse:
        """Retrieve candidates from BM25 and vector store and fuse via RRF."""
        started = perf_counter()
        if not query.text.strip() or not self._documents:
            return SearchResponse(query=query.text, total_matches=0, hits=(), took_ms=0.0)

        pool_size = max((query.offset + query.top_k) * self.candidate_multiplier, 20)
        bm25_resp = self.bm25.search(
            SearchQuery(
                text=query.text,
                top_k=pool_size,
                offset=0,
                sort=SearchSort.RELEVANCE,
                include_snippets=query.include_snippets,
            )
        )
        bm25_ids = [hit.doc_id for hit in bm25_resp.hits]
        bm25_snippets = {hit.doc_id: hit.snippet for hit in bm25_resp.hits}

        query_vec = self.embedder.embed(query.text)
        vec_matches = self.vector_store.search(query_vec, top_k=pool_size, min_score=0.01)
        vec_ids = [m.doc_id for m in vec_matches]

        fused = reciprocal_rank_fusion(
            [
                ("bm25", bm25_ids, self.bm25_weight),
                ("vector", vec_ids, self.vector_weight),
            ],
            k=self.rrf_k,
        )

        if query.sort == SearchSort.NEWEST:
            fused.sort(key=lambda item: self._documents[item[0]].timestamp, reverse=True)
        elif query.sort == SearchSort.OLDEST:
            fused.sort(key=lambda item: self._documents[item[0]].timestamp)

        total = len(fused)
        sliced = fused[query.offset : query.offset + query.top_k] if query.top_k else []
        hits = tuple(
            SearchHit(
                doc_id=doc_id,
                score=round(score, 6),
                document=self._documents.get(doc_id),
                snippet=bm25_snippets.get(doc_id, self._fallback_snippet(doc_id))
                if query.include_snippets
                else "",
                source="hybrid",
                metadata={"ranks": source_ranks},
            )
            for doc_id, score, source_ranks in sliced
        )
        took_ms = (perf_counter() - started) * 1000.0
        return SearchResponse(
            query=query.text,
            total_matches=total,
            hits=hits,
            took_ms=round(took_ms, 3),
        )

    def _fallback_snippet(self, doc_id: str, max_len: int = 140) -> str:
        doc = self._documents.get(doc_id)
        if doc is None:
            return ""
        text = " ".join(doc.body.split())
        return text[:max_len] if text else doc.subject[:max_len]
