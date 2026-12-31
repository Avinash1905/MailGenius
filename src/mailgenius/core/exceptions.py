"""Structured exception hierarchy for MailGenius."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


class MailGeniusError(Exception):
    """Base exception carrying a stable error code and diagnostic context."""

    default_code: str = "MAILGENIUS_ERROR"
    default_retryable: bool = False

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        retryable: bool | None = None,
        context: Mapping[str, Any] | None = None,
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.default_code
        self.retryable = self.default_retryable if retryable is None else retryable
        self.context: dict[str, Any] = dict(context) if context else {}
        if cause is not None:
            self.__cause__ = cause

    def to_dict(self) -> dict[str, Any]:
        """Return a structured, log-safe dictionary representation."""
        payload: dict[str, Any] = {
            "error_type": type(self).__name__,
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
        }
        if self.context:
            payload["context"] = dict(self.context)
        if self.__cause__ is not None:
            payload["cause"] = f"{type(self.__cause__).__name__}: {self.__cause__}"
        return payload

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(message={self.message!r}, "
            f"code={self.code!r}, retryable={self.retryable!r})"
        )


class ConfigurationError(MailGeniusError):
    """Raised when configuration values are missing or invalid."""

    default_code = "CONFIG_INVALID"


class ValidationError(MailGeniusError):
    """Raised when user input, email addresses, or payloads fail validation."""

    default_code = "VALIDATION_FAILED"


class RegistryError(MailGeniusError):
    """Raised when plugin lookup, registration, or DI resolution fails."""

    default_code = "REGISTRY_ERROR"


class DuplicateEntryError(RegistryError):
    """Raised when registering an item with an already-taken key."""

    default_code = "REGISTRY_DUPLICATE"


class NotFoundError(RegistryError):
    """Raised when a requested plugin or dependency is not registered."""

    default_code = "REGISTRY_NOT_FOUND"


class IngestionError(MailGeniusError):
    """Base exception for errors occurring during email ingestion."""

    default_code = "INGESTION_ERROR"


class ParseError(IngestionError):
    """Raised when an EML, MIME, MBOX, or webhook payload cannot be parsed."""

    default_code = "INGESTION_PARSE_ERROR"


class MessageTooLargeError(IngestionError):
    """Raised when a message or attachment exceeds configured size limits."""

    default_code = "MESSAGE_TOO_LARGE"


class DuplicateMessageError(IngestionError):
    """Raised when a message is rejected as a duplicate by Message-ID or digest."""

    default_code = "DUPLICATE_MESSAGE"


class AttachmentQuarantinedError(IngestionError):
    """Raised when an attachment fails MIME or extension safety checks."""

    default_code = "ATTACHMENT_QUARANTINED"


class SourceConnectionError(IngestionError):
    """Raised when an upstream mail source cannot be reached or synced."""

    default_code = "SOURCE_CONNECTION_ERROR"
    default_retryable = True


class WebhookSignatureError(IngestionError):
    """Raised when an inbound webhook fails HMAC or timestamp verification."""

    default_code = "WEBHOOK_SIGNATURE_INVALID"


class TriageError(MailGeniusError):
    """Base exception for classification, scoring, and routing failures."""

    default_code = "TRIAGE_ERROR"


class ClassifierError(TriageError):
    """Raised when a triage classifier fails to evaluate a message."""

    default_code = "CLASSIFIER_FAILED"


class ResilienceError(MailGeniusError):
    """Base exception for retry, timeout, and circuit-breaker failures."""

    default_code = "RESILIENCE_ERROR"


class RetryExhaustedError(ResilienceError):
    """Raised after all retry attempts for a transient operation fail."""

    default_code = "RETRY_EXHAUSTED"
    default_retryable = True


class CircuitOpenError(ResilienceError):
    """Raised immediately when an operation is blocked by an open circuit breaker."""

    default_code = "CIRCUIT_OPEN"
    default_retryable = True


class CacheError(MailGeniusError):
    """Raised when cache serialization or backend operations fail."""

    default_code = "CACHE_ERROR"


def wrap_exception(
    exc: BaseException,
    error_cls: type[MailGeniusError] = MailGeniusError,
    *,
    message: str | None = None,
    context: Mapping[str, Any] | None = None,
) -> MailGeniusError:
    """Wrap an arbitrary exception into a structured MailGeniusError subclass."""
    if isinstance(exc, error_cls):
        if context:
            merged = dict(exc.context)
            merged.update(context)
            exc.context = merged
        return exc
    return error_cls(
        message or str(exc) or type(exc).__name__,
        context=context,
        cause=exc,
    )
