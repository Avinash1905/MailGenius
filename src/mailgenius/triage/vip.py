"""VIP sender and contact importance scoring."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable

from mailgenius.core.models import EmailMessage
from mailgenius.triage.base import BaseTriageClassifier, TriageContext, TriageResult, clamp_score

_EXECUTIVE_ROLE_RE = re.compile(
    r"\b(ceo|cto|cfo|coo|ciso|vp|vice\s+president|director|founder|co-founder|partner|head\s+of|board)\b",
    re.IGNORECASE,
)
_AUTOMATED_LOCAL_RE = re.compile(
    r"^(no[-_.]?reply|do[-_.]?not[-_.]?reply|mailer-daemon|notifications?|alerts?|updates?|newsletter|bounce|automated)$",
    re.IGNORECASE,
)
_FREE_MAIL_DOMAINS = frozenset(
    {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "icloud.com", "proton.me", "aol.com"}
)


class VipScorer(BaseTriageClassifier):
    """Score sender importance from explicit VIP lists, role cues, and history."""

    def __init__(
        self,
        *,
        vip_addresses: Iterable[str] = (),
        vip_domains: Iterable[str] = (),
        vip_threshold: float = 0.65,
    ) -> None:
        super().__init__("vip")
        self.vip_addresses = frozenset(addr.strip().lower() for addr in vip_addresses if addr.strip())
        self.vip_domains = frozenset(dom.strip().lower() for dom in vip_domains if dom.strip())
        self.vip_threshold = vip_threshold

    def classify(
        self,
        message: EmailMessage,
        context: TriageContext | None = None,
    ) -> TriageResult:
        sender = message.sender
        sender_addr = sender.address.lower()
        sender_domain = sender.domain.lower()
        local_part = sender.local_part.lower()

        score = 0.15
        signals: dict[str, float] = {"base": score}
        reasons: list[str] = []

        effective_addrs = self.vip_addresses | (context.vip_addresses if context else frozenset())
        effective_domains = self.vip_domains | (context.vip_domains if context else frozenset())

        if sender_addr in effective_addrs:
            score += 0.70
            signals["explicit_vip_address"] = 0.70
            reasons.append("explicit_vip_address")
        elif sender_domain in effective_domains and sender_domain not in _FREE_MAIL_DOMAINS:
            score += 0.45
            signals["vip_domain"] = 0.45
            reasons.append("vip_domain_match")

        if context is not None and context.sender_contact is not None:
            contact = context.sender_contact
            if contact.is_vip:
                score += 0.65
                signals["contact_vip_flag"] = 0.65
                reasons.append("contact_vip_flag")

            if contact.role and _EXECUTIVE_ROLE_RE.search(contact.role):
                score += 0.25
                signals["executive_role"] = 0.25
                reasons.append("executive_role")

            if contact.interaction_count > 0:
                # Logarithmic ramp up to +0.20 around ~50 interactions.
                engagement = min(0.20, 0.05 * math.log1p(contact.interaction_count))
                score += engagement
                signals["interaction_history"] = engagement
                reasons.append("known_correspondent")

            if contact.response_rate > 0.0:
                reply_bonus = min(0.20, 0.20 * clamp_score(contact.response_rate))
                score += reply_bonus
                signals["response_rate"] = reply_bonus
                reasons.append("high_response_rate")

            if "executive" in contact.tags or "customer" in contact.tags or "key_account" in contact.tags:
                score += 0.15
                signals["important_tag"] = 0.15
                reasons.append("important_contact_tag")

        # Fallback executive title check in sender display name or signature hint.
        if sender.display_name and _EXECUTIVE_ROLE_RE.search(sender.display_name):
            score += 0.15
            signals["display_name_role"] = 0.15
            reasons.append("display_name_role_cue")

        # Strong penalty for automated/no-reply senders unless explicitly VIP-listed.
        if _AUTOMATED_LOCAL_RE.match(local_part) and sender_addr not in effective_addrs:
            score -= 0.50
            signals["automated_sender_penalty"] = -0.50
            reasons.append("automated_sender_address")

        final_score = clamp_score(score)
        is_vip = final_score >= self.vip_threshold
        return self.make_result(
            final_score,
            label="vip" if is_vip else "standard",
            reasons=reasons,
            signals=signals,
        )
