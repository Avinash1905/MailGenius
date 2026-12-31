"""Extractive email thread summarizer using TextRank and bullet extraction."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import math
import re
from typing import Sequence


@dataclass(frozen=True)
class ThreadTurn:
    """Single message turn in a conversation thread."""

    sender: str
    body: str
    subject: str = ""


@dataclass(frozen=True)
class ThreadSummary:
    """Structured summary of an email thread."""

    headline: str
    bullets: tuple[str, ...]
    action_items: tuple[str, ...]
    open_questions: tuple[str, ...]
    participants: tuple[str, ...]
    source_sentence_count: int

    def format_markdown(self) -> str:
        """Render the summary as concise markdown sections."""
        lines = [f"**Summary:** {self.headline}", ""]
        if self.bullets:
            lines.append("**Key Points:**")
            lines.extend(f"- {b}" for b in self.bullets)
            lines.append("")
        if self.action_items:
            lines.append("**Action Items:**")
            lines.extend(f"- [ ] {item}" for item in self.action_items)
            lines.append("")
        if self.open_questions:
            lines.append("**Open Questions:**")
            lines.extend(f"- {q}" for q in self.open_questions)
        return "\n".join(lines).strip()


_STOPWORDS = frozenset(
    {
        "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for", "of", "with",
        "is", "are", "was", "were", "be", "been", "being", "have", "has", "had", "do", "does",
        "did", "will", "would", "could", "should", "this", "that", "these", "those", "it", "its",
        "we", "you", "they", "he", "she", "i", "my", "our", "your", "from", "as", "by", "hi",
        "hello", "thanks", "thank", "best", "regards", "please",
    }
)
_WORD_RE = re.compile(r"[a-zA-Z0-9']+")
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")
_ACTION_RE = re.compile(
    r"\b(please|action item|need to|needs to|must|will send|follow up|by (monday|tuesday|wednesday|thursday|friday|eod|tomorrow|\d{1,2}/\d{1,2}))\b",
    re.I,
)


def _strip_quotes(text: str) -> str:
    kept: list[str] = []
    for line in (text or "").splitlines():
        stripped = line.strip()
        if stripped.startswith(">") or stripped == "--":
            if stripped == "--":
                break
            continue
        if re.match(r"^On .+ wrote:$", stripped, re.I):
            break
        if stripped:
            kept.append(stripped)
    return "\n".join(kept)


def _tokenize(sentence: str) -> list[str]:
    return [w.lower() for w in _WORD_RE.findall(sentence) if len(w) > 2 and w.lower() not in _STOPWORDS]


def _cosine_similarity(vec_a: dict[str, float], vec_b: dict[str, float]) -> float:
    if not vec_a or not vec_b:
        return 0.0
    common = set(vec_a) & set(vec_b)
    if not common:
        return 0.0
    dot = sum(vec_a[k] * vec_b[k] for k in common)
    norm_a = math.sqrt(sum(v * v for v in vec_a.values()))
    norm_b = math.sqrt(sum(v * v for v in vec_b.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _build_tfidf(token_lists: Sequence[list[str]]) -> list[dict[str, float]]:
    n_docs = len(token_lists)
    df: Counter[str] = Counter()
    for tokens in token_lists:
        for token in set(tokens):
            df[token] += 1
    vectors: list[dict[str, float]] = []
    for tokens in token_lists:
        tf = Counter(tokens)
        vec = {tok: count * (math.log((n_docs + 1) / (df[tok] + 1)) + 1.0) for tok, count in tf.items()}
        vectors.append(vec)
    return vectors


def _textrank_scores(vectors: Sequence[dict[str, float]], *, damping: float = 0.85, iterations: int = 30) -> list[float]:
    n = len(vectors)
    if n == 0:
        return []
    if n == 1:
        return [1.0]

    weights = [[0.0] * n for _ in range(n)]
    row_sums = [0.0] * n
    for i in range(n):
        for j in range(i + 1, n):
            sim = _cosine_similarity(vectors[i], vectors[j])
            if sim > 0:
                weights[i][j] = sim
                weights[j][i] = sim
                row_sums[i] += sim
                row_sums[j] += sim

    scores = [1.0 / n] * n
    base = (1.0 - damping) / n
    for _ in range(iterations):
        next_scores = [base] * n
        for i in range(n):
            incoming = 0.0
            for j in range(n):
                if weights[j][i] > 0 and row_sums[j] > 0:
                    incoming += scores[j] * (weights[j][i] / row_sums[j])
            next_scores[i] += damping * incoming
        if sum(abs(a - b) for a, b in zip(scores, next_scores)) < 1e-5:
            scores = next_scores
            break
        scores = next_scores
    return scores


class ThreadSummarizer:
    """Summarizes multi-turn email threads using TextRank and cue extraction."""

    def __init__(self, *, max_bullets: int = 4, min_sentence_chars: int = 20) -> None:
        self.max_bullets = max_bullets
        self.min_sentence_chars = min_sentence_chars

    def summarize(self, turns: Sequence[ThreadTurn]) -> ThreadSummary:
        """Produce a bulleted extractive summary of an email thread."""
        participants = tuple(dict.fromkeys(t.sender.strip() for t in turns if t.sender.strip()))
        sentences: list[str] = []
        action_items: list[str] = []
        open_questions: list[str] = []

        for turn in turns:
            cleaned = _strip_quotes(turn.body)
            for raw in _SENT_SPLIT_RE.split(cleaned):
                sent = re.sub(r"\s+", " ", raw).strip()
                if len(sent) < self.min_sentence_chars:
                    continue
                if sent not in sentences:
                    sentences.append(sent)
                if sent.endswith("?") and sent not in open_questions:
                    open_questions.append(sent)
                elif _ACTION_RE.search(sent) and sent not in action_items:
                    action_items.append(sent)

        if not sentences:
            subject = next((t.subject for t in turns if t.subject), "Email thread")
            return ThreadSummary(
                headline=subject,
                bullets=(),
                action_items=(),
                open_questions=(),
                participants=participants,
                source_sentence_count=0,
            )

        tokenized = [_tokenize(s) for s in sentences]
        vectors = _build_tfidf(tokenized)
        scores = _textrank_scores(vectors)

        # Favor latest turn slightly to reflect current thread state
        weighted = [(idx, score * (1.0 + 0.15 * (idx / max(1, len(sentences) - 1)))) for idx, score in enumerate(scores)]
        top_indices = sorted(
            [idx for idx, _ in sorted(weighted, key=lambda pair: pair[1], reverse=True)[: self.max_bullets]]
        )
        bullets = tuple(sentences[i] for i in top_indices)
        headline = sentences[max(weighted, key=lambda pair: pair[1])[0]]

        return ThreadSummary(
            headline=headline,
            bullets=bullets,
            action_items=tuple(action_items[:5]),
            open_questions=tuple(open_questions[:5]),
            participants=participants,
            source_sentence_count=len(sentences),
        )
