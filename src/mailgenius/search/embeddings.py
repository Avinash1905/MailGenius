"""Deterministic feature-hashing embedding provider (pure stdlib)."""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from typing import Protocol, Sequence, runtime_checkable

from mailgenius.search.analyzer import EmailAnalyzer
from mailgenius.search.base import EmailDocument


def cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    """Compute cosine similarity between two equal-length vectors."""
    if len(vec_a) != len(vec_b):
        raise ValueError("Vectors must have equal dimensionality")
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for a, b in zip(vec_a, vec_b):
        dot += a * b
        norm_a += a * a
        norm_b += b * b
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (math.sqrt(norm_a) * math.sqrt(norm_b))


def l2_normalize(vector: list[float]) -> list[float]:
    """Return an L2-normalized copy of vector (zero vector unchanged)."""
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0.0:
        return vector
    return [v / norm for v in vector]


@runtime_checkable
class EmbeddingProvider(Protocol):
    """Protocol implemented by text embedding backends."""

    dim: int

    def embed(self, text: str) -> list[float]:
        """Embed a single string into a fixed-length float vector."""

    def embed_batch(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed multiple strings into vectors."""


@dataclass(frozen=True)
class HashingEmbeddingConfig:
    """Parameters governing signed feature hashing embeddings."""

    dim: int = 256
    include_bigrams: bool = True
    include_char_ngrams: bool = True
    char_ngram_size: int = 4
    bigram_weight: float = 0.6
    char_ngram_weight: float = 0.3
    sublinear_tf: bool = True


class HashingEmbeddingProvider:
    """Stateless signed hashing vectorizer producing L2-normalized embeddings."""

    def __init__(
        self,
        config: HashingEmbeddingConfig | None = None,
        *,
        analyzer: EmailAnalyzer | None = None,
    ) -> None:
        self.config = config or HashingEmbeddingConfig()
        if self.config.dim <= 0:
            raise ValueError("dim must be positive")
        self.dim = self.config.dim
        self.analyzer = analyzer or EmailAnalyzer()

    def embed(self, text: str) -> list[float]:
        """Convert text into a deterministic L2-normalized float vector."""
        vec = [0.0] * self.dim
        tokens = self.analyzer.analyze(text)
        if not tokens:
            return vec

        counts: dict[str, float] = {}
        for tok in tokens:
            counts[f"u:{tok}"] = counts.get(f"u:{tok}", 0.0) + 1.0
            if self.config.include_char_ngrams and len(tok) >= self.config.char_ngram_size:
                n = self.config.char_ngram_size
                for i in range(len(tok) - n + 1):
                    gram = f"c:{tok[i : i + n]}"
                    counts[gram] = counts.get(gram, 0.0) + self.config.char_ngram_weight

        if self.config.include_bigrams and len(tokens) >= 2:
            for a, b in zip(tokens, tokens[1:]):
                key = f"b:{a}_{b}"
                counts[key] = counts.get(key, 0.0) + self.config.bigram_weight

        for feature, raw_weight in counts.items():
            weight = (1.0 + math.log(raw_weight)) if (self.config.sublinear_tf and raw_weight > 0) else raw_weight
            bucket, sign = self._hash_feature(feature)
            vec[bucket] += sign * weight

        return l2_normalize(vec)

    def embed_document(self, document: EmailDocument, *, subject_repeat: int = 2) -> list[float]:
        """Embed an EmailDocument while giving extra emphasis to the subject line."""
        subject_block = " ".join([document.subject] * max(1, subject_repeat))
        combined = f"{subject_block}\n{document.sender}\n{document.body}"
        return self.embed(combined)

    def embed_batch(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed a sequence of strings."""
        return [self.embed(text) for text in texts]

    def _hash_feature(self, feature: str) -> tuple[int, float]:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        value = int.from_bytes(digest, "little", signed=False)
        bucket = value % self.dim
        sign = 1.0 if ((value >> 63) & 1) == 0 else -1.0
        return bucket, sign
