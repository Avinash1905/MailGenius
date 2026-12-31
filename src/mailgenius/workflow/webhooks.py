"""HMAC-SHA256 webhook signing, verification, and delivery dispatcher."""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

SIGNATURE_HEADER = "X-MailGenius-Signature"
TIMESTAMP_HEADER = "X-MailGenius-Timestamp"
EVENT_HEADER = "X-MailGenius-Event"
DELIVERY_HEADER = "X-MailGenius-Delivery"


def sign_payload(secret: str, payload: bytes, timestamp: int) -> str:
    """Compute the versioned HMAC-SHA256 signature for timestamp.payload."""
    signed_content = f"{timestamp}.".encode("utf-8") + payload
    digest = hmac.new(secret.encode("utf-8"), signed_content, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


def verify_signature(
    secret: str,
    payload: bytes,
    signature_header: str,
    *,
    now_ts: int,
    tolerance_seconds: int = 300,
) -> bool:
    """Verify a webhook signature header and enforce a replay window."""
    parts: dict[str, str] = {}
    for item in signature_header.split(","):
        if "=" not in item:
            return False
        k, v = item.split("=", 1)
        parts[k.strip()] = v.strip()

    raw_ts = parts.get("t")
    sig = parts.get("v1")
    if not raw_ts or not sig:
        return False
    try:
        ts = int(raw_ts)
    except ValueError:
        return False
    if abs(now_ts - ts) > tolerance_seconds:
        return False

    expected = sign_payload(secret, payload, ts).split("v1=", 1)[1]
    return hmac.compare_digest(expected, sig)


@dataclass(frozen=True)
class WebhookSubscription:
    """Target endpoint subscribed to one or more MailGenius event types."""

    subscription_id: str
    url: str
    secret: str
    events: frozenset[str] = field(default_factory=lambda: frozenset({"*"}))
    enabled: bool = True

    def matches(self, event_type: str) -> bool:
        """Return True if this enabled subscription should receive event_type."""
        return self.enabled and ("*" in self.events or event_type in self.events)


@dataclass(frozen=True)
class WebhookDelivery:
    """Result record produced for a webhook dispatch attempt."""

    delivery_id: str
    subscription_id: str
    event_type: str
    url: str
    status_code: int | None
    attempts: int
    succeeded: bool
    signature: str
    error: str | None = None


TransportFn = Callable[[str, bytes, Mapping[str, str]], int]


class WebhookDispatcher:
    """Sign and deliver workflow events to subscribed webhook endpoints."""

    def __init__(
        self,
        transport: TransportFn,
        *,
        max_retries: int = 2,
    ) -> None:
        self._transport = transport
        self.max_retries = max(0, max_retries)
        self._subscriptions: dict[str, WebhookSubscription] = {}
        self._history: list[WebhookDelivery] = []

    def register(self, subscription: WebhookSubscription) -> None:
        """Register or replace a webhook subscription."""
        self._subscriptions[subscription.subscription_id] = subscription

    def unregister(self, subscription_id: str) -> bool:
        """Remove a webhook subscription; returns True if removed."""
        return self._subscriptions.pop(subscription_id, None) is not None

    def dispatch(
        self,
        event_type: str,
        data: Mapping[str, Any],
        *,
        timestamp: int,
    ) -> list[WebhookDelivery]:
        """Serialize, sign, and send event_type to all matching subscriptions."""
        body_dict = {
            "event": event_type,
            "timestamp": timestamp,
            "data": dict(data),
        }
        payload = json.dumps(body_dict, sort_keys=True, separators=(",", ":")).encode("utf-8")
        deliveries: list[WebhookDelivery] = []

        for sub in self._subscriptions.values():
            if not sub.matches(event_type):
                continue
            delivery = self._send_one(sub, event_type, payload, timestamp)
            self._history.append(delivery)
            deliveries.append(delivery)
        return deliveries

    def history(self) -> list[WebhookDelivery]:
        """Return a copy of all recorded delivery results."""
        return list(self._history)

    def _send_one(
        self,
        sub: WebhookSubscription,
        event_type: str,
        payload: bytes,
        timestamp: int,
    ) -> WebhookDelivery:
        delivery_id = uuid.uuid4().hex[:16]
        signature = sign_payload(sub.secret, payload, timestamp)
        headers = {
            "Content-Type": "application/json",
            EVENT_HEADER: event_type,
            TIMESTAMP_HEADER: str(timestamp),
            SIGNATURE_HEADER: signature,
            DELIVERY_HEADER: delivery_id,
        }
        last_status: int | None = None
        last_error: str | None = None
        for attempt in range(1, self.max_retries + 2):
            try:
                status = self._transport(sub.url, payload, headers)
                last_status = status
                if 200 <= status < 300:
                    return WebhookDelivery(
                        delivery_id=delivery_id,
                        subscription_id=sub.subscription_id,
                        event_type=event_type,
                        url=sub.url,
                        status_code=status,
                        attempts=attempt,
                        succeeded=True,
                        signature=signature,
                    )
                last_error = f"HTTP {status}"
                if 400 <= status < 500 and status != 429:
                    break
            except Exception as exc:  # noqa: BLE001
                last_error = str(exc)

        return WebhookDelivery(
            delivery_id=delivery_id,
            subscription_id=sub.subscription_id,
            event_type=event_type,
            url=sub.url,
            status_code=last_status,
            attempts=attempt,
            succeeded=False,
            signature=signature,
            error=last_error,
        )
