"""Smart quick-reply suggestion generator for MailGenius."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re


class MessageIntent(str, Enum):
    """Detected conversational intent used to pick smart replies."""

    SCHEDULING = "scheduling"
    APPROVAL = "approval"
    DOCUMENT_REQUEST = "document_request"
    QUESTION = "question"
    GRATITUDE = "gratitude"
    ISSUE_REPORT = "issue_report"
    INTRODUCTION = "introduction"
    GENERAL = "general"


@dataclass(frozen=True)
class QuickReply:
    """Single one-click reply candidate."""

    label: str
    text: str
    intent: MessageIntent
    stance: str
    confidence: float


_INTENT_PATTERNS: tuple[tuple[MessageIntent, tuple[re.Pattern[str], ...]], ...] = (
    (
        MessageIntent.SCHEDULING,
        (
            re.compile(r"\b(schedule|meet|meeting|call|sync|availability|free (on|this|next)|calendar|time slot)\b", re.I),
        ),
    ),
    (
        MessageIntent.APPROVAL,
        (
            re.compile(r"\b(approve|approval|sign[- ]off|green light|okay to proceed|go ahead|can we proceed)\b", re.I),
        ),
    ),
    (
        MessageIntent.DOCUMENT_REQUEST,
        (
            re.compile(r"\b(send (me|over|us)|share the|attach|could you forward|latest version|deck|report|invoice)\b", re.I),
        ),
    ),
    (
        MessageIntent.ISSUE_REPORT,
        (
            re.compile(r"\b(bug|error|broken|issue|outage|not working|failed|crash|problem with)\b", re.I),
        ),
    ),
    (
        MessageIntent.GRATITUDE,
        (
            re.compile(r"\b(thank you|thanks (so much|a lot|for)|appreciate (it|your)|grateful)\b", re.I),
        ),
    ),
    (
        MessageIntent.INTRODUCTION,
        (
            re.compile(r"\b(nice to meet|introducing|wanted to connect|reaching out to introduce|great meeting)\b", re.I),
        ),
    ),
    (
        MessageIntent.QUESTION,
        (
            re.compile(r"\?\s*$", re.M),
            re.compile(r"\b(could you|can you|do you know|what is|when will|where can|how do)\b", re.I),
        ),
    ),
)

_REPLY_BANK: dict[MessageIntent, tuple[tuple[str, str, str], ...]] = {
    MessageIntent.SCHEDULING: (
        ("Works for me", "That time works for me — please send over a calendar invite.", "positive"),
        ("Suggest another time", "Thanks for reaching out. Could we move this to tomorrow afternoon instead?", "defer"),
        ("Async instead", "My calendar is tight this week — happy to handle this over email if that works.", "neutral"),
    ),
    MessageIntent.APPROVAL: (
        ("Approved", "Looks good to me — approved to proceed.", "positive"),
        ("Need minor edits", "Almost there! Could we review one small detail before finalizing?", "neutral"),
        ("Hold for review", "Please hold off for now; I will review and share feedback shortly.", "defer"),
    ),
    MessageIntent.DOCUMENT_REQUEST: (
        ("Sending shortly", "Happy to help — I will share the requested file shortly.", "positive"),
        ("Confirm scope", "Just to confirm, do you need the latest draft or the final signed version?", "neutral"),
        ("Will follow up", "I am pulling that together now and will send it over by end of day.", "defer"),
    ),
    MessageIntent.ISSUE_REPORT: (
        ("Investigating", "Thanks for flagging this. I am looking into it and will update you shortly.", "positive"),
        ("Request details", "Could you share a screenshot or exact error message so we can reproduce this?", "neutral"),
        ("Escalating", "I have escalated this to the team to investigate right away.", "positive"),
    ),
    MessageIntent.GRATITUDE: (
        ("You're welcome", "You're very welcome! Happy to help anytime.", "positive"),
        ("Glad it helped", "Glad that was helpful — let me know if anything else comes up.", "positive"),
        ("Anytime", "Of course! Reach out anytime.", "neutral"),
    ),
    MessageIntent.INTRODUCTION: (
        ("Nice to meet you", "Great to meet you! Looking forward to connecting soon.", "positive"),
        ("Share availability", "Thanks for the intro — happy to grab 15 minutes next week if helpful.", "positive"),
        ("Acknowledge", "Thanks for introducing yourself; I will keep this in mind.", "neutral"),
    ),
    MessageIntent.QUESTION: (
        ("On it", "Good question — let me check and get back to you shortly.", "defer"),
        ("Yes", "Yes, that sounds right. Let me know if you need more detail.", "positive"),
        ("Let's clarify", "Could you share a bit more context so I can give you an accurate answer?", "neutral"),
    ),
    MessageIntent.GENERAL: (
        ("Got it", "Thanks for the update — noted!", "positive"),
        ("Will reply soon", "Received, thanks. I will review and follow up soon.", "defer"),
        ("Sounds good", "Sounds good to me. Thanks!", "positive"),
    ),
}

_NOREPLY_RE = re.compile(r"\b(no[-_.]?reply|do[-_.]?not[-_.]?reply|mailer-daemon)\b", re.I)


class QuickReplyGenerator:
    """Produces ranked smart reply chips from an incoming message's intent."""

    def detect_intent(self, subject: str, body: str) -> tuple[MessageIntent, float]:
        """Classify primary intent and return a confidence score in [0, 1]."""
        text = f"{subject}\n{body}".strip()
        if not text:
            return MessageIntent.GENERAL, 0.3

        scores: dict[MessageIntent, int] = {}
        for intent, patterns in _INTENT_PATTERNS:
            hits = sum(len(p.findall(text)) for p in patterns)
            if hits > 0:
                scores[intent] = hits

        if not scores:
            return MessageIntent.GENERAL, 0.45

        best_intent, best_hits = max(scores.items(), key=lambda pair: pair[1])
        total = sum(scores.values())
        confidence = round(min(0.96, 0.52 + 0.42 * (best_hits / total)), 3)
        return best_intent, confidence

    def suggest(
        self,
        *,
        sender: str,
        subject: str,
        body: str,
        max_suggestions: int = 3,
        include_greeting: bool = False,
        sender_first_name: str = "",
    ) -> list[QuickReply]:
        """Return up to `max_suggestions` quick replies, or empty for no-reply mail."""
        if max_suggestions <= 0 or _NOREPLY_RE.search(sender or ""):
            return []

        intent, confidence = self.detect_intent(subject, body)
        templates = _REPLY_BANK.get(intent, _REPLY_BANK[MessageIntent.GENERAL])
        results: list[QuickReply] = []
        prefix = f"Hi {sender_first_name}, " if (include_greeting and sender_first_name) else ""

        for idx, (label, text, stance) in enumerate(templates[:max_suggestions]):
            adj_conf = round(max(0.25, confidence - idx * 0.06), 3)
            reply_text = f"{prefix}{text[0].lower() + text[1:]}" if prefix and not text.startswith("I ") else f"{prefix}{text}"
            results.append(
                QuickReply(
                    label=label,
                    text=reply_text,
                    intent=intent,
                    stance=stance,
                    confidence=adj_conf,
                )
            )
        return results
