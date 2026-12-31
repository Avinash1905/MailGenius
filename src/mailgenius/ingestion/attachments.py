"""Attachment MIME verification, magic-byte inspection, and quarantine storage."""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path

from mailgenius.core.cache import sha256_bytes
from mailgenius.core.config import SecuritySettings
from mailgenius.core.models import Attachment, utc_now
from mailgenius.core.utils import sanitize_filename

_MAGIC_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"MZ", "application/x-dosexec"),
    (b"\x7fELF", "application/x-elf"),
    (b"%PDF-", "application/pdf"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"PK\x03\x04", "application/zip"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)

_EXECUTABLE_MIMES = frozenset(
    {
        "application/x-dosexec",
        "application/x-msdownload",
        "application/x-elf",
        "application/x-sh",
        "application/javascript",
        "text/javascript",
    }
)

_ZIP_BASED_TYPES = frozenset(
    {
        "application/zip",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "application/java-archive",
    }
)


def sniff_mime_from_magic(data: bytes) -> str | None:
    """Detect common binary MIME types using leading magic bytes."""
    for signature, mime in _MAGIC_SIGNATURES:
        if data.startswith(signature):
            return mime
    return None


@dataclass(frozen=True, slots=True)
class AttachmentScanResult:
    """Safety evaluation result for a single attachment."""

    safe: bool
    attachment: Attachment
    reasons: tuple[str, ...] = ()
    detected_mime: str | None = None
    quarantine_path: Path | None = None


class AttachmentGuard:
    """Validate inbound email attachments and quarantine risky files."""

    def __init__(
        self,
        security: SecuritySettings | None = None,
        *,
        quarantine_dir: str | Path = "quarantine",
        max_attachment_bytes: int = 10 * 1024 * 1024,
    ) -> None:
        self.security = security or SecuritySettings()
        self.quarantine_dir = Path(quarantine_dir)
        self.max_attachment_bytes = max_attachment_bytes
        self._blocked_exts = frozenset(ext.lower() for ext in self.security.blocked_extensions)

    def inspect(
        self,
        attachment: Attachment,
        *,
        quarantine_on_fail: bool = True,
    ) -> AttachmentScanResult:
        """Inspect an attachment and optionally move unsafe payloads to quarantine."""
        reasons: list[str] = []
        safe_name = sanitize_filename(attachment.filename)
        ext = attachment.extension

        if ext in self._blocked_exts:
            reasons.append(f"blocked_extension:{ext}")
        if self._has_double_dangerous_extension(safe_name):
            reasons.append("double_extension_spoofing")
        if attachment.size_bytes > self.max_attachment_bytes:
            reasons.append(f"size_exceeded:{attachment.size_bytes}")
        if attachment.content_type.lower() in _EXECUTABLE_MIMES:
            reasons.append(f"blocked_mime:{attachment.content_type.lower()}")

        detected = sniff_mime_from_magic(attachment.data) if attachment.data else None
        if detected is not None:
            if detected in _EXECUTABLE_MIMES:
                reasons.append(f"executable_magic_bytes:{detected}")
            elif self._is_suspicious_mismatch(attachment.content_type.lower(), detected):
                reasons.append(f"mime_mismatch:{attachment.content_type.lower()}!={detected}")

        if not reasons:
            return AttachmentScanResult(
                safe=True,
                attachment=attachment,
                reasons=(),
                detected_mime=detected,
            )

        reason_summary = ";".join(reasons)
        digest = attachment.sha256 or sha256_bytes(attachment.data)
        flagged = replace(
            attachment,
            sha256=digest,
            quarantined=True,
            quarantine_reason=reason_summary,
            data=b"" if quarantine_on_fail else attachment.data,
        )
        q_path: Path | None = None
        if quarantine_on_fail:
            q_path = self._write_quarantine(attachment, digest, safe_name, reasons)

        return AttachmentScanResult(
            safe=False,
            attachment=flagged,
            reasons=tuple(reasons),
            detected_mime=detected,
            quarantine_path=q_path,
        )

    def _has_double_dangerous_extension(self, filename: str) -> bool:
        parts = filename.lower().split(".")
        if len(parts) < 3:
            return False
        return any(f".{part}" in self._blocked_exts for part in parts[1:-1])

    @staticmethod
    def _is_suspicious_mismatch(declared: str, detected: str) -> bool:
        if not declared or declared == "application/octet-stream":
            return False
        if detected == "application/zip" and declared in _ZIP_BASED_TYPES:
            return False
        return declared != detected

    def _write_quarantine(
        self,
        attachment: Attachment,
        digest: str,
        safe_name: str,
        reasons: list[str],
    ) -> Path:
        self.quarantine_dir.mkdir(parents=True, exist_ok=True)
        blob_path = self.quarantine_dir / f"{digest[:16]}_{safe_name}.quarantined"
        blob_path.write_bytes(attachment.data)
        meta_path = blob_path.with_suffix(blob_path.suffix + ".json")
        metadata = {
            "original_filename": attachment.filename,
            "sanitized_filename": safe_name,
            "declared_content_type": attachment.content_type,
            "size_bytes": attachment.size_bytes,
            "sha256": digest,
            "reasons": reasons,
            "quarantined_at": utc_now().isoformat(),
        }
        meta_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        return blob_path
