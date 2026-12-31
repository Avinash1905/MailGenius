"""Phishing and sender spoofing signal scorer for MailGenius triage."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import ipaddress
import re
from typing import Mapping, Sequence
from urllib.parse import urlparse


class RiskTier(str, Enum):
    """Categorical phishing risk levels."""

    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass(frozen=True)
class PhishingSignal:
    """Single phishing or spoofing indicator contributing to total risk."""

    code: str
    weight: float
    description: str
    evidence: str = ""


@dataclass(frozen=True)
class PhishingAssessment:
    """Aggregated phishing evaluation result for an email message."""

    score: float
    tier: RiskTier
    signals: tuple[PhishingSignal, ...] = ()
    extracted_urls: tuple[str, ...] = ()
    flagged_domains: tuple[str, ...] = ()

    @property
    def is_suspicious(self) -> bool:
        return self.tier in (RiskTier.HIGH, RiskTier.CRITICAL)

    def explain(self) -> list[str]:
        return [f"[{s.code} +{s.weight:.1f}] {s.description}" for s in self.signals]


@dataclass(frozen=True)
class PhishingConfig:
    """Configurable thresholds and domain lists for phishing detection."""

    protected_brands: frozenset[str] = field(
        default_factory=lambda: frozenset(
            {"paypal", "microsoft", "google", "apple", "amazon", "chase", "stripe", "okta"}
        )
    )
    trusted_domains: frozenset[str] = frozenset()
    shortener_domains: frozenset[str] = field(
        default_factory=lambda: frozenset(
            {"bit.ly", "tinyurl.com", "t.co", "goo.gl", "ow.ly", "is.gd", "rb.gy"}
        )
    )
    risky_tlds: frozenset[str] = field(
        default_factory=lambda: frozenset(
            {".zip", ".mov", ".tk", ".ml", ".ga", ".cf", ".gq", ".top", ".xyz", ".click"}
        )
    )
    moderate_threshold: float = 25.0
    high_threshold: float = 50.0
    critical_threshold: float = 75.0


_EMAIL_RE = re.compile(r"([A-Za-z0-9._%+\-]+)@([A-Za-z0-9.\-]+\.[A-Za-z]{2,})")
_URL_RE = re.compile(r"https?://[^\s<>\"')]+", re.IGNORECASE)
_ANCHOR_RE = re.compile(
    r"<a\s+[^>]*href=[\"'](https?://[^\"']+)[\"'][^>]*>(.*?)</a>",
    re.IGNORECASE | re.DOTALL,
)
_URGENCY_PATTERNS: tuple[tuple[str, re.Pattern[str], float, str], ...] = (
    ("urgent_action", re.compile(r"\b(urgent|immediately|within 24 hours|suspended|locked)\b", re.I), 14.0, "Urgent account threat language detected"),
    ("credential_request", re.compile(r"\b(verify your (account|identity|password)|reset your password|confirm login)\b", re.I), 22.0, "Credential verification prompt detected"),
    ("financial_lure", re.compile(r"\b(wire transfer|gift card|overdue invoice|bank details|refund pending)\b", re.I), 18.0, "Financial or payment lure phrasing detected"),
    ("mfa_bypass", re.compile(r"\b(one[- ]time code|otp|security code|2fa code)\b", re.I), 16.0, "One-time code solicitation detected"),
)


def _extract_email(value: str) -> tuple[str, str]:
    match = _EMAIL_RE.search(value or "")
    if not match:
        return "", ""
    return match.group(1).lower(), match.group(2).lower()


def _extract_domain(value: str) -> str:
    _, domain = _extract_email(value)
    return domain


def _base_domain(domain: str) -> str:
    parts = [p for p in domain.lower().strip(".").split(".") if p]
    if len(parts) <= 2:
        return ".".join(parts)
    return ".".join(parts[-2:])


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        curr = [i]
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            curr.append(min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def _normalize_homoglyphs(text: str) -> str:
    table = str.maketrans({"0": "o", "1": "l", "3": "e", "5": "s", "@": "a", "!": "i"})
    return text.lower().translate(table).replace("rn", "m").replace("vv", "w")


def _is_ip_host(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


class PhishingScorer:
    """Evaluates messages against spoofing, URL, and social-engineering heuristics."""

    def __init__(self, config: PhishingConfig | None = None) -> None:
        self.config = config or PhishingConfig()

    def score(
        self,
        *,
        sender: str,
        subject: str,
        body: str,
        reply_to: str = "",
        headers: Mapping[str, str] | None = None,
        html_body: str = "",
    ) -> PhishingAssessment:
        """Analyze an email and return a bounded 0-100 risk assessment."""
        hdrs = {k.lower(): v for k, v in (headers or {}).items()}
        signals: list[PhishingSignal] = []
        flagged_domains: set[str] = set()

        from_domain = _extract_domain(sender)
        from_base = _base_domain(from_domain) if from_domain else ""
        if from_base in self.config.trusted_domains:
            return PhishingAssessment(score=0.0, tier=RiskTier.LOW)

        self._check_sender_headers(sender, from_domain, from_base, reply_to, hdrs, signals, flagged_domains)
        self._check_brand_lookalike(sender, from_domain, signals, flagged_domains)

        urls = tuple(dict.fromkeys(_URL_RE.findall(f"{body}\n{html_body}")))
        self._check_urls(urls, html_body, signals, flagged_domains)
        self._check_content_cues(f"{subject}\n{body}", signals)

        total = min(100.0, round(sum(s.weight for s in signals), 2))
        tier = self._classify(total)
        return PhishingAssessment(
            score=total,
            tier=tier,
            signals=tuple(signals),
            extracted_urls=urls,
            flagged_domains=tuple(sorted(flagged_domains)),
        )

    def _check_sender_headers(
        self,
        sender: str,
        from_domain: str,
        from_base: str,
        reply_to: str,
        headers: Mapping[str, str],
        signals: list[PhishingSignal],
        flagged_domains: set[str],
    ) -> None:
        effective_reply = reply_to or headers.get("reply-to", "")
        reply_domain = _extract_domain(effective_reply)
        if reply_domain and from_base and _base_domain(reply_domain) != from_base:
            signals.append(PhishingSignal("reply_to_mismatch", 22.0, "Reply-To domain differs from From domain", f"{from_domain} -> {reply_domain}"))
            flagged_domains.add(reply_domain)

        return_domain = _extract_domain(headers.get("return-path", ""))
        if return_domain and from_base and _base_domain(return_domain) != from_base:
            signals.append(PhishingSignal("return_path_mismatch", 15.0, "Return-Path domain differs from From domain", f"{from_domain} -> {return_domain}"))
            flagged_domains.add(return_domain)

        display_name = sender.split("<", 1)[0].strip(" \"'") if "<" in sender else ""
        if "@" in display_name and _extract_domain(display_name) != from_domain:
            signals.append(PhishingSignal("display_name_email_spoof", 28.0, "Display name embeds a different email address", display_name))

        if "xn--" in from_domain:
            signals.append(PhishingSignal("punycode_sender", 24.0, "Sender domain uses punycode/IDN encoding", from_domain))
            flagged_domains.add(from_domain)

    def _check_brand_lookalike(
        self,
        sender: str,
        from_domain: str,
        signals: list[PhishingSignal],
        flagged_domains: set[str],
    ) -> None:
        label = _normalize_homoglyphs(from_domain.split(".", 1)[0]) if from_domain else ""
        display_lower = sender.split("<", 1)[0].lower() if "<" in sender else ""
        for brand in self.config.protected_brands:
            if brand in display_lower and brand not in from_domain:
                signals.append(PhishingSignal("brand_display_impersonation", 30.0, f"Display name references '{brand}' from unrelated domain", from_domain))
                flagged_domains.add(from_domain)
                break
            if label and label != brand and abs(len(label) - len(brand)) <= 2 and _levenshtein(label, brand) == 1:
                signals.append(PhishingSignal("lookalike_domain", 32.0, f"Sender domain resembles protected brand '{brand}'", from_domain))
                flagged_domains.add(from_domain)
                break

    def _check_urls(
        self,
        urls: Sequence[str],
        html_body: str,
        signals: list[PhishingSignal],
        flagged_domains: set[str],
    ) -> None:
        seen_codes: set[str] = set()
        for url in urls:
            parsed = urlparse(url)
            host = (parsed.hostname or "").lower()
            if not host:
                continue
            if _is_ip_host(host) and "ip_url" not in seen_codes:
                signals.append(PhishingSignal("ip_url", 24.0, "Link points directly to an IP address", url))
                flagged_domains.add(host)
                seen_codes.add("ip_url")
            if host in self.config.shortener_domains and "shortened_url" not in seen_codes:
                signals.append(PhishingSignal("shortened_url", 12.0, "Link uses a URL shortening service", url))
                flagged_domains.add(host)
                seen_codes.add("shortened_url")
            if any(host.endswith(tld) for tld in self.config.risky_tlds) and "risky_tld" not in seen_codes:
                signals.append(PhishingSignal("risky_tld", 15.0, "Link targets a high-abuse top-level domain", host))
                flagged_domains.add(host)
                seen_codes.add("risky_tld")
            if parsed.username is not None and "userinfo_url" not in seen_codes:
                signals.append(PhishingSignal("userinfo_url", 20.0, "URL embeds userinfo '@' trick", url))
                seen_codes.add("userinfo_url")

        for href, anchor_text in _ANCHOR_RE.findall(html_body or ""):
            visible = re.sub(r"<[^>]+>", "", anchor_text).strip()
            if visible.startswith(("http://", "https://")):
                href_host = (urlparse(href).hostname or "").lower()
                vis_host = (urlparse(visible).hostname or "").lower()
                if href_host and vis_host and _base_domain(href_host) != _base_domain(vis_host):
                    signals.append(PhishingSignal("anchor_mismatch", 30.0, "HTML anchor text URL differs from href destination", f"{vis_host} != {href_host}"))
                    flagged_domains.add(href_host)
                    break

    def _check_content_cues(self, text: str, signals: list[PhishingSignal]) -> None:
        for code, pattern, weight, description in _URGENCY_PATTERNS:
            match = pattern.search(text)
            if match:
                signals.append(PhishingSignal(code, weight, description, match.group(0)))

    def _classify(self, score: float) -> RiskTier:
        if score >= self.config.critical_threshold:
            return RiskTier.CRITICAL
        if score >= self.config.high_threshold:
            return RiskTier.HIGH
        if score >= self.config.moderate_threshold:
            return RiskTier.MODERATE
        return RiskTier.LOW
