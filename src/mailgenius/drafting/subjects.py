"""Subject-line quality scorer and candidate generator for MailGenius."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class SubjectScore:
    """Quality and deliverability evaluation for an email subject line."""

    subject: str
    score: float
    grade: str
    char_count: int
    word_count: int
    strengths: tuple[str, ...]
    issues: tuple[str, ...]


@dataclass(frozen=True)
class SubjectSuggestion:
    """Generated subject-line candidate paired with its quality score."""

    subject: str
    style: str
    score: SubjectScore


_WORD_RE = re.compile(r"[A-Za-z0-9']+")
_SPAMMY_WORDS = frozenset({"free", "urgent", "winner", "cash", "guaranteed", "act now", "click here", "buy now", "100%"})
_ACTION_VERBS = frozenset({"review", "confirm", "schedule", "share", "approve", "update", "follow", "plan", "send", "decide", "summary"})
_STOPWORDS = frozenset(
    {
        "the", "and", "for", "that", "this", "with", "from", "your", "have", "will", "about",
        "please", "hello", "thanks", "thank", "regards", "best", "would", "could", "should",
        "just", "want", "wanted", "here", "there", "been", "into", "more", "some", "also",
    }
)


def _grade(score: float) -> str:
    if score >= 85:
        return "A"
    if score >= 70:
        return "B"
    if score >= 55:
        return "C"
    if score >= 40:
        return "D"
    return "F"


class SubjectLineScorer:
    """Scores subject lines for mobile length, clarity, and deliverability hygiene."""

    def score(self, subject: str) -> SubjectScore:
        cleaned = " ".join((subject or "").strip().split())
        if not cleaned:
            return SubjectScore("", 0.0, "F", 0, 0, (), ("Subject line is empty.",))

        chars = len(cleaned)
        words = _WORD_RE.findall(cleaned)
        word_count = len(words)
        points = 70.0
        strengths: list[str] = []
        issues: list[str] = []

        if 25 <= chars <= 55:
            points += 18.0
            strengths.append("Ideal mobile-friendly length (25–55 chars).")
        elif 15 <= chars <= 70:
            points += 8.0
            strengths.append("Acceptable subject length.")
        elif chars < 15:
            points -= 12.0
            issues.append("Subject is very short and may lack context.")
        else:
            points -= 18.0
            issues.append(f"Subject may truncate on mobile ({chars} chars).")

        lowered = cleaned.lower()
        spam_hits = [term for term in _SPAMMY_WORDS if term in lowered]
        if spam_hits:
            points -= min(28.0, len(spam_hits) * 14.0)
            issues.append(f"Contains spam-trigger term(s): {', '.join(sorted(spam_hits))}.")

        alpha = [ch for ch in cleaned if ch.isalpha()]
        if len(alpha) >= 6 and sum(1 for ch in alpha if ch.isupper()) / len(alpha) > 0.65:
            points -= 20.0
            issues.append("Excessive uppercase capitalization.")

        exclamations = cleaned.count("!")
        if exclamations >= 2:
            points -= 14.0
            issues.append("Multiple exclamation marks hurt professionalism.")
        elif exclamations == 1:
            points -= 4.0

        first_word = words[0].lower() if words else ""
        if first_word in _ACTION_VERBS or any(w.lower() in _ACTION_VERBS for w in words[:3]):
            points += 8.0
            strengths.append("Clear action-oriented phrasing.")

        if re.search(r"\b(q[1-4]|20\d{2}|monday|tuesday|wednesday|thursday|friday|\d{1,2}/\d{1,2})\b", lowered):
            points += 6.0
            strengths.append("Includes specific date or timeframe.")

        if re.match(r"^(re:\s*){2,}", lowered):
            points -= 6.0
            issues.append("Repeated 'Re:' prefixes detected.")

        final_score = round(max(0.0, min(100.0, points)), 2)
        return SubjectScore(
            subject=cleaned,
            score=final_score,
            grade=_grade(final_score),
            char_count=chars,
            word_count=word_count,
            strengths=tuple(strengths),
            issues=tuple(issues),
        )


class SubjectLineGenerator:
    """Generates ranked subject-line candidates from an email body."""

    def __init__(self, scorer: SubjectLineScorer | None = None) -> None:
        self.scorer = scorer or SubjectLineScorer()

    def _extract_topic(self, body: str, max_words: int = 4) -> str:
        tokens = [
            w.lower()
            for w in _WORD_RE.findall(body or "")
            if len(w) > 3 and w.lower() not in _STOPWORDS and not w.isdigit()
        ]
        if not tokens:
            return "Project Update"
        counts = Counter(tokens)
        top = [word for word, _ in counts.most_common(max_words)]
        return " ".join(w.capitalize() for w in top)

    def generate(
        self,
        body: str,
        *,
        existing_subject: str = "",
        action_hint: str = "",
        limit: int = 4,
    ) -> list[SubjectSuggestion]:
        """Generate and rank up to `limit` subject-line suggestions."""
        topic = self._extract_topic(body)
        raw_candidates: list[tuple[str, str]] = [
            (f"Update on {topic}", "informative"),
            (f"Quick question: {topic}", "question"),
            (f"Action needed: {topic}", "action"),
        ]
        if action_hint.strip():
            hint = action_hint.strip().rstrip(".").capitalize()
            raw_candidates.insert(0, (f"{hint}: {topic}", "custom_action"))
        if existing_subject.strip():
            cleaned = re.sub(r"^(?:re|fwd):\s*", "", existing_subject.strip(), flags=re.I)
            raw_candidates.append((f"Follow-up: {cleaned}", "follow_up"))

        seen: set[str] = set()
        suggestions: list[SubjectSuggestion] = []
        for candidate, style in raw_candidates:
            shortened = candidate if len(candidate) <= 65 else candidate[:62].rsplit(" ", 1)[0] + "..."
            key = shortened.lower()
            if key in seen:
                continue
            seen.add(key)
            suggestions.append(
                SubjectSuggestion(
                    subject=shortened,
                    style=style,
                    score=self.scorer.score(shortened),
                )
            )

        suggestions.sort(key=lambda s: s.score.score, reverse=True)
        return suggestions[: max(1, limit)]
