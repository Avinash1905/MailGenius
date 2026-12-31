"""Quoted-reply, forwarded-message, and signature stripping for plain-text email."""

from __future__ import annotations

import re
from dataclasses import dataclass

_ON_WROTE_RE = re.compile(
    r"^(?:on\s+.{4,120}\s+wrote\s*:|am\s+.{4,120}\s+schrieb\s+.+:|le\s+.{4,120}\s+a\s+écrit\s*:)\s*$",
    re.IGNORECASE,
)
_FORWARDED_HEADER_RE = re.compile(
    r"^-{2,}\s*(?:forwarded message|original message|begin forwarded message)\s*-{2,}\s*$",
    re.IGNORECASE,
)
_OUTLOOK_SPLIT_RE = re.compile(r"^_{6,}\s*$")
_SIG_DELIMITER_RE = re.compile(r"^--\s?$")
_SIG_CLOSING_RE = re.compile(
    r"^(?:best(?:\s+regards|\s+wishes)?|kind\s+regards|warm\s+regards|regards|thanks(?:\s+again)?|"
    r"thank\s+you|sincerely|cheers|respectfully|sent\s+from\s+my\s+\w+)[,!.]?\s*$",
    re.IGNORECASE,
)
_MOBILE_SIG_RE = re.compile(
    r"^(?:sent\s+from\s+my\s+(?:iphone|ipad|android|mobile|phone|blackberry)|get\s+outlook\s+for\s+\w+).*$",
    re.IGNORECASE,
)
_QUOTED_LINE_RE = re.compile(r"^\s*>+")


@dataclass(frozen=True, slots=True)
class StrippedBody:
    """Result of separating primary reply text from quotes and signatures."""

    visible_text: str
    quoted_text: str = ""
    signature_text: str = ""
    has_quotes: bool = False
    has_signature: bool = False


def strip_quoted_and_signature(
    text: str,
    *,
    max_signature_lines: int = 8,
    strip_mobile_footer: bool = True,
) -> StrippedBody:
    """Extract the author's new text by removing quoted replies and signatures."""
    if not text:
        return StrippedBody(visible_text="")

    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")

    quote_split_index = _find_quote_split(lines)
    if quote_split_index is not None:
        primary_lines = lines[:quote_split_index]
        quoted_lines = lines[quote_split_index:]
    else:
        primary_lines = lines
        quoted_lines = []

    sig_split_index = _find_signature_split(
        primary_lines,
        max_signature_lines=max_signature_lines,
        strip_mobile_footer=strip_mobile_footer,
    )
    if sig_split_index is not None:
        visible_lines = primary_lines[:sig_split_index]
        signature_lines = primary_lines[sig_split_index:]
    else:
        visible_lines = primary_lines
        signature_lines = []

    # Drop inline quote-only lines inside the primary region if any remain.
    filtered_visible: list[str] = []
    extra_quoted: list[str] = []
    for line in visible_lines:
        if _QUOTED_LINE_RE.match(line):
            extra_quoted.append(line)
        else:
            filtered_visible.append(line)

    visible_text = _clean_blank_edges("\n".join(filtered_visible))
    combined_quotes = extra_quoted + quoted_lines
    quoted_text = _clean_blank_edges("\n".join(combined_quotes))
    signature_text = _clean_blank_edges("\n".join(signature_lines))

    # Preserve content if aggressive stripping wiped everything.
    if not visible_text and not signature_text and normalized.strip():
        return StrippedBody(
            visible_text=_clean_blank_edges(normalized),
            quoted_text="",
            signature_text="",
            has_quotes=False,
            has_signature=False,
        )

    return StrippedBody(
        visible_text=visible_text,
        quoted_text=quoted_text,
        signature_text=signature_text,
        has_quotes=bool(quoted_text),
        has_signature=bool(signature_text),
    )


def _find_quote_split(lines: list[str]) -> int | None:
    for idx, raw_line in enumerate(lines):
        stripped = raw_line.strip()
        if _FORWARDED_HEADER_RE.match(stripped) or _OUTLOOK_SPLIT_RE.match(stripped):
            return idx
        if _ON_WROTE_RE.match(stripped):
            # Confirm attribution line is followed by quote or non-empty text.
            if idx + 1 < len(lines):
                return idx
        if _is_outlook_from_block(lines, idx):
            return idx
        if idx > 0 and _QUOTED_LINE_RE.match(raw_line) and _all_remaining_quoted_or_blank(lines[idx:]):
            return idx
    return None


def _is_outlook_from_block(lines: list[str], idx: int) -> bool:
    if not lines[idx].strip().lower().startswith("from:"):
        return False
    window = [ln.strip().lower() for ln in lines[idx + 1 : idx + 5] if ln.strip()]
    return any(ln.startswith("sent:") for ln in window) and any(ln.startswith("to:") for ln in window)


def _all_remaining_quoted_or_blank(lines: list[str]) -> bool:
    non_blank = [ln for ln in lines if ln.strip()]
    return bool(non_blank) and all(_QUOTED_LINE_RE.match(ln) for ln in non_blank)


def _find_signature_split(
    lines: list[str],
    *,
    max_signature_lines: int,
    strip_mobile_footer: bool,
) -> int | None:
    for idx, raw_line in enumerate(lines):
        if _SIG_DELIMITER_RE.match(raw_line):
            return idx
        if strip_mobile_footer and _MOBILE_SIG_RE.match(raw_line.strip()):
            tail_non_blank = sum(1 for ln in lines[idx:] if ln.strip())
            if tail_non_blank <= 2:
                return idx

    # Look for standard closing lines near the bottom of the message.
    total = len(lines)
    start = max(1, total - max_signature_lines)
    for idx in range(start, total):
        if _SIG_CLOSING_RE.match(lines[idx].strip()):
            remaining = [ln for ln in lines[idx:] if ln.strip()]
            if 1 <= len(remaining) <= max_signature_lines:
                return idx
    return None


def _clean_blank_edges(text: str) -> str:
    collapsed = re.sub(r"\n{3,}", "\n\n", text)
    return collapsed.strip()
