"""Weighted multi-signal urgency and priority scoring engine."""

from __future__ import annotations

import re

from mailgenius.core.config import TriageSettings
from mailgenius.core.models import EmailMessage, PriorityLevel
from mailgenius.triage.base import BaseTriageClassifier, TriageContext, TriageResult, clamp_score

_URGENT_PATTERNS: tuple[tuple[re.Pattern[str], float, str], ...] = (
    (re.compile(r"\b(outage|sev[- ]?[01]|p0|p1|incident|down|security\s+breach|compromised)\b", re.IGNORECASE), 0.45, "critical_incident"),
    (re.compile(r"\b(urgent|asap|immediately|critical|emergency|blocker|escalat(?:e|ed|ion))\b", re.IGNORECASE), 0.35, "urgency_keyword"),
    (re.compile(r"\b(action\s+required|deadline|due\s+today|by\s+eod|time[- ]sensitive)\b", re.IGNORECASE), 0.22, "time_sensitive"),
    (re.compile(r"\b(invoice\s+overdue|past\s+due|final\s+notice|expir(?:es|ing)\s+today)\b", re.IGNORECASE), 0.30, "overdue_or_expiring"),
)

_LOW_PRIORITY_PATTERNS: tuple[tuple[re.Pattern[str], float, str], ...] = (
    (re.compile(r"\b(no\s+rush|whenever\s+you\s+have\s+time|low\s+priority|optional|fyi)\b", re.IGNORECASE), -0.18, "low_urgency_phrase"),
    (re.compile(r"\b(newsletter|digest|unsubscribe|promotional|weekly\s+roundup)\b", re.IGNORECASE), -0.28, "bulk_content_hint"),
)


class PriorityScorer(BaseTriageClassifier):
    """Compute a normalized priority score in ``[0.0, 1.0]`` and map it to a tier."""

    def __init__(self, settings: TriageSettings | None = None) -> None:
        super().__init__("priority")
        self.settings = settings or TriageSettings()

    def classify(
        self,
        message: EmailMessage,
        context: TriageContext | None = None,
    ) -> TriageResult:
        score = 0.35
        signals: dict[str, float] = {"base": score}
        reasons: list[str] = []

        # 1. Explicit RFC priority / importance headers.
        header_delta, header_reason = self._header_signal(message)
        if header_delta != 0.0:
            score += header_delta
            signals["headers"] = header_delta
            reasons.append(header_reason)

        # 2. Subject + body urgency keywords.
        text = f"{message.subject}\n{message.body_text[:2000]}"
        keyword_delta = 0.0
        for pattern, weight, tag in _URGENT_PATTERNS:
            if pattern.search(text):
                multiplier = 1.25 if pattern.search(message.subject) else 1.0
                contribution = weight * multiplier
                keyword_delta += contribution
                reasons.append(tag)
        for pattern, penalty, tag in _LOW_PRIORITY_PATTERNS:
            if pattern.search(text):
                keyword_delta += penalty
                reasons.append(tag)
        keyword_delta = max(-0.35, min(0.50, keyword_delta))
        if keyword_delta != 0.0:
            score += keyword_delta
            signals["keywords"] = keyword_delta

        # 3. Direct vs. CC addressing and active thread depth.
        if context is not None:
            if context.recipient_addresses:
                to_addrs = {addr.address for addr in message.recipients}
                cc_addrs = {addr.address for addr in message.cc}
                if to_addrs & context.recipient_addresses:
                    score += 0.08
                    signals["direct_to"] = 0.08
                    reasons.append("addressed_directly")
                elif cc_addrs & context.recipient_addresses:
                    score -= 0.08
                    signals["cc_only"] = -0.08
                    reasons.append("cc_only")

            if context.thread_message_count >= 4:
                score += 0.06
                signals["active_thread"] = 0.06
                reasons.append("active_thread")

            if context.sender_contact is not None and context.sender_contact.is_vip:
                score += 0.20
                signals["vip_contact"] = 0.20
                reasons.append("vip_sender")
            elif message.sender.address in context.vip_addresses or message.sender.domain in context.vip_domains:
                score += 0.18
                signals["vip_list"] = 0.18
                reasons.append("vip_list_match")

            vip_override = context.metadata.get("vip_score")
            if isinstance(vip_override, (int, float)) and vip_override >= 0.7:
                boost = 0.12
                score += boost
                signals["vip_score_boost"] = boost
                reasons.append("high_vip_score")

            bulk_score = context.metadata.get("bulk_score")
            if isinstance(bulk_score, (int, float)) and bulk_score >= self.settings.bulk_threshold:
                penalty = -0.35
                score += penalty
                signals["bulk_dampening"] = penalty
                reasons.append("bulk_dampened")

        # 4. Exclamation / all-caps urgency cues in subject.
        if message.subject.count("!") >= 2:
            score += 0.05
            signals["punctuation"] = 0.05
            reasons.append("exclamation_emphasis")

        final_score = clamp_score(score)
        level = self.score_to_level(final_score)
        return self.make_result(
            final_score,
            label=level.value,
            reasons=reasons,
            signals=signals,
            priority=level,
        )

    def score_to_level(self, score: float) -> PriorityLevel:
        if score >= self.settings.urgent_threshold:
            return PriorityLevel.URGENT
        if score >= self.settings.high_priority_threshold:
            return PriorityLevel.HIGH
        if score >= 0.35:
            return PriorityLevel.NORMAL
        return PriorityLevel.LOW

    @staticmethod
    def _header_signal(message: EmailMessage) -> tuple[float, str]:
        importance = message.get_header("Importance").strip().lower()
        x_priority = message.get_header("X-Priority").strip()
        if importance == "high" or x_priority.startswith(("1", "2")):
            return (0.22, "header_high_importance")
        if importance == "low" or x_priority.startswith(("4", "5")):
            return (-0.15, "header_low_importance")
        return (0.0, "")
