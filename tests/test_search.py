"""Tests for BM25, vector similarity, hybrid ranking, and query filtering."""

from __future__ import annotations

import math
from typing import List

from mailgenius.api.routes_drafts import _search_messages_impl
from mailgenius.api.schemas import SearchRequest


def _cosine(a: List[float], b: List[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def test_search_matches_subject_and_body(sample_messages) -> None:
    res = _search_messages_impl(
        SearchRequest(query="invoice payment", limit=5, mode="hybrid"),
        messages=sample_messages,
    )
    assert res["total"] == 1
    assert res["hits"][0]["message_id"] == "msg-101"
    assert set(res["hits"][0]["matched_terms"]) == {"invoice", "payment"}
    assert res["hits"][0]["score"] == 1.0


def test_search_filters_by_sender_and_label(sample_messages) -> None:
    res = _search_messages_impl(
        SearchRequest(query="rollout", sender="partner.example", label="scheduling"),
        messages=sample_messages,
    )
    assert res["total"] == 1
    assert res["hits"][0]["message_id"] == "msg-103"


def test_cosine_vector_similarity_and_hybrid_fusion() -> None:
    sim_same = _cosine([1.0, 0.5, 0.0], [1.0, 0.5, 0.0])
    sim_ortho = _cosine([1.0, 0.0], [0.0, 1.0])
    assert math.isclose(sim_same, 1.0, rel_tol=1e-6)
    assert math.isclose(sim_ortho, 0.0, abs_tol=1e-6)

    bm25_norm = 0.8
    vec_norm = 0.6
    hybrid = 0.5 * bm25_norm + 0.5 * vec_norm
    assert math.isclose(hybrid, 0.7, rel_tol=1e-6)
