"""PII and secret leak detector (DLP) for outgoing MailGenius messages."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re
from typing import Callable


class DlpSeverity(str, Enum):
    """Severity rating for a discovered sensitive data leak."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class DlpAction(str, Enum):
    """Recommended policy action for an outgoing draft."""

    ALLOW = "allow"
    WARN = "warn"
    BLOCK = "block"


@dataclass(frozen=True)
class DlpFinding:
    """Single PII or credential finding inside message text."""

    rule_id: str
    category: str
    severity: DlpSeverity
    masked_match: str
    start: int
    end: int


@dataclass(frozen=True)
class DlpScanResult:
    """Outcome of scanning an outgoing email for sensitive disclosures."""

    action: DlpAction
    findings: tuple[DlpFinding, ...] = ()
    external_recipient: bool = False

    @property
    def blocked(self) -> bool:
        return self.action == DlpAction.BLOCK

    def summary(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for finding in self.findings:
            counts[finding.rule_id] = counts.get(finding.rule_id, 0) + 1
        return counts


def _luhn_valid(number: str) -> bool:
    digits = [int(ch) for ch in number if ch.isdigit()]
    if len(digits) < 13 or len(digits) > 19:
        return False
    checksum = 0
    parity = len(digits) % 2
    for idx, digit in enumerate(digits):
        if idx % 2 == parity:
            digit *= 2
            if digit > 9:
                digit -= 9
        checksum += digit
    return checksum % 10 == 0


def _mask_secret(value: str) -> str:
    if len(value) <= 6:
        return "*" * len(value)
    return f"{value[:3]}{'*' * min(10, len(value) - 5)}{value[-2:]}"


@dataclass(frozen=True)
class _PatternRule:
    rule_id: str
    category: str
    severity: DlpSeverity
    pattern: re.Pattern[str]
    validator: Callable[[str], bool] | None = None


_RULES: tuple[_PatternRule, ...] = (
    _PatternRule(
        "aws_access_key", "secret", DlpSeverity.CRITICAL,
        re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ),
    _PatternRule(
        "github_token", "secret", DlpSeverity.CRITICAL,
        re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b"),
    ),
    _PatternRule(
        "private_key_block", "secret", DlpSeverity.CRITICAL,
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    ),
    _PatternRule(
        "generic_api_key", "secret", DlpSeverity.HIGH,
        re.compile(r"\bsk-[A-Za-z0-9\-_]{20,}\b"),
    ),
    _PatternRule(
        "jwt_token", "secret", DlpSeverity.HIGH,
        re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"),
    ),
    _PatternRule(
        "ssn", "pii", DlpSeverity.CRITICAL,
        re.compile(r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b"),
    ),
    _PatternRule(
        "credit_card", "pii", DlpSeverity.CRITICAL,
        re.compile(r"\b(?:\d[ \-]?){13,19}\b"),
        validator=_luhn_valid,
    ),
    _PatternRule(
        "us_phone", "pii", DlpSeverity.LOW,
        re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b"),
    ),
    _PatternRule(
        "password_assignment", "secret", DlpSeverity.HIGH,
        re.compile(r"(?i)\b(?:password|passwd|secret|api_key)\s*[:=]\s*['\"]?[^\s'\"]{6,}['\"]?"),
    ),
)

_SEVERITY_ORDER: dict[DlpSeverity, int] = {
    DlpSeverity.LOW: 1,
    DlpSeverity.MEDIUM: 2,
    DlpSeverity.HIGH: 3,
    DlpSeverity.CRITICAL: 4,
}


class DlpScanner:
    """Scans outgoing email content for secrets and personally identifiable data."""

    def __init__(
        self,
        *,
        internal_domains: frozenset[str] = frozenset(),
        block_on_severity: DlpSeverity = DlpSeverity.HIGH,
        warn_on_severity: DlpSeverity = DlpSeverity.LOW,
    ) -> None:
        self.internal_domains = frozenset(d.lower().strip() for d in internal_domains)
        self.block_on_severity = block_on_severity
        self.warn_on_severity = warn_on_severity

    def scan(
        self,
        *,
        subject: str,
        body: str,
        recipients: tuple[str, ...] = (),
    ) -> DlpScanResult:
        """Scan subject and body and evaluate policy action."""
        text = f"{subject}\n{body}"
        findings: list[DlpFinding] = []
        seen_spans: set[tuple[int, int]] = set()

        for rule in _RULES:
            for match in rule.pattern.finditer(text):
                span = match.span()
                if span in seen_spans:
                    continue
                raw = match.group(0)
                if rule.validator is not None and not rule.validator(raw):
                    continue
                seen_spans.add(span)
                findings.append(
                    DlpFinding(
                        rule_id=rule.rule_id,
                        category=rule.category,
                        severity=rule.severity,
                        masked_match=_mask_secret(raw),
                        start=span[0],
                        end=span[1],
                    )
                )

        findings.sort(key=lambda f: f.start)
        external = self._has_external_recipient(recipients)
        action = self._decide_action(findings, external=external)
        return DlpScanResult(action=action, findings=tuple(findings), external_recipient=external)

    def redact(self, text: str) -> str:
        """Replace detected sensitive spans in text with bracketed rule markers."""
        result = self.scan(subject="", body=text)
        if not result.findings:
            return text
        pieces: list[str] = []
        cursor = 0
        for finding in result.findings:
            if finding.start < cursor:
                continue
            pieces.append(text[cursor : finding.start])
            pieces.append(f"[REDACTED:{finding.rule_id.upper()}]")
            cursor = finding.end
        pieces.append(text[cursor:])
        return "".join(pieces)

    def _has_external_recipient(self, recipients: tuple[str, ...]) -> bool:
        if not self.internal_domains or not recipients:
            return bool(recipients)
        for rcpt in recipients:
            if "@" not in rcpt:
                continue
            domain = rcpt.rsplit("@", 1)[1].strip(" >").lower()
            if domain not in self.internal_domains:
                return True
        return False

    def _decide_action(self, findings: list[DlpFinding], *, external: bool) -> DlpAction:
        if not findings:
            return DlpAction.ALLOW
        peak = max(_SEVERITY_ORDER[f.severity] for f in findings)
        if peak >= _SEVERITY_ORDER[self.block_on_severity] and (external or peak == _SEVERITY_ORDER[DlpSeverity.CRITICAL]):
            return DlpAction.BLOCK
        if peak >= _SEVERITY_ORDER[self.warn_on_severity]:
            return DlpAction.WARN
        return DlpAction.ALLOW
