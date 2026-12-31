"""Structured logging with correlation IDs and secret redaction."""

from __future__ import annotations

import json
import logging
import sys
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

_CORRELATION_ID: ContextVar[str] = ContextVar("mailgenius_correlation_id", default="")
_EXTRA_CONTEXT: ContextVar[dict[str, Any]] = ContextVar("mailgenius_extra_context", default={})

_SENSITIVE_KEYS = frozenset(
    {"password", "secret", "token", "api_key", "authorization", "cookie", "webhook_secret"}
)

_RESERVED_RECORD_ATTRS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "thread",
        "threadName",
        "taskName",
    }
)


def get_correlation_id() -> str:
    """Return the active correlation ID for the current execution context."""
    return _CORRELATION_ID.get()


def set_correlation_id(correlation_id: str | None = None) -> str:
    """Set or generate a correlation ID and return its value."""
    value = correlation_id or uuid.uuid4().hex
    _CORRELATION_ID.set(value)
    return value


@contextmanager
def correlation_context(
    correlation_id: str | None = None,
    **fields: Any,
) -> Iterator[str]:
    """Bind a correlation ID and optional structured fields for a block."""
    cid = correlation_id or _CORRELATION_ID.get() or uuid.uuid4().hex
    cid_token = _CORRELATION_ID.set(cid)
    merged = dict(_EXTRA_CONTEXT.get())
    merged.update(fields)
    ctx_token = _EXTRA_CONTEXT.set(merged)
    try:
        yield cid
    finally:
        _EXTRA_CONTEXT.reset(ctx_token)
        _CORRELATION_ID.reset(cid_token)


def redact_mapping(data: Mapping[str, Any]) -> dict[str, Any]:
    """Recursively mask values whose keys suggest sensitive credentials."""
    sanitized: dict[str, Any] = {}
    for key, value in data.items():
        if key.lower() in _SENSITIVE_KEYS:
            sanitized[key] = "***REDACTED***"
        elif isinstance(value, Mapping):
            sanitized[key] = redact_mapping(value)
        else:
            sanitized[key] = value
    return sanitized


class ContextFilter(logging.Filter):
    """Attach correlation ID and contextvars fields to every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.correlation_id = _CORRELATION_ID.get() or "-"
        record.context_fields = dict(_EXTRA_CONTEXT.get())
        return True


class JsonLogFormatter(logging.Formatter):
    """Emit log records as single-line UTF-8 JSON objects."""

    def __init__(self, include_caller: bool = False) -> None:
        super().__init__()
        self.include_caller = include_caller

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "correlation_id": getattr(record, "correlation_id", "-"),
        }
        if self.include_caller:
            payload["caller"] = f"{record.module}.{record.funcName}:{record.lineno}"

        context_fields = getattr(record, "context_fields", None)
        if isinstance(context_fields, Mapping) and context_fields:
            payload["context"] = redact_mapping(context_fields)

        extras = {
            k: v
            for k, v in record.__dict__.items()
            if k not in _RESERVED_RECORD_ATTRS and k not in {"correlation_id", "context_fields"}
        }
        if extras:
            payload["extra"] = redact_mapping(extras)

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        if record.stack_info:
            payload["stack"] = self.formatStack(record.stack_info)

        return json.dumps(payload, default=str, ensure_ascii=False)


class TextLogFormatter(logging.Formatter):
    """Human-readable log formatter including correlation ID."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        cid = getattr(record, "correlation_id", "-")
        base = f"{ts} [{record.levelname:<8}] {record.name} (cid={cid}) {record.getMessage()}"
        if record.exc_info:
            base += "\n" + self.formatException(record.exc_info)
        return base


def configure_logging(
    level: str = "INFO",
    *,
    json_format: bool = True,
    include_caller: bool = False,
    logger_name: str = "mailgenius",
    stream: Any = None,
) -> logging.Logger:
    """Configure and return the MailGenius logger with idempotent handlers."""
    logger = logging.getLogger(logger_name)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.handlers.clear()
    logger.filters.clear()

    handler = logging.StreamHandler(stream if stream is not None else sys.stderr)
    handler.addFilter(ContextFilter())
    if json_format:
        handler.setFormatter(JsonLogFormatter(include_caller=include_caller))
    else:
        handler.setFormatter(TextLogFormatter())

    logger.addHandler(handler)
    logger.propagate = False
    return logger


def get_logger(name: str) -> logging.Logger:
    """Return a namespaced child logger under the mailgenius hierarchy."""
    if name.startswith("mailgenius"):
        return logging.getLogger(name)
    return logging.getLogger(f"mailgenius.{name}")
