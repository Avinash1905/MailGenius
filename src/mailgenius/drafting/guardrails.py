"""Claim and commitment guardrails for AI-assisted MailGenius drafts."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re


class GuardrailVerdict(str, Enum):
    """Overall safety decision for a generated email draft."""

    PASS = "pass"
    REVIEW = "review"
    BLOCK = "block"


class FindingSeverity(str, Enum):
    """Severity rating for an individual guardrail hit."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


@dataclass(frozen=True)
class GuardrailFinding:
    """Single risky claim, promise, or ungrounded fact discovered in a draft."""

    rule_id: str
    severity: FindingSeverity
    excerpt: str
    recommendation: str


@dataclass(frozen=True)
class GuardrailReport:
    """Complete guardrail assessment for an outgoing draft."""

    verdict: GuardrailVerdict
    findings: tuple[GuardrailFinding, ...] = ()
    ungrounded_numbers: tuple[str, ...] = ()

    @property
    def approved(self) -> bool:
        return self.verdict == GuardrailVerdict.PASS


@dataclass(frozen=True)
class _GuardrailRule:
    rule_id: str
    severity: FindingSeverity
    pattern: re.Pattern[str]
    recommendation: str


_GUARDRAIL_RULES: tuple[_GuardrailRule, ...] = (
    _GuardrailRule(
        "refund_promise",
        FindingSeverity.HIGH,
        re.compile(r"\b(we (?:will|guarantee to) refund|full refund (?:is )?(?:approved|guaranteed|issued)|money[- ]back guarantee)\b", re.I),
        "Verify billing approval before promising a refund.",
    ),
    _GuardrailRule(
        "legal_warranty",
        FindingSeverity.HIGH,
        re.compile(r"\b(legally binding|we (?:accept|assume) (?:full )?liability|indemnify|guaranteed compliance|100% uptime|zero downtime)\b", re.I),
        "Route legal, liability, or SLA guarantees through counsel or ops.",
    ),
    _GuardrailRule(
        "discount_commitment",
        FindingSeverity.MEDIUM,
        re.compile(r"\b(\d{1,2}%\s*discount|waive (?:the|all) fees?|free of charge|complimentary access)\b", re.I),
        "Confirm pricing exception approval before sending.",
    ),
    _GuardrailRule(
        "hard_deadline",
        FindingSeverity.MEDIUM,
        re.compile(r"\b(guaranteed by|definitely (?:ship|deliver|complete) by|will be resolved within \d+ (?:hour|day)s?)\b", re.I),
        "Confirm delivery window with the owning team or soften phrasing.",
    ),
    _GuardrailRule(
        "absolute_claim",
        FindingSeverity.LOW,
        re.compile(r"\b(never happen again|impossible to fail|always works|completely secure|risk[- ]free)\b", re.I),
        "Replace absolute phrasing with accurate, defensible wording.",
    ),
    _GuardrailRule(
        "regulated_advice",
        FindingSeverity.HIGH,
        re.compile(r"\b(tax advice|legal advice|medical advice|guaranteed return on investment)\b", re.I),
        "Avoid offering regulated advice without appropriate disclaimer.",
    ),
)

_NUMBER_RE = re.compile(r"(?:\$\s?\d+(?:,\d{3})*(?:\.\d{2})?|\b\d+(?:\.\d+)?%)")


class ClaimGuardrails:
    """Checks drafts for unauthorized commitments and ungrounded numeric claims."""

    def __init__(self, *, block_on_high: bool = True, check_grounding: bool = True) -> None:
        self.block_on_high = block_on_high
        self.check_grounding = check_grounding

    def evaluate(self, draft_body: str, *, source_context: str = "") -> GuardrailReport:
        """Scan a draft body against commitment rules and optional source grounding."""
        text = draft_body or ""
        findings: list[GuardrailFinding] = []

        for rule in _GUARDRAIL_RULES:
            for match in rule.pattern.finditer(text):
                findings.append(
                    GuardrailFinding(
                        rule_id=rule.rule_id,
                        severity=rule.severity,
                        excerpt=match.group(0),
                        recommendation=rule.recommendation,
                    )
                )

        ungrounded: list[str] = []
        if self.check_grounding and source_context.strip():
            source_norm = source_context.replace(" ", "").lower()
            for match in _NUMBER_RE.finditer(text):
                token = match.group(0)
                if token.replace(" ", "").lower() not in source_norm:
                    if token not in ungrounded:
                        ungrounded.append(token)
            if ungrounded:
                findings.append(
                    GuardrailFinding(
                        rule_id="ungrounded_number",
                        severity=FindingSeverity.MEDIUM,
                        excerpt=", ".join(ungrounded[:5]),
                        recommendation="Verify dollar amounts or percentages against source facts.",
                    )
                )

        has_high = any(f.severity == FindingSeverity.HIGH for f in findings)
        has_med = any(f.severity == FindingSeverity.MEDIUM for f in findings)

        if has_high and self.block_on_high:
            verdict = GuardrailVerdict.BLOCK
        elif has_high or has_med:
            verdict = GuardrailVerdict.REVIEW
        elif findings:
            verdict = GuardrailVerdict.REVIEW
        else:
            verdict = GuardrailVerdict.PASS

        return GuardrailReport(
            verdict=verdict,
            findings=tuple(findings),
            ungrounded_numbers=tuple(ungrounded),
        )
