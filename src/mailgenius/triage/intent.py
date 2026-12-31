"""Lexical and structural email intent classifier (ask, fyi, action, approval)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from mailgenius.core.models import EmailMessage, IntentLabel
from mailgenius.triage.base import BaseTriageClassifier, TriageContext, TriageResult


@dataclass(frozen=True, slots=True)
class _IntentRule:
    intent: IntentLabel
    pattern: re.Pattern[str]
    weight: float
    tag: str


_INTENT_RULES: tuple[_IntentRule, ...] = (
    # Approval signals
    _IntentRule(
        IntentLabel.APPROVAL,
        re.compile(r"\b(approve|approval|sign[- ]?off|authorize|greenlight|lgtm)\b", re.IGNORECASE),
        0.48,
        "approval_keyword",
    ),
    _IntentRule(
        IntentLabel.APPROVAL,
        re.compile(r"\b(please\s+confirm|ready\s+for\s+review|pending\s+your\s+approval|needs?\s+sign[- ]?off)\b", re.IGNORECASE),
        0.42,
        "approval_request_phrase",
    ),
    _IntentRule(
        IntentLabel.APPROVAL,
        re.compile(r"\b(budget|invoice|po\s*#?\d+|expense|contract|pr\s*#?\d+)\b", re.IGNORECASE),
        0.18,
        "approval_artifact",
    ),
    # Action signals
    _IntentRule(
        IntentLabel.ACTION,
        re.compile(r"\b(action\s+required|todo|to-do|please\s+(?:send|update|submit|complete|fix|review|upload|share|deploy))\b", re.IGNORECASE),
        0.46,
        "explicit_action",
    ),
    _IntentRule(
        IntentLabel.ACTION,
        re.compile(r"\b(by\s+(?:eod|cob|today|tomorrow|monday|tuesday|wednesday|thursday|friday|\d{1,2}/\d{1,2})|deadline|due\s+date)\b", re.IGNORECASE),
        0.34,
        "deadline_marker",
    ),
    _IntentRule(
        IntentLabel.ACTION,
        re.compile(r"\b(assigned\s+to\s+you|follow\s+up|next\s+steps?|deliverable)\b", re.IGNORECASE),
        0.30,
        "task_assignment",
    ),
    # Ask signals
    _IntentRule(
        IntentLabel.ASK,
        re.compile(r"\b(could\s+you|can\s+you|would\s+you|do\s+you\s+know|any\s+update|wondering\s+if|quick\s+question)\b", re.IGNORECASE),
        0.44,
        "question_opener",
    ),
    _IntentRule(
        IntentLabel.ASK,
        re.compile(r"\b(what|when|where|who|why|how)\b[^.?!\n]{3,120}\?", re.IGNORECASE),
        0.42,
        "wh_question",
    ),
    _IntentRule(
        IntentLabel.ASK,
        re.compile(r"\?\s*$", re.MULTILINE),
        0.26,
        "trailing_question_mark",
    ),
    # FYI signals
    _IntentRule(
        IntentLabel.FYI,
        re.compile(r"\b(fyi|for\s+your\s+information|no\s+action\s+(?:required|needed)|just\s+sharing|heads\s+up|digest|weekly\s+update|status\s+update)\b", re.IGNORECASE),
        0.52,
        "fyi_marker",
    ),
    _IntentRule(
        IntentLabel.FYI,
        re.compile(r"\b(recap|summary|meeting\s+notes|minutes|announcement|release\s+notes)\b", re.IGNORECASE),
        0.30,
        "informational_artifact",
    ),
)

_PRIORITY_TIEBREAK: dict[IntentLabel, int] = {
    IntentLabel.APPROVAL: 4,
    IntentLabel.ACTION: 3,
    IntentLabel.ASK: 2,
    IntentLabel.FYI: 1,
    IntentLabel.UNKNOWN: 0,
}


class IntentClassifier(BaseTriageClassifier):
    """Classify an email into ask, fyi, action, or approval intent."""

    def __init__(self, *, subject_boost: float = 1.35, min_confidence: float = 0.25) -> None:
        super().__init__("intent")
        self.subject_boost = subject_boost
        self.min_confidence = min_confidence

    def classify(
        self,
        message: EmailMessage,
        context: TriageContext | None = None,
    ) -> TriageResult:
        subject = message.subject or ""
        body = (message.body_text or "")[:4000]
        raw_scores: dict[IntentLabel, float] = {
            IntentLabel.ASK: 0.0,
            IntentLabel.FYI: 0.0,
            IntentLabel.ACTION: 0.0,
            IntentLabel.APPROVAL: 0.0,
        }
        reasons: list[str] = []

        for rule in _INTENT_RULES:
            matched = False
            if rule.pattern.search(subject):
                raw_scores[rule.intent] += rule.weight * self.subject_boost
                reasons.append(f"subject:{rule.tag}")
                matched = True
            if rule.pattern.search(body):
                raw_scores[rule.intent] += rule.weight
                if not matched:
                    reasons.append(f"body:{rule.tag}")

        # Direct single-line questions with few words strongly indicate ASK.
        if "?" in subject:
            raw_scores[IntentLabel.ASK] += 0.30
            reasons.append("subject:question_mark")

        # Pure CC messages without direct recipient addressing lean FYI.
        if context and context.recipient_addresses:
            to_addrs = {addr.address for addr in message.recipients}
            cc_addrs = {addr.address for addr in message.cc}
            if not (to_addrs & context.recipient_addresses) and (cc_addrs & context.recipient_addresses):
                raw_scores[IntentLabel.FYI] += 0.25
                reasons.append("header:cc_only")

        best_intent = max(
            raw_scores,
            key=lambda lbl: (raw_scores[lbl], _PRIORITY_TIEBREAK[lbl]),
        )
        best_raw = raw_scores[best_intent]
        total_raw = sum(raw_scores.values())

        if best_raw < self.min_confidence:
            return self.make_result(
                0.35,
                label=IntentLabel.FYI.value,
                reasons=("default_fyi_no_strong_signal",),
                signals={k.value: 0.0 for k in raw_scores},
                intent=IntentLabel.FYI,
            )

        confidence = min(1.0, 0.45 + 0.55 * (best_raw / max(total_raw, best_raw, 1e-6)))
        normalized_signals = {
            k.value: (v / total_raw if total_raw > 0 else 0.0) for k, v in raw_scores.items()
        }
        return self.make_result(
            confidence,
            label=best_intent.value,
            reasons=reasons[:8],
            signals=normalized_signals,
            intent=best_intent,
        )
