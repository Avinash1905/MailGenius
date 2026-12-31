"""Readability scoring and length optimization for MailGenius email drafts."""

from __future__ import annotations

from dataclasses import dataclass
import math
import re


@dataclass(frozen=True)
class ReadabilityReport:
    """Quantitative readability metrics and suggestions for an email draft."""

    word_count: int
    sentence_count: int
    avg_sentence_words: float
    flesch_reading_ease: float
    fk_grade_level: float
    estimated_read_seconds: int
    long_sentences: tuple[str, ...]
    passive_hits: tuple[str, ...]
    suggestions: tuple[str, ...]


@dataclass(frozen=True)
class OptimizationResult:
    """Before/after comparison after applying readability optimizations."""

    original_text: str
    optimized_text: str
    before: ReadabilityReport
    after: ReadabilityReport
    applied_edits: tuple[str, ...]


_WORD_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
_SENT_RE = re.compile(r"(?<=[.!?])\s+")
_PASSIVE_RE = re.compile(r"\b(is|are|was|were|be|been|being)\s+[a-z]+ed\b", re.I)

_CONCISE_REWRITES: tuple[tuple[str, str], ...] = (
    ("in order to", "to"),
    ("due to the fact that", "because"),
    ("at this point in time", "now"),
    ("on a daily basis", "daily"),
    ("for the purpose of", "to"),
    ("in the event that", "if"),
    ("has the ability to", "can"),
    ("make a decision", "decide"),
    ("take into consideration", "consider"),
    ("with regard to", "about"),
    ("please be aware that ", ""),
    ("i would like to thank you for", "thank you for"),
)


def count_syllables(word: str) -> int:
    """Heuristic English syllable count using vowel groups."""
    cleaned = re.sub(r"[^a-z]", "", word.lower())
    if not cleaned:
        return 0
    if len(cleaned) <= 3:
        return 1
    cleaned = re.sub(r"(?:[^laeiouy]es|ed|[^laeiouy]e)$", "", cleaned)
    cleaned = re.sub(r"^y", "", cleaned)
    groups = re.findall(r"[aeiouy]{1,2}", cleaned)
    return max(1, len(groups))


def _split_sentences(text: str) -> list[str]:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    sentences: list[str] = []
    for line in lines:
        for part in _SENT_RE.split(line):
            cleaned = part.strip()
            if cleaned:
                sentences.append(cleaned)
    return sentences


def analyze_readability(text: str, *, max_sentence_words: int = 24, target_max_words: int = 180) -> ReadabilityReport:
    """Compute Flesch scores, sentence stats, and editing tips for draft text."""
    words = _WORD_RE.findall(text or "")
    sentences = _split_sentences(text or "")
    word_count = len(words)
    sent_count = max(1, len(sentences)) if word_count else 0

    if word_count == 0:
        return ReadabilityReport(0, 0, 0.0, 100.0, 0.0, 0, (), (), ())

    syllables = sum(count_syllables(w) for w in words)
    avg_sent_words = word_count / sent_count
    avg_syllables = syllables / word_count

    flesch = 206.835 - 1.015 * avg_sent_words - 84.6 * avg_syllables
    fk_grade = 0.39 * avg_sent_words + 11.8 * avg_syllables - 15.59
    read_seconds = max(5, math.ceil(word_count / 3.5))

    long_sentences = tuple(s for s in sentences if len(_WORD_RE.findall(s)) > max_sentence_words)
    passive_hits = tuple(m.group(0) for m in _PASSIVE_RE.finditer(text or ""))

    suggestions: list[str] = []
    if word_count > target_max_words:
        suggestions.append(f"Trim draft length ({word_count} words exceeds {target_max_words}-word target).")
    if long_sentences:
        suggestions.append(f"Split {len(long_sentences)} sentence(s) longer than {max_sentence_words} words.")
    if len(passive_hits) >= 2:
        suggestions.append(f"Consider active voice for {len(passive_hits)} passive construction(s).")
    if flesch < 50.0:
        suggestions.append("Simplify vocabulary or shorten clauses to improve reading ease.")

    return ReadabilityReport(
        word_count=word_count,
        sentence_count=sent_count,
        avg_sentence_words=round(avg_sent_words, 2),
        flesch_reading_ease=round(max(0.0, min(100.0, flesch)), 2),
        fk_grade_level=round(max(0.0, fk_grade), 2),
        estimated_read_seconds=read_seconds,
        long_sentences=long_sentences,
        passive_hits=passive_hits,
        suggestions=tuple(suggestions),
    )


class ReadabilityOptimizer:
    """Shortens wordy phrases and breaks dense paragraphs for scannable emails."""

    def __init__(self, *, max_paragraph_sentences: int = 3, max_words: int | None = None) -> None:
        self.max_paragraph_sentences = max(1, max_paragraph_sentences)
        self.max_words = max_words

    def optimize(self, text: str) -> OptimizationResult:
        """Apply safe clarity rewrites and paragraph splitting."""
        original = text or ""
        before = analyze_readability(original)
        updated = original
        edits: list[str] = []

        for phrase, replacement in _CONCISE_REWRITES:
            pattern = re.compile(re.escape(phrase), re.IGNORECASE)
            if pattern.search(updated):
                def _sub(match: re.Match[str], repl: str = replacement) -> str:
                    src = match.group(0)
                    if not repl:
                        return ""
                    return repl[0].upper() + repl[1:] if src[0].isupper() else repl

                updated = pattern.sub(_sub, updated)
                edits.append(f"tighten:{phrase.strip()}->{replacement.strip() or 'removed'}")

        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", updated) if p.strip()]
        split_paragraphs: list[str] = []
        did_split = False
        for para in paragraphs:
            sents = _SENT_RE.split(para)
            if len(sents) > self.max_paragraph_sentences:
                did_split = True
                for i in range(0, len(sents), self.max_paragraph_sentences):
                    split_paragraphs.append(" ".join(s.strip() for s in sents[i : i + self.max_paragraph_sentences]))
            else:
                split_paragraphs.append(para)

        if did_split:
            updated = "\n\n".join(split_paragraphs)
            edits.append("layout:split_long_paragraphs")

        if self.max_words is not None:
            words = updated.split()
            if len(words) > self.max_words:
                updated = " ".join(words[: self.max_words]).rstrip(",;:") + "..."
                edits.append(f"length:trimmed_to_{self.max_words}_words")

        updated = re.sub(r"[ \t]{2,}", " ", updated).strip()
        after = analyze_readability(updated)
        return OptimizationResult(
            original_text=original,
            optimized_text=updated,
            before=before,
            after=after,
            applied_edits=tuple(edits),
        )
