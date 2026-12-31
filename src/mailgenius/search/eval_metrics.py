"""Information-retrieval evaluation metrics (Precision/Recall/MRR/MAP/NDCG)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Mapping, Sequence


def precision_at_k(ranked_ids: Sequence[str], relevant: Mapping[str, float] | set[str], k: int) -> float:
    """Compute Precision@K over the top k ranked document IDs."""
    if k <= 0:
        return 0.0
    rel_set = _relevant_set(relevant)
    top = ranked_ids[:k]
    hits = sum(1 for doc_id in top if doc_id in rel_set)
    return hits / k


def recall_at_k(ranked_ids: Sequence[str], relevant: Mapping[str, float] | set[str], k: int) -> float:
    """Compute Recall@K over the top k ranked document IDs."""
    if k <= 0:
        return 0.0
    rel_set = _relevant_set(relevant)
    if not rel_set:
        return 0.0
    hits = sum(1 for doc_id in ranked_ids[:k] if doc_id in rel_set)
    return hits / len(rel_set)


def reciprocal_rank(ranked_ids: Sequence[str], relevant: Mapping[str, float] | set[str]) -> float:
    """Compute Reciprocal Rank (1 / rank of first relevant document)."""
    rel_set = _relevant_set(relevant)
    for rank, doc_id in enumerate(ranked_ids, start=1):
        if doc_id in rel_set:
            return 1.0 / rank
    return 0.0


def average_precision(ranked_ids: Sequence[str], relevant: Mapping[str, float] | set[str]) -> float:
    """Compute Average Precision (AP) for a single query ranking."""
    rel_set = _relevant_set(relevant)
    if not rel_set:
        return 0.0
    hits = 0
    precision_sum = 0.0
    for rank, doc_id in enumerate(ranked_ids, start=1):
        if doc_id in rel_set:
            hits += 1
            precision_sum += hits / rank
    return precision_sum / len(rel_set)


def dcg_at_k(ranked_ids: Sequence[str], graded_relevance: Mapping[str, float], k: int) -> float:
    """Compute Discounted Cumulative Gain (DCG@K) with exponential gain."""
    if k <= 0:
        return 0.0
    total = 0.0
    for rank, doc_id in enumerate(ranked_ids[:k], start=1):
        rel = max(0.0, float(graded_relevance.get(doc_id, 0.0)))
        if rel > 0.0:
            total += (2.0**rel - 1.0) / math.log2(rank + 1.0)
    return total


def ndcg_at_k(ranked_ids: Sequence[str], graded_relevance: Mapping[str, float], k: int) -> float:
    """Compute Normalized Discounted Cumulative Gain (NDCG@K)."""
    if k <= 0:
        return 0.0
    ideal_gains = sorted((max(0.0, float(v)) for v in graded_relevance.values()), reverse=True)[:k]
    idcg = sum((2.0**g - 1.0) / math.log2(rank + 1.0) for rank, g in enumerate(ideal_gains, start=1) if g > 0.0)
    if idcg == 0.0:
        return 0.0
    return dcg_at_k(ranked_ids, graded_relevance, k) / idcg


def _relevant_set(relevant: Mapping[str, float] | set[str]) -> set[str]:
    if isinstance(relevant, Mapping):
        return {doc_id for doc_id, score in relevant.items() if score > 0}
    return set(relevant)


@dataclass(frozen=True)
class QueryEvalCase:
    """Single query evaluation fixture with graded relevance judgments."""

    query_id: str
    ranked_ids: tuple[str, ...]
    qrels: Mapping[str, float]


@dataclass(frozen=True)
class EvalSummary:
    """Aggregate IR evaluation report across a suite of queries."""

    k: int
    query_count: int
    mrr: float
    map_score: float
    mean_precision_at_k: float
    mean_recall_at_k: float
    mean_ndcg_at_k: float


class RetrievalEvaluator:
    """Compute macro-averaged IR metrics across multiple QueryEvalCase entries."""

    def __init__(self, *, k: int = 10) -> None:
        if k <= 0:
            raise ValueError("k must be positive")
        self.k = k

    def evaluate(self, cases: Sequence[QueryEvalCase]) -> EvalSummary:
        """Evaluate all query cases and return rounded macro-averaged metrics."""
        if not cases:
            return EvalSummary(
                k=self.k,
                query_count=0,
                mrr=0.0,
                map_score=0.0,
                mean_precision_at_k=0.0,
                mean_recall_at_k=0.0,
                mean_ndcg_at_k=0.0,
            )

        n = len(cases)
        mrr = sum(reciprocal_rank(c.ranked_ids, c.qrels) for c in cases) / n
        map_score = sum(average_precision(c.ranked_ids, c.qrels) for c in cases) / n
        p_at_k = sum(precision_at_k(c.ranked_ids, c.qrels, self.k) for c in cases) / n
        r_at_k = sum(recall_at_k(c.ranked_ids, c.qrels, self.k) for c in cases) / n
        ndcg = sum(ndcg_at_k(c.ranked_ids, c.qrels, self.k) for c in cases) / n

        return EvalSummary(
            k=self.k,
            query_count=n,
            mrr=round(mrr, 4),
            map_score=round(map_score, 4),
            mean_precision_at_k=round(p_at_k, 4),
            mean_recall_at_k=round(r_at_k, 4),
            mean_ndcg_at_k=round(ndcg, 4),
        )
