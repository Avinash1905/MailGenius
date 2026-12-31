"""Email signature block manager with plain-text and HTML rendering."""

from __future__ import annotations

from dataclasses import dataclass
import html
import re


@dataclass(frozen=True)
class SignatureBlock:
    """Reusable email signature block for outbound drafts."""

    signature_id: str
    name: str
    plain_text: str
    html_text: str = ""
    signoff: str = "Best regards,"
    include_delimiter: bool = True
    is_default: bool = False
    for_internal: bool = False
    for_replies: bool = False

    def render_plain(self) -> str:
        """Render the complete plain-text signature block."""
        body = self.plain_text.strip()
        prefix = f"{self.signoff}\n" if self.signoff else ""
        delim = "-- \n" if self.include_delimiter else ""
        return f"{prefix}{delim}{body}".strip()

    def render_html(self) -> str:
        """Render an HTML signature, safely escaping plain text if HTML is omitted."""
        if self.html_text.strip():
            inner = self.html_text.strip()
        else:
            escaped_lines = "<br>".join(html.escape(line) for line in self.plain_text.strip().splitlines())
            inner = f"<div style=\"font-family:sans-serif;color:#333;\">{escaped_lines}</div>"
        signoff_html = f"<p>{html.escape(self.signoff)}</p>" if self.signoff else ""
        delim = "<div style=\"color:#888;\">-- </div>" if self.include_delimiter else ""
        return f"{signoff_html}{delim}{inner}"

    @classmethod
    def from_profile(
        cls,
        *,
        signature_id: str,
        full_name: str,
        title: str = "",
        company: str = "",
        email: str = "",
        phone: str = "",
        website: str = "",
        signoff: str = "Best regards,",
        is_default: bool = False,
    ) -> "SignatureBlock":
        """Build a clean signature block from structured contact fields."""
        lines = [full_name.strip()]
        role_line = " | ".join(part.strip() for part in (title, company) if part.strip())
        if role_line:
            lines.append(role_line)
        contact_line = " · ".join(part.strip() for part in (email, phone) if part.strip())
        if contact_line:
            lines.append(contact_line)
        if website.strip():
            lines.append(website.strip())
        return cls(
            signature_id=signature_id,
            name=full_name.strip(),
            plain_text="\n".join(lines),
            signoff=signoff,
            is_default=is_default,
        )


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).lower()


class SignatureManager:
    """Stores, selects, and idempotently appends email signatures."""

    def __init__(self) -> None:
        self._signatures: dict[str, SignatureBlock] = {}

    def register(self, signature: SignatureBlock) -> None:
        if not signature.signature_id.strip():
            raise ValueError("signature_id must not be empty")
        self._signatures[signature.signature_id] = signature

    def remove(self, signature_id: str) -> bool:
        return self._signatures.pop(signature_id, None) is not None

    def get(self, signature_id: str) -> SignatureBlock | None:
        return self._signatures.get(signature_id)

    def list_all(self) -> list[SignatureBlock]:
        return sorted(self._signatures.values(), key=lambda s: (not s.is_default, s.signature_id))

    def select(
        self,
        *,
        signature_id: str | None = None,
        is_internal: bool = False,
        is_reply: bool = False,
    ) -> SignatureBlock | None:
        """Choose the most appropriate signature for the outgoing context."""
        if signature_id:
            return self._signatures.get(signature_id)
        candidates = list(self._signatures.values())
        if not candidates:
            return None

        if is_reply:
            reply_matches = [s for s in candidates if s.for_replies]
            if reply_matches:
                return reply_matches[0]
        if is_internal:
            internal_matches = [s for s in candidates if s.for_internal]
            if internal_matches:
                return internal_matches[0]
        defaults = [s for s in candidates if s.is_default]
        return defaults[0] if defaults else candidates[0]

    def has_signature(self, body: str, signature: SignatureBlock) -> bool:
        """Return True when the body already appears to end with the signature."""
        norm_body = _normalize_ws(body)
        if not norm_body:
            return False
        sig_first_line = _normalize_ws(signature.plain_text.splitlines()[0] if signature.plain_text else "")
        norm_sig = _normalize_ws(signature.plain_text)
        if norm_sig and norm_sig in norm_body:
            return True
        if "\n-- " in (body or "") or (body or "").rstrip().endswith(sig_first_line):
            return bool(sig_first_line and norm_body.endswith(sig_first_line))
        return False

    def apply(
        self,
        body: str,
        *,
        signature_id: str | None = None,
        is_internal: bool = False,
        is_reply: bool = False,
        as_html: bool = False,
    ) -> str:
        """Append the selected signature unless one is already present."""
        selected = self.select(signature_id=signature_id, is_internal=is_internal, is_reply=is_reply)
        if selected is None:
            return body
        if self.has_signature(body, selected):
            return body
        rendered = selected.render_html() if as_html else selected.render_plain()
        separator = "<br><br>" if as_html else "\n\n"
        return f"{(body or '').rstrip()}{separator}{rendered}" if body else rendered
