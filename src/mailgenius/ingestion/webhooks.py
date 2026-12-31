"""Signed inbound email webhook verification and payload handler."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from mailgenius.core.cache import sha256_bytes
from mailgenius.core.config import SecuritySettings
from mailgenius.core.exceptions import ParseError, WebhookSignatureError
from mailgenius.core.models import Attachment, EmailAddress, EmailMessage
from mailgenius.core.utils import (
    extract_message_ids,
    normalize_message_id,
    parse_address,
    parse_address_list,
    parse_email_date,
    sanitize_filename,
)
from mailgenius.ingestion.eml_parser import EmlParser

SIGNATURE_HEADER = "x-mailgenius-signature"
TIMESTAMP_HEADER = "x-mailgenius-timestamp"


def compute_webhook_signature(secret: str, timestamp: str, body: bytes) -> str:
    """Compute the lowercase hex HMAC-SHA256 signature for ``timestamp.body``."""
    signed_payload = f"{timestamp}.".encode() + body
    return hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()


@dataclass(frozen=True, slots=True)
class WebhookRequest:
    """Normalized HTTP webhook request envelope."""

    headers: Mapping[str, str]
    body: bytes
    content_type: str = "application/json"

    def get_header(self, name: str, default: str = "") -> str:
        target = name.lower()
        for key, value in self.headers.items():
            if key.lower() == target:
                return value
        return default


class WebhookInboundHandler:
    """Verify and parse inbound email webhook payloads into ``EmailMessage`` instances."""

    def __init__(
        self,
        security: SecuritySettings,
        *,
        eml_parser: EmlParser | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.security = security
        self.eml_parser = eml_parser or EmlParser(source="webhook")
        self._clock = clock

    def verify(self, request: WebhookRequest) -> None:
        """Validate webhook HMAC signature and anti-replay timestamp window."""
        if not self.security.webhook_secret:
            if self.security.allow_unsigned_webhooks:
                return
            raise WebhookSignatureError(
                "Webhook secret is not configured and unsigned webhooks are disabled"
            )

        signature = request.get_header(SIGNATURE_HEADER).strip().lower()
        timestamp = request.get_header(TIMESTAMP_HEADER).strip()
        if not signature or not timestamp:
            raise WebhookSignatureError("Missing required webhook signature or timestamp header")

        if signature.startswith("sha256="):
            signature = signature[7:]

        try:
            sent_epoch = float(timestamp)
        except ValueError as exc:
            raise WebhookSignatureError("Invalid webhook timestamp header", cause=exc) from exc

        skew = abs(self._clock() - sent_epoch)
        if skew > self.security.webhook_tolerance_seconds:
            raise WebhookSignatureError(
                f"Webhook timestamp outside allowed tolerance ({skew:.1f}s)",
                context={"skew_seconds": round(skew, 1)},
            )

        expected = compute_webhook_signature(self.security.webhook_secret, timestamp, request.body)
        if not hmac.compare_digest(signature, expected):
            raise WebhookSignatureError("Webhook HMAC signature mismatch")

    def handle(self, request: WebhookRequest) -> EmailMessage:
        """Verify and decode an inbound webhook request into an ``EmailMessage``."""
        self.verify(request)
        ctype = (request.content_type or request.get_header("content-type")).lower()
        if "message/rfc822" in ctype:
            return self.eml_parser.parse_bytes(request.body)
        return self._parse_json_payload(request.body)

    def _parse_json_payload(self, raw_body: bytes) -> EmailMessage:
        try:
            data = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ParseError("Webhook JSON body is invalid", cause=exc) from exc
        if not isinstance(data, Mapping):
            raise ParseError("Webhook JSON body must be an object")

        if "raw_eml" in data and isinstance(data["raw_eml"], str):
            raw_eml = data["raw_eml"].encode("utf-8")
            return self.eml_parser.parse_bytes(raw_eml)

        sender = parse_address(str(data.get("from", "")))
        if sender is None:
            raise ParseError("Webhook payload missing valid 'from' address")

        recipients = parse_address_list(data.get("to", []))
        cc = parse_address_list(data.get("cc", []))
        reply_to = parse_address(str(data.get("reply_to", "")))
        subject = str(data.get("subject", "")).strip()
        headers = {str(k): str(v) for k, v in data.get("headers", {}).items()}

        msg_id = normalize_message_id(str(data.get("message_id", "")))
        if not msg_id:
            digest = sha256_bytes(raw_body)[:24]
            msg_id = f"<wh-{digest}@mailgenius.local>"

        in_reply_to_ids = extract_message_ids(str(data.get("in_reply_to", "")))
        references = extract_message_ids(str(data.get("references", "")))
        attachments = self._parse_attachments(data.get("attachments", []))

        return EmailMessage(
            message_id=msg_id,
            sender=sender,
            subject=subject,
            recipients=recipients,
            cc=cc,
            reply_to=reply_to,
            in_reply_to=in_reply_to_ids[0] if in_reply_to_ids else "",
            references=references,
            sent_at=parse_email_date(data.get("date")),
            body_text=str(data.get("text", "")),
            body_html=str(data.get("html", "")),
            headers=headers,
            attachments=attachments,
            source="webhook",
            raw_size_bytes=len(raw_body),
        )

    @staticmethod
    def _parse_attachments(raw_items: object) -> tuple[Attachment, ...]:
        if not isinstance(raw_items, list):
            return ()
        results: list[Attachment] = []
        for entry in raw_items:
            if not isinstance(entry, Mapping):
                continue
            b64_data = entry.get("content_base64", "")
            try:
                content = base64.b64decode(b64_data, validate=True) if isinstance(b64_data, str) and b64_data else b""
            except ValueError as exc:
                raise ParseError("Invalid base64 attachment data in webhook", cause=exc) from exc
            results.append(
                Attachment(
                    filename=sanitize_filename(str(entry.get("filename", "attachment.bin"))),
                    content_type=str(entry.get("content_type", "application/octet-stream")).lower(),
                    size_bytes=len(content),
                    sha256=sha256_bytes(content),
                    data=content,
                )
            )
        return tuple(results)
