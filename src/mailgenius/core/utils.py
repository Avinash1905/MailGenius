"""RFC 5322 address parsing, header normalization, and validation utilities."""

from __future__ import annotations

import email.utils
import re
from collections.abc import Iterable
from datetime import datetime, timezone

from mailgenius.core.exceptions import ValidationError
from mailgenius.core.models import EmailAddress

_EMAIL_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
)
_SUBJECT_PREFIX_RE = re.compile(
    r"^(?:\s*(?:re|fw|fwd|aw|wg|sv|antw)\s*(?:\[\d+\])?\s*:\s*)+",
    re.IGNORECASE,
)
_MESSAGE_ID_RE = re.compile(r"<[^>]+>")
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_HEADER_CTRL_RE = re.compile(r"[\r\n\x00]+")


def is_valid_email(address: str) -> bool:
    """Return True if ``address`` conforms to a pragmatic RFC 5322 addr-spec."""
    candidate = address.strip()
    if not candidate or len(candidate) > 254:
        return False
    return bool(_EMAIL_RE.match(candidate))


def parse_address(raw: str) -> EmailAddress | None:
    """Parse a single RFC 5322 mailbox string into an ``EmailAddress``."""
    if not raw or not raw.strip():
        return None
    display_name, addr = email.utils.parseaddr(raw)
    cleaned_addr = addr.strip().lower()
    if not is_valid_email(cleaned_addr):
        return None
    return EmailAddress(address=cleaned_addr, display_name=_HEADER_CTRL_RE.sub(" ", display_name))


def require_address(raw: str) -> EmailAddress:
    """Parse a mailbox string or raise ``ValidationError`` if invalid."""
    parsed = parse_address(raw)
    if parsed is None:
        raise ValidationError(f"Invalid email address: {raw!r}", context={"raw": raw})
    return parsed


def parse_address_list(values: str | Iterable[str]) -> tuple[EmailAddress, ...]:
    """Parse one or more comma-separated RFC 5322 mailbox header values."""
    items = [values] if isinstance(values, str) else list(values)
    results: list[EmailAddress] = []
    seen: set[str] = set()
    for display_name, addr in email.utils.getaddresses(items):
        cleaned = addr.strip().lower()
        if not is_valid_email(cleaned) or cleaned in seen:
            continue
        seen.add(cleaned)
        results.append(EmailAddress(address=cleaned, display_name=_HEADER_CTRL_RE.sub(" ", display_name)))
    return tuple(results)


def extract_domain(address: str | EmailAddress) -> str:
    """Extract the lowercase domain portion of an email address."""
    raw = address.address if isinstance(address, EmailAddress) else address
    if "@" not in raw:
        return ""
    return raw.rsplit("@", 1)[1].strip().lower()


def normalize_message_id(raw: str) -> str:
    """Normalize a Message-ID token into lowercase angle-bracketed form."""
    if not raw:
        return ""
    match = _MESSAGE_ID_RE.search(raw)
    inner = match.group(0)[1:-1] if match else raw.strip().strip("<>")
    cleaned = _HEADER_CTRL_RE.sub("", inner).strip().lower()
    return f"<{cleaned}>" if cleaned else ""


def extract_message_ids(header_value: str) -> tuple[str, ...]:
    """Extract all ordered Message-ID tokens from a References/In-Reply-To header."""
    if not header_value:
        return ()
    matches = _MESSAGE_ID_RE.findall(header_value)
    if not matches:
        tokens = header_value.split()
    else:
        tokens = matches
    normalized: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        msg_id = normalize_message_id(token)
        if msg_id and msg_id not in seen:
            seen.add(msg_id)
            normalized.append(msg_id)
    return tuple(normalized)


def normalize_subject(subject: str) -> str:
    """Strip stacked reply/forward prefixes and collapse internal whitespace."""
    if not subject:
        return ""
    cleaned = _HEADER_CTRL_RE.sub(" ", subject)
    cleaned = _SUBJECT_PREFIX_RE.sub("", cleaned)
    return " ".join(cleaned.split()).strip()


def parse_email_date(raw: str | None) -> datetime:
    """Parse an RFC 2822 Date header into a timezone-aware UTC datetime."""
    if not raw:
        return datetime.now(timezone.utc)
    try:
        parsed = email.utils.parsedate_to_datetime(raw.strip())
    except (TypeError, ValueError, IndexError):
        return datetime.now(timezone.utc)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def sanitize_filename(filename: str, *, fallback: str = "attachment.bin", max_length: int = 128) -> str:
    """Remove path traversal segments and unsafe characters from a filename."""
    leaf = filename.replace("\\", "/").rsplit("/", 1)[-1].strip().strip(".")
    cleaned = _SAFE_FILENAME_RE.sub("_", leaf).strip("_.")
    if not cleaned:
        return fallback
    if len(cleaned) <= max_length:
        return cleaned
    if "." in cleaned:
        stem, ext = cleaned.rsplit(".", 1)
        budget = max(1, max_length - len(ext) - 1)
        return f"{stem[:budget]}.{ext}"
    return cleaned[:max_length]
