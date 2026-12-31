"""Smart inbox folder router for MailGenius triage."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import re
from typing import Mapping, Sequence


class InboxFolder(str, Enum):
    """Canonical destination folders for routed mail."""

    PRIMARY = "Primary"
    FINANCE = "Finance"
    UPDATES = "Updates"
    NEWSLETTERS = "Newsletters"
    PROMOTIONS = "Promotions"
    SOCIAL = "Social"
    SPAM = "Spam"
    QUARANTINE = "Quarantine"


@dataclass(frozen=True)
class RoutingInput:
    """Normalized metadata and signal scores passed to the inbox router."""

    sender: str
    subject: str
    body: str
    headers: Mapping[str, str] = field(default_factory=dict)
    labels: tuple[str, ...] = ()
    phishing_score: float = 0.0
    spam_score: float = 0.0
    explicit_folder: str | None = None
    is_vip: bool = False


@dataclass(frozen=True)
class RoutingDecision:
    """Folder routing decision with confidence and explanatory trail."""

    folder: str
    confidence: float
    reason: str
    alternatives: tuple[tuple[str, float], ...] = ()
    auto_archive: bool = False


_FOLDER_KEYWORDS: dict[InboxFolder, tuple[str, ...]] = {
    InboxFolder.FINANCE: (
        "invoice", "receipt", "payment", "statement", "billing", "wire transfer", "tax", "payroll",
    ),
    InboxFolder.UPDATES: (
        "order confirmation", "shipped", "tracking number", "flight", "itinerary", "booking", "status update", "alert",
    ),
    InboxFolder.NEWSLETTERS: (
        "newsletter", "digest", "weekly roundup", "issue #", "edition", "read more", "view in browser",
    ),
    InboxFolder.PROMOTIONS: (
        "sale", "discount", "% off", "coupon", "promo code", "flash deal", "special offer", "free shipping",
    ),
    InboxFolder.SOCIAL: (
        "mentioned you", "commented on", "liked your", "connection request", "new follower", "tagged you", "invited you",
    ),
}

_SOCIAL_DOMAINS = frozenset(
    {"linkedin.com", "github.com", "x.com", "twitter.com", "facebookmail.com", "slack.com", "discord.com"}
)
_EMAIL_DOMAIN_RE = re.compile(r"@([A-Za-z0-9.\-]+\.[A-Za-z]{2,})")


def _sender_domain(sender: str) -> str:
    match = _EMAIL_DOMAIN_RE.search(sender or "")
    return match.group(1).lower() if match else ""


class InboxRouter:
    """Routes messages into inbox folders using security gates and weighted signals."""

    def __init__(
        self,
        *,
        quarantine_threshold: float = 70.0,
        spam_threshold: float = 55.0,
        auto_archive_folders: Sequence[str] = (InboxFolder.NEWSLETTERS.value, InboxFolder.PROMOTIONS.value),
    ) -> None:
        self.quarantine_threshold = quarantine_threshold
        self.spam_threshold = spam_threshold
        self.auto_archive_folders = frozenset(auto_archive_folders)

    def route(self, item: RoutingInput) -> RoutingDecision:
        """Select the highest-confidence destination folder for an email."""
        if item.phishing_score >= self.quarantine_threshold:
            return RoutingDecision(
                folder=InboxFolder.QUARANTINE.value,
                confidence=round(min(0.99, item.phishing_score / 100.0), 3),
                reason=f"Phishing score {item.phishing_score:.1f} exceeded quarantine threshold",
                auto_archive=True,
            )

        if item.spam_score >= self.spam_threshold:
            return RoutingDecision(
                folder=InboxFolder.SPAM.value,
                confidence=round(min(0.98, item.spam_score / 100.0), 3),
                reason=f"Spam score {item.spam_score:.1f} exceeded spam threshold",
                auto_archive=True,
            )

        if item.explicit_folder:
            return RoutingDecision(
                folder=item.explicit_folder,
                confidence=1.0,
                reason="Explicit rule override",
                auto_archive=item.explicit_folder in self.auto_archive_folders,
            )

        if item.is_vip:
            return RoutingDecision(
                folder=InboxFolder.PRIMARY.value,
                confidence=0.95,
                reason="Sender marked as VIP",
                auto_archive=False,
            )

        scores = self._score_categories(item)
        ranked = sorted(scores.items(), key=lambda pair: pair[1], reverse=True)
        top_folder, top_score = ranked[0]

        if top_score < 2.0:
            return RoutingDecision(
                folder=InboxFolder.PRIMARY.value,
                confidence=0.65,
                reason="No strong secondary category signals; defaulted to Primary",
                alternatives=tuple((f.value, round(s, 2)) for f, s in ranked[:3] if s > 0),
                auto_archive=False,
            )

        total = sum(s for _, s in ranked if s > 0) or top_score
        confidence = round(min(0.95, 0.45 + 0.5 * (top_score / total)), 3)
        alternatives = tuple((f.value, round(s, 2)) for f, s in ranked[1:4] if s > 0)
        return RoutingDecision(
            folder=top_folder.value,
            confidence=confidence,
            reason=f"Matched {top_folder.value.lower()} signals (score={top_score:.1f})",
            alternatives=alternatives,
            auto_archive=top_folder.value in self.auto_archive_folders,
        )

    def _score_categories(self, item: RoutingInput) -> dict[InboxFolder, float]:
        hdrs = {k.lower(): v.lower() for k, v in item.headers.items()}
        domain = _sender_domain(item.sender)
        text = f"{item.subject}\n{item.body}".lower()
        labels = {lbl.lower() for lbl in item.labels}

        scores: dict[InboxFolder, float] = {
            InboxFolder.FINANCE: 0.0,
            InboxFolder.UPDATES: 0.0,
            InboxFolder.NEWSLETTERS: 0.0,
            InboxFolder.PROMOTIONS: 0.0,
            InboxFolder.SOCIAL: 0.0,
        }

        for folder, keywords in _FOLDER_KEYWORDS.items():
            for kw in keywords:
                if kw in text:
                    scores[folder] += 1.5
            if folder.value.lower() in labels:
                scores[folder] += 4.0

        if "list-unsubscribe" in hdrs:
            scores[InboxFolder.NEWSLETTERS] += 2.0
            scores[InboxFolder.PROMOTIONS] += 1.0
        if "list-id" in hdrs:
            scores[InboxFolder.NEWSLETTERS] += 2.5
        if hdrs.get("auto-submitted", "") not in ("", "no"):
            scores[InboxFolder.UPDATES] += 1.5
        if hdrs.get("precedence", "") == "bulk":
            scores[InboxFolder.NEWSLETTERS] += 1.0
            scores[InboxFolder.PROMOTIONS] += 1.0

        if any(domain == sd or domain.endswith(f".{sd}") for sd in _SOCIAL_DOMAINS):
            scores[InboxFolder.SOCIAL] += 3.5

        if any(tok in item.sender.lower() for tok in ("billing@", "invoice@", "receipts@", "accounting@")):
            scores[InboxFolder.FINANCE] += 3.0
        if any(tok in item.sender.lower() for tok in ("noreply@", "no-reply@", "notifications@")):
            scores[InboxFolder.UPDATES] += 2.0

        return scores

    def route_batch(self, items: Sequence[RoutingInput]) -> list[RoutingDecision]:
        """Route a sequence of messages in order."""
        return [self.route(item) for item in items]
