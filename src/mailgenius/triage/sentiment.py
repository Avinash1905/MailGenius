"""Sentiment polarity scorer and escalation detector for MailGenius triage."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re


class SentimentLabel(str, Enum):
    """Coarse polarity label for an email message."""

    VERY_NEGATIVE = "very_negative"
    NEGATIVE = "negative"
    NEUTRAL = "neutral"
    POSITIVE = "positive"
    VERY_POSITIVE = "very_positive"


class EscalationLevel(str, Enum):
    """Operational urgency/escalation tier for customer or stakeholder mail."""

    NONE = "none"
    WATCH = "watch"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass(frozen=True)
class EscalationTrigger:
    """Matched phrase or pattern indicating escalation risk."""

    category: str
    severity: float
    excerpt: str


@dataclass(frozen=True)
class SentimentReport:
    """Combined sentiment and escalation evaluation result."""

    polarity: float
    label: SentimentLabel
    escalation_score: float
    escalation_level: EscalationLevel
    triggers: tuple[EscalationTrigger, ...] = ()
    positive_hits: tuple[str, ...] = ()
    negative_hits: tuple[str, ...] = ()

    @property
    def needs_escalation(self) -> bool:
        return self.escalation_level in (EscalationLevel.HIGH, EscalationLevel.CRITICAL)


_WORD_RE = re.compile(r"[a-z']+")

_LEXICON: dict[str, float] = {
    "great": 1.6, "excellent": 2.2, "awesome": 2.0, "happy": 1.5, "pleased": 1.5,
    "thank": 1.0, "thanks": 1.2, "appreciate": 1.5, "appreciated": 1.5, "helpful": 1.4,
    "resolved": 1.3, "smooth": 1.2, "love": 2.0, "wonderful": 2.0, "perfect": 2.0,
    "satisfied": 1.4, "fantastic": 2.2, "prompt": 1.1, "clear": 0.9, "good": 1.0,
    "bad": -1.5, "poor": -1.5, "terrible": -2.4, "horrible": -2.4, "awful": -2.3,
    "angry": -2.1, "frustrated": -1.9, "frustrating": -1.9, "unacceptable": -2.5,
    "disappointed": -1.8, "broken": -1.7, "failed": -1.8, "failure": -1.8, "delay": -1.2,
    "delayed": -1.2, "worst": -2.5, "furious": -2.6, "ridiculous": -2.0, "issue": -0.8,
    "problem": -0.9, "bug": -1.1, "error": -1.1, "outage": -2.0, "refund": -1.2,
    "cancel": -1.5, "cancelled": -1.6, "useless": -2.2, "ignored": -1.8, "complaint": -1.7,
}

_NEGATIONS = frozenset({"not", "never", "no", "hardly", "barely", "neither", "nor", "isn't", "wasn't", "don't", "didn't", "can't", "won't"})
_INTENSIFIERS: dict[str, float] = {
    "very": 1.4, "extremely": 1.7, "completely": 1.6, "totally": 1.5, "really": 1.3, "absolutely": 1.7, "incredibly": 1.6,
}

_ESCALATION_PATTERNS: tuple[tuple[str, re.Pattern[str], float], ...] = (
    ("legal_threat", re.compile(r"\b(lawyer|attorney|lawsuit|sue|legal action|regulatory complaint|attorney general)\b", re.I), 45.0),
    ("churn_risk", re.compile(r"\b(cancel (my|our) (account|subscription|contract)|switching to|terminate our agreement|churn)\b", re.I), 32.0),
    ("executive_escalation", re.compile(r"\b(speak to (a|your) manager|escalat(e|ing) this|cc[' ]?ing (your|the) ceo|board of directors)\b", re.I), 28.0),
    ("sla_breach", re.compile(r"\b(sla breach|outage|production down|sev[- ]?1|critical downtime|system down)\b", re.I), 35.0),
    ("public_reputation", re.compile(r"\b(chargeback|better business bureau|post (this )?on (twitter|linkedin|reddit)|bad review)\b", re.I), 26.0),
    ("repeat_contact", re.compile(r"\b(third time|fourth time|still waiting|no response for \d+|follow[- ]?up #\d+)\b", re.I), 18.0),
)


class SentimentEscalationDetector:
    """Computes message sentiment polarity and flags escalation risks."""

    def __init__(self, *, high_threshold: float = 35.0, critical_threshold: float = 65.0) -> None:
        self.high_threshold = high_threshold
        self.critical_threshold = critical_threshold

    def analyze(self, subject: str, body: str) -> SentimentReport:
        """Analyze email subject and body for polarity and escalation cues."""
        text = f"{subject}\n{body}".strip()
        tokens = _WORD_RE.findall(text.lower())

        score_sum = 0.0
        pos_hits: list[str] = []
        neg_hits: list[str] = []

        for idx, token in enumerate(tokens):
            base = _LEXICON.get(token)
            if base is None:
                continue
            window = tokens[max(0, idx - 3) : idx]
            multiplier = 1.0
            for prev in window:
                if prev in _INTENSIFIERS:
                    multiplier *= _INTENSIFIERS[prev]
                if prev in _NEGATIONS:
                    multiplier *= -0.9
            adjusted = base * multiplier
            score_sum += adjusted
            if adjusted > 0:
                pos_hits.append(token)
            elif adjusted < 0:
                neg_hits.append(token)

        normalizer = max(3.0, (len(pos_hits) + len(neg_hits)) * 1.6)
        polarity = round(max(-1.0, min(1.0, score_sum / normalizer)), 3)
        label = self._label_polarity(polarity)

        triggers: list[EscalationTrigger] = []
        esc_score = 0.0
        for category, pattern, severity in _ESCALATION_PATTERNS:
            match = pattern.search(text)
            if match:
                triggers.append(EscalationTrigger(category=category, severity=severity, excerpt=match.group(0)))
                esc_score += severity

        if polarity <= -0.5:
            esc_score += 20.0
        elif polarity <= -0.25:
            esc_score += 10.0

        shout_words = [w for w in re.findall(r"\b[A-Z]{4,}\b", text) if w not in {"HTTP", "HTML", "SMTP", "JSON"}]
        if len(shout_words) >= 3:
            esc_score += 12.0
            triggers.append(EscalationTrigger(category="shouting_caps", severity=12.0, excerpt=", ".join(shout_words[:4])))

        if text.count("!") >= 3 or "?!" in text or "??" in text:
            esc_score += 8.0
            triggers.append(EscalationTrigger(category="emphatic_punctuation", severity=8.0, excerpt="Repeated !/?"))

        esc_score = min(100.0, round(esc_score, 2))
        level = self._classify_escalation(esc_score)
        return SentimentReport(
            polarity=polarity,
            label=label,
            escalation_score=esc_score,
            escalation_level=level,
            triggers=tuple(triggers),
            positive_hits=tuple(dict.fromkeys(pos_hits)),
            negative_hits=tuple(dict.fromkeys(neg_hits)),
        )

    def _label_polarity(self, polarity: float) -> SentimentLabel:
        if polarity <= -0.55:
            return SentimentLabel.VERY_NEGATIVE
        if polarity <= -0.15:
            return SentimentLabel.NEGATIVE
        if polarity >= 0.55:
            return SentimentLabel.VERY_POSITIVE
        if polarity >= 0.15:
            return SentimentLabel.POSITIVE
        return SentimentLabel.NEUTRAL

    def _classify_escalation(self, score: float) -> EscalationLevel:
        if score >= self.critical_threshold:
            return EscalationLevel.CRITICAL
        if score >= self.high_threshold:
            return EscalationLevel.HIGH
        if score >= 15.0:
            return EscalationLevel.WATCH
        return EscalationLevel.NONE
