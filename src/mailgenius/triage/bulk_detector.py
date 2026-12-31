"""Newsletter, marketing, and automated bulk-mail detector."""

from __future__ import annotations

import re

from mailgenius.core.models import EmailMessage, IntentLabel
from mailgenius.triage.base import BaseTriageClassifier, TriageContext, TriageResult, clamp_score

_BULK_PRECEDENCE = frozenset({"bulk", "list", "junk"})
_UNSUBSCRIBE_RE = re.compile(
    r"\b(unsubscribe|opt[- ]?out|manage\s+(?:your\s+)?(?:email\s+)?preferences|"
    r"view\s+(?:this\s+email\s+)?in\s+(?:your\s+)?browser|update\s+subscription)\b",
    re.IGNORECASE,
)
_PROMO_SUBJECT_RE = re.compile(
    r"\b(newsletter|weekly\s+digest|monthly\s+update|roundup|%\s*off|limited[- ]time|"
    r"special\s+offer|webinar|flash\s+sale|edition\s*#?\d+|issue\s*#?\d+)\b",
    re.IGNORECASE,
)
_BULK_SENDER_RE = re.compile(
    r"^(no[-_.]?reply|do[-_.]?not[-_.]?reply|news|newsletter|marketing|digest|updates?|hello|team|info|promo)$",
    re.IGNORECASE,
)
_ESP_HEADERS = (
    "X-Mailgun-Tag",
    "X-MC-User",
    "X-SG-EID",
    "X-Campaign-ID",
    "X-SFDC-LK",
    "Feedback-ID",
    "X-SES-Outgoing",
)


class BulkMailDetector(BaseTriageClassifier):
    """Detect newsletters, marketing campaigns, and automated bulk mail."""

    def __init__(self, *, threshold: float = 0.65) -> None:
        super().__init__("bulk")
        self.threshold = threshold

    def classify(
        self,
        message: EmailMessage,
        context: TriageContext | None = None,
    ) -> TriageResult:
        score = 0.0
        signals: dict[str, float] = {}
        reasons: list[str] = []

        # 1. RFC 2369 / 2919 / 3834 bulk and list headers.
        if message.get_header("List-Unsubscribe"):
            score += 0.42
            signals["list_unsubscribe_header"] = 0.42
            reasons.append("list_unsubscribe_header")
        if message.get_header("List-Unsubscribe-Post"):
            score += 0.15
            signals["one_click_unsubscribe"] = 0.15
            reasons.append("one_click_unsubscribe")
        if message.get_header("List-Id"):
            score += 0.30
            signals["list_id_header"] = 0.30
            reasons.append("list_id_header")

        precedence = message.get_header("Precedence").strip().lower()
        if precedence in _BULK_PRECEDENCE:
            score += 0.35
            signals["precedence_bulk"] = 0.35
            reasons.append(f"precedence_{precedence}")

        auto_submitted = message.get_header("Auto-Submitted").strip().lower()
        if auto_submitted and auto_submitted != "no":
            score += 0.25
            signals["auto_submitted"] = 0.25
            reasons.append("auto_submitted_header")

        # 2. Known ESP / campaign tracking headers.
        matched_esp = [hdr for hdr in _ESP_HEADERS if message.get_header(hdr)]
        if matched_esp:
            esp_weight = min(0.25, 0.12 * len(matched_esp))
            score += esp_weight
            signals["esp_headers"] = esp_weight
            reasons.append(f"esp_headers:{','.join(matched_esp[:2])}")

        # 3. Sender local-part heuristics.
        if _BULK_SENDER_RE.match(message.sender.local_part):
            score += 0.16
            signals["bulk_sender_local"] = 0.16
            reasons.append("bulk_sender_local_part")

        # 4. Subject & body copy patterns.
        if _PROMO_SUBJECT_RE.search(message.subject):
            score += 0.18
            signals["promo_subject"] = 0.18
            reasons.append("promo_subject_cue")

        body_sample = message.body_text or message.body_html
        if body_sample and _UNSUBSCRIBE_RE.search(body_sample[-2500:]):
            score += 0.24
            signals["unsubscribe_footer"] = 0.24
            reasons.append("unsubscribe_footer_text")

        # 5. HTML-heavy messages with high hyperlink counts suggest marketing templates.
        if message.body_html:
            link_count = len(re.findall(r"href\s*=", message.body_html, re.IGNORECASE))
            if link_count >= 12:
                score += 0.15
                signals["high_link_density"] = 0.15
                reasons.append("high_html_link_count")

        # 6. Direct replies in existing human conversations dampen bulk score.
        if message.is_reply and context is not None and context.thread_message_count >= 2:
            score -= 0.25
            signals["reply_thread_damping"] = -0.25
            reasons.append("active_reply_thread")

        final_score = clamp_score(score)
        is_bulk = final_score >= self.threshold
        return self.make_result(
            final_score,
            label="bulk" if is_bulk else "personal",
            reasons=reasons,
            signals=signals,
            intent=IntentLabel.BULK if is_bulk else None,
        )
