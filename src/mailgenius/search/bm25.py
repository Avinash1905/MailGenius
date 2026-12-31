"""Okapi BM25 inverted index for fast lexical email search."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from time import perf_counter
from typing import Mapping

from mailgenius.search.analyzer import EmailAnalyzer
from mailgenius.search.base import (
    BaseSearchIndex,
    EmailDocument,
    SearchHit,
    SearchQuery,
    SearchResponse,
    SearchSort,
)

DEFAULT_FIELD_WEIGHTS: dict[str, float] = {
    "subject": 2.5,
    "from": 1.8,
    "to": 1.0,
    "cc": 0.7,
    "labels": 1.2,
    "body": 1.0,
}


class BM25Index(BaseSearchIndex):
    """In-memory Okapi BM25 inverted index with per-field boosting."""

    def __init__(
        self,
        *,
        k1: float = 1.5,
        b: float = 0.75,
        analyzer: EmailAnalyzer | None = None,
        field_weights: Mapping[str, float] | None = None,
    ) -> None:
        super().__init__()
        if k1 < 0:
            raise ValueError("k1 must be non-negative")
        if not (0.0 <= b <= 1.0):
            raise ValueError("b must be in [0, 1]")
        self.k1 = k1
        self.b = b
        self.analyzer = analyzer or EmailAnalyzer()
        self.field_weights = dict(field_weights or DEFAULT_FIELD_WEIGHTS)

        self._postings: dict[str, dict[str, float]] = defaultdict(dict)
        self._doc_lengths: dict[str, float] = {}
        self._doc_terms: dict[str, tuple[str, ...]] = {}
        self._total_length: float = 0.0

    def add(self, document: EmailDocument) -> None:
        """Index or update an EmailDocument with weighted field term frequencies."""
        if document.doc_id in self._documents:
            self.remove(document.doc_id)

        weighted_tf: Counter[str] = Counter()
        doc_len = 0.0
        for field_name, text in document.field_map().items():
            weight = self.field_weights.get(field_name, 0.0)
            if weight <= 0.0 or not text:
                continue
            tokens = (
                self.analyzer.analyze_subject(text)
                if field_name == "subject"
                else self.analyzer.analyze(text)
            )
            if not tokens:
                continue
            doc_len += len(tokens) * weight
            for tok in tokens:
                weighted_tf[tok] += weight

        self._documents[document.doc_id] = document
        self._doc_lengths[document.doc_id] = doc_len
        self._doc_terms[document.doc_id] = tuple(weighted_tf.keys())
        self._total_length += doc_len
        for term, tf in weighted_tf.items():
            self._postings[term][document.doc_id] = tf

    def remove(self, doc_id: str) -> bool:
        """Remove a document and clean up its postings entries."""
        if doc_id not in self._documents:
            return False
        self._documents.pop(doc_id)
        doc_len = self._doc_lengths.pop(doc_id, 0.0)
        self._total_length = max(0.0, self._total_length - doc_len)
        for term in self._doc_terms.pop(doc_id, ()):
            posting = self._postings.get(term)
            if posting is not None:
                posting.pop(doc_id, None)
                if not posting:
                    self._postings.pop(term, None)
        return True

    def idf(self, term: str) -> float:
        """Compute BM25+ smoothed inverse document frequency for term."""
        n_docs = len(self._documents)
        if n_docs == 0:
            return 0.0
        df = len(self._postings.get(term, ()))
        return math.log(((n_docs - df + 0.5) / (df + 0.5)) + 1.0)

    def _avg_doc_length(self) -> float:
        n_docs = len(self._documents)
        return (self._total_length / n_docs) if n_docs else 1.0

    def score_terms(self, terms: list[str]) -> dict[str, float]:
        """Return BM25 scores keyed by doc_id for the analyzed query terms."""
        scores: dict[str, float] = defaultdict(float)
        if not terms or not self._documents:
            return {}
        avgdl = max(self._avg_doc_length(), 1e-9)

        for term in terms:
            posting = self._postings.get(term)
            if not posting:
                continue
            term_idf = self.idf(term)
            for doc_id, tf in posting.items():
                dl = self._doc_lengths[doc_id]
                denom = tf + self.k1 * (1.0 - self.b + self.b * (dl / avgdl))
                scores[doc_id] += term_idf * ((tf * (self.k1 + 1.0)) / max(denom, 1e-9))
        return dict(scores)

    def search(self, query: SearchQuery) -> SearchResponse:
        """Run a BM25 search query and return paginated SearchResponse."""
        started = perf_counter()
        terms = self.analyzer.analyze(query.text)
        raw_scores = self.score_terms(terms)

        ranked = list(raw_scores.items())
        if query.sort == SearchSort.NEWEST:
            ranked.sort(key=lambda item: self._documents[item[0]].timestamp, reverse=True)
        elif query.sort == SearchSort.OLDEST:
            ranked.sort(key=lambda item: self._documents[item[0]].timestamp)
        else:
            ranked.sort(
                key=lambda item: (-item[1], -self._documents[item[0]].timestamp.timestamp())
            )

        total = len(ranked)
        sliced = ranked[query.offset : query.offset + query.top_k] if query.top_k else []
        hits = tuple(
            SearchHit(
                doc_id=doc_id,
                score=round(score, 6),
                document=self._documents[doc_id],
                snippet=self._build_snippet(self._documents[doc_id], terms)
                if query.include_snippets
                else "",
                source="bm25",
            )
            for doc_id, score in sliced
        )
        took_ms = (perf_counter() - started) * 1000.0
        return SearchResponse(
            query=query.text,
            total_matches=total,
            hits=hits,
            took_ms=round(took_ms, 3),
        )

    def vocabulary_size(self) -> int:
        """Return the number of distinct indexed terms."""
        return len(self._postings)

    @staticmethod
    def _build_snippet(doc: EmailDocument, terms: list[str], max_len: int = 160) -> str:
        text = " ".join(doc.body.split())
        if not text:
            return doc.subject[:max_len]
        lower = text.lower()
        pos = -1
        for term in terms:
            idx = lower.find(term.lower())
            if idx != -1 and (pos == -1 or idx < pos):
                pos = idx
        if pos == -1 or len(text) <= max_len:
            return text[:max_len]
        start = max(0, pos - max_len // 3)
        end = min(len(text), start + max_len)
        snippet = text[start:end].strip()
        if start > 0:
            snippet = "..." + snippet
        if end < len(text):
            snippet = snippet + "..."
        return snippet
