"""RFC 5322 / EML MIME parser with multipart body and attachment extraction."""

from __future__ import annotations

import email
import email.policy
from email.message import EmailMessage as StdlibEmailMessage
from pathlib import Path

from mailgenius.core.cache import sha256_bytes
from mailgenius.core.exceptions import MessageTooLargeError, ParseError
from mailgenius.core.models import Attachment, EmailAddress, EmailMessage
from mailgenius.core.utils import (
    extract_message_ids,
    normalize_message_id,
    parse_address,
    parse_address_list,
    parse_email_date,
    sanitize_filename,
)


class EmlParser:
    """Parse raw RFC 5322 bytes or ``.eml`` files into normalized ``EmailMessage`` objects."""

    def __init__(
        self,
        *,
        max_message_bytes: int = 25 * 1024 * 1024,
        max_attachment_bytes: int = 10 * 1024 * 1024,
        max_attachments: int = 25,
        source: str = "eml",
    ) -> None:
        self.max_message_bytes = max_message_bytes
        self.max_attachment_bytes = max_attachment_bytes
        self.max_attachments = max_attachments
        self.source = source

    def parse_file(self, path: str | Path) -> EmailMessage:
        """Read and parse an ``.eml`` file from disk."""
        file_path = Path(path)
        size = file_path.stat().st_size
        if size > self.max_message_bytes:
            raise MessageTooLargeError(
                f"EML file exceeds max_message_bytes ({size} > {self.max_message_bytes})",
                context={"path": str(file_path), "size": size},
            )
        return self.parse_bytes(file_path.read_bytes())

    def parse_bytes(self, raw: bytes) -> EmailMessage:
        """Parse raw RFC 5322 message bytes."""
        if len(raw) > self.max_message_bytes:
            raise MessageTooLargeError(
                f"Message exceeds max_message_bytes ({len(raw)} > {self.max_message_bytes})",
                context={"size": len(raw)},
            )
        if not raw.strip():
            raise ParseError("Cannot parse empty EML payload")
        try:
            msg = email.message_from_bytes(raw, policy=email.policy.default)
        except Exception as exc:
            raise ParseError("Failed to parse MIME message", cause=exc) from exc
        if not isinstance(msg, StdlibEmailMessage):
            raise ParseError("Unexpected MIME parser message type")
        return self.parse_message(msg, raw_size_bytes=len(raw))

    def parse_message(self, msg: StdlibEmailMessage, *, raw_size_bytes: int = 0) -> EmailMessage:
        """Convert a stdlib ``email.message.EmailMessage`` into a MailGenius model."""
        headers = {key: str(value) for key, value in msg.items()}
        sender = parse_address(str(msg.get("From", ""))) or EmailAddress(
            address="unknown@invalid.local", display_name=""
        )
        recipients = parse_address_list(msg.get_all("To", []))
        cc = parse_address_list(msg.get_all("Cc", []))
        bcc = parse_address_list(msg.get_all("Bcc", []))
        reply_to = parse_address(str(msg.get("Reply-To", "")))

        raw_msg_id = str(msg.get("Message-ID", ""))
        message_id = normalize_message_id(raw_msg_id)
        if not message_id:
            fallback_seed = f"{sender.address}|{msg.get('Date', '')}|{msg.get('Subject', '')}".encode()
            message_id = f"<gen-{sha256_bytes(fallback_seed)[:24]}@mailgenius.local>"

        in_reply_to_ids = extract_message_ids(str(msg.get("In-Reply-To", "")))
        in_reply_to = in_reply_to_ids[0] if in_reply_to_ids else ""
        references = extract_message_ids(" ".join(str(v) for v in msg.get_all("References", [])))

        subject = str(msg.get("Subject", "")).strip()
        sent_at = parse_email_date(msg.get("Date"))

        plain_parts: list[str] = []
        html_parts: list[str] = []
        attachments: list[Attachment] = []
        self._walk_parts(msg, plain_parts, html_parts, attachments)

        return EmailMessage(
            message_id=message_id,
            sender=sender,
            subject=subject,
            recipients=recipients,
            cc=cc,
            bcc=bcc,
            reply_to=reply_to,
            in_reply_to=in_reply_to,
            references=references,
            sent_at=sent_at,
            body_text="\n\n".join(p for p in plain_parts if p.strip()).strip(),
            body_html="\n".join(h for h in html_parts if h.strip()).strip(),
            headers=headers,
            attachments=tuple(attachments),
            source=self.source,
            raw_size_bytes=raw_size_bytes,
        )

    def _walk_parts(
        self,
        msg: StdlibEmailMessage,
        plain_parts: list[str],
        html_parts: list[str],
        attachments: list[Attachment],
    ) -> None:
        if not msg.is_multipart():
            self._consume_leaf(msg, plain_parts, html_parts, attachments)
            return
        for part in msg.walk():
            if part.is_multipart():
                continue
            self._consume_leaf(part, plain_parts, html_parts, attachments)  # type: ignore[arg-type]

    def _consume_leaf(
        self,
        part: StdlibEmailMessage,
        plain_parts: list[str],
        html_parts: list[str],
        attachments: list[Attachment],
    ) -> None:
        content_type = part.get_content_type().lower()
        disposition = (part.get_content_disposition() or "").lower()
        filename = part.get_filename()
        content_id = str(part.get("Content-ID", "")).strip().strip("<>")

        is_attachment = disposition == "attachment" or bool(filename) or (
            disposition == "inline" and content_type not in {"text/plain", "text/html"}
        )

        if is_attachment:
            if len(attachments) >= self.max_attachments:
                return
            payload = self._decode_bytes(part)
            if len(payload) > self.max_attachment_bytes:
                raise MessageTooLargeError(
                    f"Attachment exceeds max_attachment_bytes ({len(payload)} > {self.max_attachment_bytes})",
                    context={"filename": filename or "attachment.bin", "size": len(payload)},
                )
            safe_name = sanitize_filename(filename or f"part-{len(attachments) + 1}.bin")
            attachments.append(
                Attachment(
                    filename=safe_name,
                    content_type=content_type,
                    size_bytes=len(payload),
                    content_id=content_id,
                    is_inline=(disposition == "inline"),
                    sha256=sha256_bytes(payload),
                    data=payload,
                )
            )
            return

        if content_type == "text/plain":
            plain_parts.append(self._decode_text(part))
        elif content_type == "text/html":
            html_parts.append(self._decode_text(part))

    @staticmethod
    def _decode_bytes(part: StdlibEmailMessage) -> bytes:
        raw = part.get_payload(decode=True)
        if isinstance(raw, bytes):
            return raw
        if isinstance(raw, str):
            return raw.encode("utf-8", errors="replace")
        return b""

    def _decode_text(self, part: StdlibEmailMessage) -> str:
        charset = part.get_content_charset() or "utf-8"
        raw = self._decode_bytes(part)
        try:
            return raw.decode(charset, errors="replace")
        except LookupError:
            return raw.decode("utf-8", errors="replace")
