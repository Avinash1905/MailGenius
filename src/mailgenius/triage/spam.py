"""Spam heuristic scorer and domain blocklist for MailGenius triage."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import re
from typing import Iterable, Mapping


class SpamDisposition(str, Enum):
    """Classification output for spam scoring."""

    HAM = "ham"
    SUSPECT = "suspect"
    SPAM = "spam"


@dataclass(frozen=True)
class RuleHit:
    """Single spam heuristic rule that triggered on a message."""

    rule: str
    points: float
    detail: str


@dataclass(frozen=True)
class SpamVerdict:
    """Final spam classification result."""

    score: float
    disposition: SpamDisposition
    hits: tuple[RuleHit, ...] = ()
    blocked_by: str | None = None
    allowlisted: bool = False

    @property
    def is_spam(self) -> bool:
        return self.disposition == SpamDisposition.SPAM


_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@([A-Za-z0-9.\-]+\.[A-Za-z]{2,})")
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_INVISIBLE_RE = re.compile(r"[\u200b-\u200f\u2060\ufeff]")

DEFAULT_SPAM_PHRASES: dict[str, float] = {
    "act now": 12.0,
    "100% free": 16.0,
    "claim your prize": 22.0,
    "limited time offer": 11.0,
    "no credit check": 18.0,
    "winner": 14.0,
    "risk-free": 12.0,
    "guaranteed income": 24.0,
    "double your money": 26.0,
    "click here now": 14.0,
    "dear friend": 10.0,
    "unclaimed funds": 22.0,
    "earn money fast": 22.0,
    "buy now": 8.0,
}


def _normalize_entry(entry: str) -> str:
    return entry.strip().lower().lstrip(".")


def _extract_address(sender: str) -> tuple[str, str]:
    match = _EMAIL_RE.search(sender or "")
    if not match:
        cleaned = sender.strip().lower()
        return cleaned, cleaned.split("@", 1)[1] if "@" in cleaned else cleaned
    return match.group(0).lower(), match.group(1).lower()


class DomainBlocklist:
    """Manages sender address and domain blocklists with allowlist precedence."""

    def __init__(
        self,
        blocked_domains: Iterable[str] = (),
        blocked_senders: Iterable[str] = (),
        allowed_domains: Iterable[str] = (),
        allowed_senders: Iterable[str] = (),
    ) -> None:
        self._blocked_domains: set[str] = {_normalize_entry(d) for d in blocked_domains if d.strip()}
        self._blocked_senders: set[str] = {_normalize_entry(s) for s in blocked_senders if s.strip()}
        self._allowed_domains: set[str] = {_normalize_entry(d) for d in allowed_domains if d.strip()}
        self._allowed_senders: set[str] = {_normalize_entry(s) for s in allowed_senders if s.strip()}

    def block_domain(self, domain: str) -> None:
        normalized = _normalize_entry(domain)
        if normalized:
            self._blocked_domains.add(normalized)
            self._allowed_domains.discard(normalized)

    def allow_domain(self, domain: str) -> None:
        normalized = _normalize_entry(domain)
        if normalized:
            self._allowed_domains.add(normalized)
            self._blocked_domains.discard(normalized)

    def block_sender(self, sender: str) -> None:
        addr, _ = _extract_address(sender)
        if addr:
            self._blocked_senders.add(addr)
            self._allowed_senders.discard(addr)

    def allow_sender(self, sender: str) -> None:
        addr, _ = _extract_address(sender)
        if addr:
            self._allowed_senders.add(addr)
            self._blocked_senders.discard(addr)

    def _matches_domain(self, domain: str, entries: set[str]) -> str | None:
        if not domain:
            return None
        for entry in entries:
            if domain == entry or domain.endswith(f".{entry}"):
                return entry
        return None

    def is_allowed(self, sender: str) -> bool:
        addr, domain = _extract_address(sender)
        if addr in self._allowed_senders:
            return True
        return self._matches_domain(domain, self._allowed_domains) is not None

    def blocked_match(self, sender: str) -> str | None:
        addr, domain = _extract_address(sender)
        if self.is_allowed(sender):
            return None
        if addr in self._blocked_senders:
            return f"sender:{addr}"
        domain_hit = self._matches_domain(domain, self._blocked_domains)
        return f"domain:{domain_hit}" if domain_hit else None

    def snapshot(self) -> dict[str, list[str]]:
        return {
            "blocked_domains": sorted(self._blocked_domains),
            "blocked_senders": sorted(self._blocked_senders),
            "allowed_domains": sorted(self._allowed_domains),
            "allowed_senders": sorted(self._allowed_senders),
        }


@dataclass(frozen=True)
class SpamConfig:
    """Thresholds and phrase weights for the heuristic spam filter."""

    suspect_threshold: float = 30.0
    spam_threshold: float = 55.0
    max_link_density: float = 0.08
    phrase_weights: Mapping[str, float] = field(default_factory=lambda: dict(DEFAULT_SPAM_PHRASES))


class SpamScorer:
    """Scores incoming messages using content, formatting, and header heuristics."""

    def __init__(
        self,
        blocklist: DomainBlocklist | None = None,
        config: SpamConfig | None = None,
    ) -> None:
        self.blocklist = blocklist or DomainBlocklist()
        self.config = config or SpamConfig()

    def evaluate(
        self,
        *,
        sender: str,
        subject: str,
        body: str,
        headers: Mapping[str, str] | None = None,
        recipient_count: int = 1,
    ) -> SpamVerdict:
        """Compute spam verdict for a message."""
        if self.blocklist.is_allowed(sender):
            return SpamVerdict(score=0.0, disposition=SpamDisposition.HAM, allowlisted=True)

        blocked_by = self.blocklist.blocked_match(sender)
        if blocked_by is not None:
            hit = RuleHit("blocklist", 100.0, f"Matched {blocked_by}")
            return SpamVerdict(score=100.0, disposition=SpamDisposition.SPAM, hits=(hit,), blocked_by=blocked_by)

        hdrs = {k.lower(): v for k, v in (headers or {}).items()}
        hits: list[RuleHit] = []
        combined = f"{subject}\n{body}"
        lowered = combined.lower()

        for phrase, weight in self.config.phrase_weights.items():
            if phrase in lowered:
                hits.append(RuleHit(f"phrase:{phrase}", weight, f"Contains spam phrase '{phrase}'"))

        alpha_chars = [ch for ch in subject if ch.isalpha()]
        if len(alpha_chars) >= 8:
            caps_ratio = sum(1 for ch in alpha_chars if ch.isupper()) / len(alpha_chars)
            if caps_ratio >= 0.7:
                hits.append(RuleHit("subject_all_caps", 14.0, f"Subject capitalization ratio {caps_ratio:.0%}"))

        exclamations = combined.count("!")
        if exclamations >= 4:
            hits.append(RuleHit("excessive_exclamation", min(18.0, exclamations * 2.5), f"Found {exclamations} exclamation marks"))

        if _INVISIBLE_RE.search(combined):
            hits.append(RuleHit("invisible_chars", 20.0, "Zero-width obfuscation characters detected"))

        urls = _URL_RE.findall(body or "")
        words = max(1, len((body or "").split()))
        link_density = len(urls) / words
        if len(urls) >= 3 and link_density > self.config.max_link_density:
            hits.append(RuleHit("high_link_density", 16.0, f"{len(urls)} links across {words} words"))

        if recipient_count >= 25:
            hits.append(RuleHit("bulk_recipients", 14.0, f"High recipient count ({recipient_count})"))

        precedence = hdrs.get("precedence", "").lower()
        if precedence in ("bulk", "junk") and "list-unsubscribe" not in hdrs:
            hits.append(RuleHit("bulk_without_unsubscribe", 12.0, "Bulk precedence header without List-Unsubscribe"))

        score = min(100.0, round(sum(h.points for h in hits), 2))
        if score >= self.config.spam_threshold:
            disposition = SpamDisposition.SPAM
        elif score >= self.config.suspect_threshold:
            disposition = SpamDisposition.SUSPECT
        else:
            disposition = SpamDisposition.HAM
        return SpamVerdict(score=score, disposition=disposition, hits=tuple(hits))
