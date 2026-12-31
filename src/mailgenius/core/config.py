"""Typed configuration dataclasses and environment-variable loader."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

_TRUTHY = frozenset({"1", "true", "yes", "on"})
_FALSY = frozenset({"0", "false", "no", "off"})


def _parse_bool(raw: str, key: str) -> bool:
    normalized = raw.strip().lower()
    if normalized in _TRUTHY:
        return True
    if normalized in _FALSY:
        return False
    raise ValueError(f"Invalid boolean for {key}: {raw!r}")


def _parse_int(raw: str, key: str, minimum: int = 0) -> int:
    try:
        value = int(raw.strip())
    except ValueError as exc:
        raise ValueError(f"Invalid integer for {key}: {raw!r}") from exc
    if value < minimum:
        raise ValueError(f"{key} must be >= {minimum}, got {value}")
    return value


def _parse_float(raw: str, key: str, minimum: float = 0.0) -> float:
    try:
        value = float(raw.strip())
    except ValueError as exc:
        raise ValueError(f"Invalid float for {key}: {raw!r}") from exc
    if value < minimum:
        raise ValueError(f"{key} must be >= {minimum}, got {value}")
    return value


def _parse_tuple(raw: str) -> tuple[str, ...]:
    items = [item.strip().lower() for item in raw.split(",")]
    return tuple(item for item in items if item)


@dataclass(frozen=True, slots=True)
class ImapSettings:
    """Connection and polling parameters for IMAP mailbox sync."""

    host: str = ""
    port: int = 993
    username: str = ""
    password: str = ""
    use_ssl: bool = True
    mailbox: str = "INBOX"
    timeout_seconds: float = 30.0
    batch_size: int = 50

    def validate(self) -> None:
        if not 1 <= self.port <= 65535:
            raise ValueError(f"IMAP port out of range: {self.port}")
        if self.timeout_seconds <= 0:
            raise ValueError("IMAP timeout_seconds must be positive")
        if self.batch_size <= 0:
            raise ValueError("IMAP batch_size must be positive")


@dataclass(frozen=True, slots=True)
class IngestionSettings:
    """Limits and sanitization policy for inbound message ingestion."""

    max_message_bytes: int = 25 * 1024 * 1024
    max_attachment_bytes: int = 10 * 1024 * 1024
    max_attachments: int = 25
    strip_html_scripts: bool = True
    quarantine_dir: Path = field(default_factory=lambda: Path("quarantine"))
    dedup_window_size: int = 10_000

    def validate(self) -> None:
        if self.max_message_bytes <= 0:
            raise ValueError("max_message_bytes must be positive")
        if self.max_attachment_bytes <= 0:
            raise ValueError("max_attachment_bytes must be positive")
        if self.max_attachment_bytes > self.max_message_bytes:
            raise ValueError("max_attachment_bytes cannot exceed max_message_bytes")
        if self.max_attachments < 0:
            raise ValueError("max_attachments cannot be negative")
        if self.dedup_window_size <= 0:
            raise ValueError("dedup_window_size must be positive")


@dataclass(frozen=True, slots=True)
class TriageSettings:
    """Thresholds and sender lists controlling automated triage."""

    vip_domains: tuple[str, ...] = ()
    vip_addresses: tuple[str, ...] = ()
    bulk_threshold: float = 0.65
    high_priority_threshold: float = 0.70
    urgent_threshold: float = 0.85
    enable_bulk_filtering: bool = True

    def validate(self) -> None:
        for name, val in (
            ("bulk_threshold", self.bulk_threshold),
            ("high_priority_threshold", self.high_priority_threshold),
            ("urgent_threshold", self.urgent_threshold),
        ):
            if not 0.0 <= val <= 1.0:
                raise ValueError(f"{name} must be between 0.0 and 1.0, got {val}")
        if self.high_priority_threshold > self.urgent_threshold:
            raise ValueError("high_priority_threshold cannot exceed urgent_threshold")


@dataclass(frozen=True, slots=True)
class SecuritySettings:
    """Webhook verification and attachment safety controls."""

    webhook_secret: str = ""
    webhook_tolerance_seconds: int = 300
    allow_unsigned_webhooks: bool = False
    blocked_extensions: tuple[str, ...] = (
        ".exe",
        ".bat",
        ".cmd",
        ".com",
        ".scr",
        ".js",
        ".vbs",
        ".ps1",
        ".msi",
    )

    def validate(self) -> None:
        if self.webhook_tolerance_seconds <= 0:
            raise ValueError("webhook_tolerance_seconds must be positive")


@dataclass(frozen=True, slots=True)
class LoggingSettings:
    """Structured logging verbosity and format."""

    level: str = "INFO"
    json_format: bool = True
    include_caller: bool = False

    def validate(self) -> None:
        valid = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if self.level.upper() not in valid:
            raise ValueError(f"Unsupported log level: {self.level!r}")


@dataclass(frozen=True, slots=True)
class TelemetrySettings:
    """In-memory metrics and tracing configuration."""

    enabled: bool = True
    service_name: str = "mailgenius"
    max_spans: int = 2000

    def validate(self) -> None:
        if not self.service_name.strip():
            raise ValueError("service_name must be non-empty")
        if self.max_spans <= 0:
            raise ValueError("max_spans must be positive")


@dataclass(frozen=True, slots=True)
class MailGeniusSettings:
    """Aggregate immutable configuration for the MailGenius runtime."""

    environment: str = "development"
    imap: ImapSettings = field(default_factory=ImapSettings)
    ingestion: IngestionSettings = field(default_factory=IngestionSettings)
    triage: TriageSettings = field(default_factory=TriageSettings)
    security: SecuritySettings = field(default_factory=SecuritySettings)
    logging: LoggingSettings = field(default_factory=LoggingSettings)
    telemetry: TelemetrySettings = field(default_factory=TelemetrySettings)

    def validate(self) -> None:
        self.imap.validate()
        self.ingestion.validate()
        self.triage.validate()
        self.security.validate()
        self.logging.validate()
        self.telemetry.validate()

    def to_safe_dict(self) -> dict[str, Any]:
        """Serialize settings with secret values masked for safe diagnostics."""
        raw = asdict(self)
        if raw["imap"]["password"]:
            raw["imap"]["password"] = "***REDACTED***"
        if raw["security"]["webhook_secret"]:
            raw["security"]["webhook_secret"] = "***REDACTED***"
        raw["ingestion"]["quarantine_dir"] = str(self.ingestion.quarantine_dir)
        return raw


def load_settings(
    env: Mapping[str, str] | None = None,
    prefix: str = "MAILGENIUS_",
) -> MailGeniusSettings:
    """Build and validate settings from environment variables."""
    source = os.environ if env is None else env

    def get(name: str, default: str = "") -> str:
        return source.get(f"{prefix}{name}", default)

    imap = ImapSettings(
        host=get("IMAP_HOST"),
        port=_parse_int(get("IMAP_PORT", "993"), f"{prefix}IMAP_PORT", 1),
        username=get("IMAP_USERNAME"),
        password=get("IMAP_PASSWORD"),
        use_ssl=_parse_bool(get("IMAP_USE_SSL", "true"), f"{prefix}IMAP_USE_SSL"),
        mailbox=get("IMAP_MAILBOX", "INBOX"),
        timeout_seconds=_parse_float(get("IMAP_TIMEOUT", "30.0"), f"{prefix}IMAP_TIMEOUT", 0.1),
        batch_size=_parse_int(get("IMAP_BATCH_SIZE", "50"), f"{prefix}IMAP_BATCH_SIZE", 1),
    )
    ingestion = IngestionSettings(
        max_message_bytes=_parse_int(
            get("MAX_MESSAGE_BYTES", str(25 * 1024 * 1024)), f"{prefix}MAX_MESSAGE_BYTES", 1
        ),
        max_attachment_bytes=_parse_int(
            get("MAX_ATTACHMENT_BYTES", str(10 * 1024 * 1024)), f"{prefix}MAX_ATTACHMENT_BYTES", 1
        ),
        max_attachments=_parse_int(get("MAX_ATTACHMENTS", "25"), f"{prefix}MAX_ATTACHMENTS", 0),
        strip_html_scripts=_parse_bool(
            get("STRIP_HTML_SCRIPTS", "true"), f"{prefix}STRIP_HTML_SCRIPTS"
        ),
        quarantine_dir=Path(get("QUARANTINE_DIR", "quarantine")),
        dedup_window_size=_parse_int(
            get("DEDUP_WINDOW_SIZE", "10000"), f"{prefix}DEDUP_WINDOW_SIZE", 1
        ),
    )
    triage = TriageSettings(
        vip_domains=_parse_tuple(get("VIP_DOMAINS")),
        vip_addresses=_parse_tuple(get("VIP_ADDRESSES")),
        bulk_threshold=_parse_float(get("BULK_THRESHOLD", "0.65"), f"{prefix}BULK_THRESHOLD"),
        high_priority_threshold=_parse_float(
            get("HIGH_PRIORITY_THRESHOLD", "0.70"), f"{prefix}HIGH_PRIORITY_THRESHOLD"
        ),
        urgent_threshold=_parse_float(
            get("URGENT_THRESHOLD", "0.85"), f"{prefix}URGENT_THRESHOLD"
        ),
        enable_bulk_filtering=_parse_bool(
            get("ENABLE_BULK_FILTERING", "true"), f"{prefix}ENABLE_BULK_FILTERING"
        ),
    )
    security = SecuritySettings(
        webhook_secret=get("WEBHOOK_SECRET"),
        webhook_tolerance_seconds=_parse_int(
            get("WEBHOOK_TOLERANCE_SECONDS", "300"), f"{prefix}WEBHOOK_TOLERANCE_SECONDS", 1
        ),
        allow_unsigned_webhooks=_parse_bool(
            get("ALLOW_UNSIGNED_WEBHOOKS", "false"), f"{prefix}ALLOW_UNSIGNED_WEBHOOKS"
        ),
    )
    logging_cfg = LoggingSettings(
        level=get("LOG_LEVEL", "INFO").upper(),
        json_format=_parse_bool(get("LOG_JSON", "true"), f"{prefix}LOG_JSON"),
        include_caller=_parse_bool(get("LOG_INCLUDE_CALLER", "false"), f"{prefix}LOG_INCLUDE_CALLER"),
    )
    telemetry = TelemetrySettings(
        enabled=_parse_bool(get("TELEMETRY_ENABLED", "true"), f"{prefix}TELEMETRY_ENABLED"),
        service_name=get("SERVICE_NAME", "mailgenius"),
        max_spans=_parse_int(get("TELEMETRY_MAX_SPANS", "2000"), f"{prefix}TELEMETRY_MAX_SPANS", 1),
    )
    settings = MailGeniusSettings(
        environment=get("ENV", "development"),
        imap=imap,
        ingestion=ingestion,
        triage=triage,
        security=security,
        logging=logging_cfg,
        telemetry=telemetry,
    )
    settings.validate()
    return settings
