"""Recipient TO/CC/BCC safety checker for outgoing MailGenius messages."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re
from typing import Iterable, Sequence


class SafetySeverity(str, Enum):
    """Severity of a recipient safety finding."""

    INFO = "info"
    WARNING = "warning"
    BLOCK = "block"


@dataclass(frozen=True)
class RecipientIssue:
    """Single recipient validation or safety finding."""

    code: str
    severity: SafetySeverity
    message: str
    affected: tuple[str, ...] = ()


@dataclass(frozen=True)
class RecipientSafetyReport:
    """Aggregated pre-send safety report for To, CC, and BCC headers."""

    safe_to_send: bool
    external_recipients: tuple[str, ...]
    internal_recipients: tuple[str, ...]
    issues: tuple[RecipientIssue, ...] = ()
    suggest_bcc: bool = False

    @property
    def has_warnings(self) -> bool:
        return any(i.severity in (SafetySeverity.WARNING, SafetySeverity.BLOCK) for i in self.issues)


_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@([A-Za-z0-9.\-]+\.[A-Za-z]{2,})$")


def _extract_addr(raw: str) -> str:
    value = (raw or "").strip()
    if "<" in value and ">" in value:
        value = value.split("<", 1)[1].split(">", 1)[0].strip()
    return value.lower()


def _domain_of(addr: str) -> str:
    match = _EMAIL_RE.match(addr)
    return match.group(1).lower() if match else ""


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
            curr.append(min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + (0 if ca == cb else 1)))
        prev = curr
    return prev[-1]


class RecipientSafetyChecker:
    """Checks outgoing recipient lists for leaks, typos, duplicates, and CC abuse."""

    def __init__(
        self,
        *,
        internal_domains: Iterable[str] = (),
        known_domains: Iterable[str] = (),
        restricted_recipients: Iterable[str] = (),
        bcc_threshold: int = 10,
    ) -> None:
        self.internal_domains = frozenset(d.lower().strip() for d in internal_domains if d.strip())
        self.known_domains = frozenset(
            {d.lower().strip() for d in known_domains if d.strip()} | self.internal_domains
        )
        self.restricted_recipients = frozenset(_extract_addr(r) for r in restricted_recipients if r.strip())
        self.bcc_threshold = bcc_threshold

    def check(
        self,
        *,
        to: Sequence[str] = (),
        cc: Sequence[str] = (),
        bcc: Sequence[str] = (),
        is_reply_all: bool = False,
        contains_confidential_tag: bool = False,
    ) -> RecipientSafetyReport:
        """Inspect To/CC/BCC lists and report potential safety problems."""
        issues: list[RecipientIssue] = []
        norm_to = [_extract_addr(r) for r in to if r.strip()]
        norm_cc = [_extract_addr(r) for r in cc if r.strip()]
        norm_bcc = [_extract_addr(r) for r in bcc if r.strip()]
        all_entries = [("to", a) for a in norm_to] + [("cc", a) for a in norm_cc] + [("bcc", a) for a in norm_bcc]

        if not all_entries:
            issues.append(RecipientIssue("no_recipients", SafetySeverity.BLOCK, "At least one recipient is required."))
            return RecipientSafetyReport(False, (), (), tuple(issues), False)

        invalid = [addr for _, addr in all_entries if not _EMAIL_RE.match(addr)]
        if invalid:
            issues.append(RecipientIssue("invalid_address", SafetySeverity.BLOCK, f"Invalid email syntax: {', '.join(invalid)}", tuple(invalid)))

        seen: dict[str, list[str]] = {}
        for field_name, addr in all_entries:
            seen.setdefault(addr, []).append(field_name)
        dupes = [addr for addr, fields in seen.items() if len(fields) > 1]
        if dupes:
            issues.append(RecipientIssue("duplicate_recipient", SafetySeverity.INFO, f"Duplicate recipient(s) across fields: {', '.join(sorted(dupes))}", tuple(sorted(dupes))))

        external: list[str] = []
        internal: list[str] = []
        for addr in dict.fromkeys(addr for _, addr in all_entries if _EMAIL_RE.match(addr)):
            dom = _domain_of(addr)
            if self.internal_domains and dom in self.internal_domains:
                internal.append(addr)
            else:
                external.append(addr)

        if self.internal_domains and external:
            sev = SafetySeverity.BLOCK if contains_confidential_tag else SafetySeverity.WARNING
            issues.append(
                RecipientIssue(
                    "external_recipients",
                    sev,
                    f"Message includes {len(external)} external recipient(s).",
                    tuple(external),
                )
            )

        restricted_hits = [addr for addr in seen if addr in self.restricted_recipients]
        if restricted_hits:
            issues.append(
                RecipientIssue(
                    "restricted_recipient",
                    SafetySeverity.WARNING,
                    f"Includes restricted/high-visibility recipient(s): {', '.join(restricted_hits)}",
                    tuple(restricted_hits),
                )
            )

        typo_alerts: list[str] = []
        for addr in external:
            dom = _domain_of(addr)
            if not dom or dom in self.known_domains:
                continue
            for known in self.known_domains:
                if abs(len(dom) - len(known)) <= 1 and _levenshtein(dom, known) == 1:
                    typo_alerts.append(f"{addr} (did you mean @{known}?)")
                    break
        if typo_alerts:
            issues.append(
                RecipientIssue(
                    "possible_domain_typo",
                    SafetySeverity.WARNING,
                    f"Possible mistyped domain(s): {'; '.join(typo_alerts)}",
                    tuple(typo_alerts),
                )
            )

        visible_external = [a for a in (*norm_to, *norm_cc) if a in external]
        suggest_bcc = len(visible_external) >= self.bcc_threshold
        if suggest_bcc:
            issues.append(
                RecipientIssue(
                    "use_bcc_for_bulk",
                    SafetySeverity.WARNING,
                    f"{len(visible_external)} external recipients exposed in To/CC; consider using BCC.",
                    tuple(visible_external),
                )
            )

        if is_reply_all and len(norm_to) + len(norm_cc) >= 6:
            issues.append(
                RecipientIssue(
                    "large_reply_all",
                    SafetySeverity.WARNING,
                    f"Reply-All targets {len(norm_to) + len(norm_cc)} recipients.",
                )
            )

        safe = not any(i.severity == SafetySeverity.BLOCK for i in issues)
        return RecipientSafetyReport(
            safe_to_send=safe,
            external_recipients=tuple(external),
            internal_recipients=tuple(internal),
            issues=tuple(issues),
            suggest_bcc=suggest_bcc,
        )
