"""SPF, DKIM, and DMARC authentication header parser and verifier."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re
from typing import Mapping, Sequence


class AuthStatus(str, Enum):
    """Normalized RFC 8601 email authentication status values."""

    PASS = "pass"
    FAIL = "fail"
    SOFTFAIL = "softfail"
    NEUTRAL = "neutral"
    NONE = "none"
    TEMPERROR = "temperror"
    PERMERROR = "permerror"


@dataclass(frozen=True)
class MechanismResult:
    """Parsed authentication outcome for a single mechanism (SPF, DKIM, or DMARC)."""

    mechanism: str
    status: AuthStatus
    domain: str = ""
    aligned: bool = False
    selector: str = ""
    raw: str = ""


@dataclass(frozen=True)
class AuthVerificationReport:
    """Combined SPF/DKIM/DMARC verification report for an email message."""

    from_domain: str
    spf: MechanismResult
    dkim: MechanismResult
    dmarc: MechanismResult
    dkim_signatures: tuple[dict[str, str], ...] = ()
    trusted_authserv_id: str = ""
    trust_score: float = 0.0
    issues: tuple[str, ...] = ()

    @property
    def is_authenticated(self) -> bool:
        """True when DMARC passes or either SPF/DKIM passes with alignment."""
        return (
            self.dmarc.status == AuthStatus.PASS
            or (self.spf.status == AuthStatus.PASS and self.spf.aligned)
            or (self.dkim.status == AuthStatus.PASS and self.dkim.aligned)
        )


_STATUS_RE = re.compile(r"\b(spf|dkim|dmarc)=(pass|fail|softfail|neutral|none|temperror|permerror)\b", re.I)
_PROP_RE = re.compile(r"([a-zA-Z0-9._\-]+)=([^;\s]+)")
_EMAIL_DOMAIN_RE = re.compile(r"@([A-Za-z0-9.\-]+\.[A-Za-z]{2,})")


def _organizational_domain(domain: str) -> str:
    parts = [p for p in domain.lower().strip(".").split(".") if p]
    if len(parts) <= 2:
        return ".".join(parts)
    if parts[-2] in {"co", "org", "gov", "ac", "net"} and len(parts) >= 3:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def _is_aligned(candidate: str, from_domain: str, *, strict: bool) -> bool:
    cand = candidate.lower().strip(".")
    frm = from_domain.lower().strip(".")
    if not cand or not frm:
        return False
    if strict:
        return cand == frm
    return _organizational_domain(cand) == _organizational_domain(frm)


def _extract_from_domain(headers: Mapping[str, str]) -> str:
    sender = headers.get("from", "")
    match = _EMAIL_DOMAIN_RE.search(sender)
    return match.group(1).lower() if match else ""


def _parse_tag_value_header(header_value: str) -> dict[str, str]:
    tags: dict[str, str] = {}
    for part in header_value.split(";"):
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        tags[key.strip().lower()] = value.strip()
    return tags


def _parse_status(value: str) -> AuthStatus:
    try:
        return AuthStatus(value.lower())
    except ValueError:
        return AuthStatus.NONE


def _get_header_list(headers: Mapping[str, str | Sequence[str]], name: str) -> list[str]:
    lowered = name.lower()
    for key, value in headers.items():
        if key.lower() == lowered:
            if isinstance(value, str):
                return [value]
            return list(value)
    return []


class AuthHeaderVerifier:
    """Parses Authentication-Results, Received-SPF, and DKIM-Signature headers."""

    def __init__(
        self,
        *,
        strict_alignment: bool = False,
        trusted_authserv_ids: Sequence[str] = (),
    ) -> None:
        self.strict_alignment = strict_alignment
        self.trusted_authserv_ids = frozenset(s.lower().strip() for s in trusted_authserv_ids if s.strip())

    def verify(self, headers: Mapping[str, str | Sequence[str]]) -> AuthVerificationReport:
        """Verify authentication headers and produce an alignment-aware report."""
        flat = {k.lower(): (v if isinstance(v, str) else v[0] if v else "") for k, v in headers.items()}
        from_domain = _extract_from_domain(flat)
        issues: list[str] = []

        auth_results = _get_header_list(headers, "authentication-results")
        selected_header = ""
        authserv_id = ""
        for candidate in auth_results:
            candidate_id = candidate.split(";", 1)[0].strip().lower()
            if not self.trusted_authserv_ids or candidate_id in self.trusted_authserv_ids:
                selected_header = candidate
                authserv_id = candidate_id
                break

        if auth_results and not selected_header:
            issues.append("No Authentication-Results header from a trusted authserv-id")

        spf = self._extract_mechanism(selected_header, "spf", from_domain)
        dkim = self._extract_mechanism(selected_header, "dkim", from_domain)
        dmarc = self._extract_mechanism(selected_header, "dmarc", from_domain)

        if spf.status == AuthStatus.NONE:
            spf = self._fallback_received_spf(_get_header_list(headers, "received-spf"), from_domain)

        dkim_sigs = tuple(
            _parse_tag_value_header(sig) for sig in _get_header_list(headers, "dkim-signature")
        )
        if not dkim.domain and dkim_sigs:
            sig_domain = dkim_sigs[0].get("d", "").lower()
            dkim = MechanismResult(
                mechanism="dkim",
                status=dkim.status,
                domain=sig_domain,
                aligned=_is_aligned(sig_domain, from_domain, strict=self.strict_alignment),
                selector=dkim_sigs[0].get("s", ""),
                raw=dkim.raw,
            )

        trust_score = self._score(spf, dkim, dmarc, issues)
        return AuthVerificationReport(
            from_domain=from_domain,
            spf=spf,
            dkim=dkim,
            dmarc=dmarc,
            dkim_signatures=dkim_sigs,
            trusted_authserv_id=authserv_id,
            trust_score=trust_score,
            issues=tuple(issues),
        )

    def _extract_mechanism(self, header: str, mechanism: str, from_domain: str) -> MechanismResult:
        if not header:
            return MechanismResult(mechanism=mechanism, status=AuthStatus.NONE)
        for segment in header.split(";")[1:]:
            match = _STATUS_RE.search(segment)
            if not match or match.group(1).lower() != mechanism:
                continue
            status = _parse_status(match.group(2))
            props = {k.lower(): v.strip("\"'") for k, v in _PROP_RE.findall(segment)}
            domain = (
                props.get("header.d")
                or props.get("header.from")
                or props.get("smtp.mailfrom", "").split("@")[-1]
                or props.get("smtp.helo", "")
            ).lower()
            selector = props.get("header.s", "")
            aligned = _is_aligned(domain, from_domain, strict=self.strict_alignment) if domain else False
            return MechanismResult(
                mechanism=mechanism,
                status=status,
                domain=domain,
                aligned=aligned,
                selector=selector,
                raw=segment.strip(),
            )
        return MechanismResult(mechanism=mechanism, status=AuthStatus.NONE)

    def _fallback_received_spf(self, values: Sequence[str], from_domain: str) -> MechanismResult:
        if not values:
            return MechanismResult(mechanism="spf", status=AuthStatus.NONE)
        raw = values[0].strip()
        token = raw.split(" ", 1)[0].strip().lower()
        status = _parse_status(token)
        domain_match = _EMAIL_DOMAIN_RE.search(raw)
        domain = domain_match.group(1).lower() if domain_match else ""
        aligned = _is_aligned(domain, from_domain, strict=self.strict_alignment) if domain else False
        return MechanismResult(mechanism="spf", status=status, domain=domain, aligned=aligned, raw=raw)

    def _score(
        self,
        spf: MechanismResult,
        dkim: MechanismResult,
        dmarc: MechanismResult,
        issues: list[str],
    ) -> float:
        score = 0.0
        if spf.status == AuthStatus.PASS:
            score += 30.0 if spf.aligned else 15.0
            if not spf.aligned:
                issues.append("SPF passed but domain is not aligned with From")
        elif spf.status in (AuthStatus.FAIL, AuthStatus.SOFTFAIL):
            issues.append(f"SPF check returned {spf.status.value}")

        if dkim.status == AuthStatus.PASS:
            score += 35.0 if dkim.aligned else 18.0
            if not dkim.aligned:
                issues.append("DKIM passed but signing domain is not aligned with From")
        elif dkim.status == AuthStatus.FAIL:
            issues.append("DKIM signature verification failed")

        if dmarc.status == AuthStatus.PASS:
            score += 35.0
        elif dmarc.status == AuthStatus.FAIL:
            issues.append("DMARC policy check failed")
        elif dmarc.status == AuthStatus.NONE:
            issues.append("DMARC record absent or unevaluated")

        return min(100.0, round(score, 2))
