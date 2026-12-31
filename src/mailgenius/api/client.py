"""Python SDK client for the MailGenius HTTP API."""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, Optional
from urllib import parse as urllib_parse
from urllib import request as urllib_request

try:
    import httpx

    HAS_HTTPX = True
except ImportError:  # pragma: no cover - optional dependency fallback
    httpx = None  # type: ignore[assignment]
    HAS_HTTPX = False


TransportFn = Callable[[str, str, Optional[Dict[str, Any]], Dict[str, str]], Dict[str, Any]]


class MailGeniusClient:
    """Synchronous HTTP client for MailGenius with pluggable transport for testing."""

    def __init__(
        self,
        base_url: str = "http://localhost:8000",
        *,
        api_key: Optional[str] = None,
        timeout: float = 10.0,
        transport: Optional[TransportFn] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self._transport = transport

    def _headers(self) -> Dict[str, str]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/{path.lstrip('/')}"
        if params:
            query = urllib_parse.urlencode(
                {k: v for k, v in params.items() if v is not None}
            )
            if query:
                url = f"{url}?{query}"

        headers = self._headers()
        if self._transport is not None:
            return self._transport(method.upper(), url, json_body, headers)

        if HAS_HTTPX:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.request(method.upper(), url, json=json_body, headers=headers)
                resp.raise_for_status()
                return resp.json()

        data = json.dumps(json_body).encode("utf-8") if json_body is not None else None
        req = urllib_request.Request(url, data=data, headers=headers, method=method.upper())
        with urllib_request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}

    def health(self) -> Dict[str, Any]:
        return self.request("GET", "/health")

    def list_inbox(
        self,
        *,
        label: Optional[str] = None,
        priority: Optional[str] = None,
        unread_only: bool = False,
        limit: int = 50,
    ) -> Dict[str, Any]:
        return self.request(
            "GET",
            "/api/v1/inbox",
            params={
                "label": label,
                "priority": priority,
                "unread_only": unread_only,
                "limit": limit,
            },
        )

    def get_thread(self, thread_id: str) -> Dict[str, Any]:
        return self.request("GET", f"/api/v1/threads/{thread_id}")

    def triage(
        self,
        *,
        message_id: str,
        subject: str,
        body: str,
        sender: str,
        headers: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        return self.request(
            "POST",
            "/api/v1/triage",
            json_body={
                "message_id": message_id,
                "subject": subject,
                "body": body,
                "sender": sender,
                "headers": headers or {},
            },
        )

    def generate_draft(
        self,
        *,
        thread_id: str,
        recipient: str,
        subject: str,
        context: str = "",
        tone: str = "professional",
    ) -> Dict[str, Any]:
        return self.request(
            "POST",
            "/api/v1/drafts",
            json_body={
                "thread_id": thread_id,
                "recipient": recipient,
                "subject": subject,
                "context": context,
                "tone": tone,
            },
        )

    def search(self, query: str, *, limit: int = 10, mode: str = "hybrid") -> Dict[str, Any]:
        return self.request(
            "POST",
            "/api/v1/search",
            json_body={"query": query, "limit": limit, "mode": mode},
        )

    def get_digest(self, period: str = "daily") -> Dict[str, Any]:
        return self.request("GET", "/api/v1/digest", params={"period": period})

    def list_rules(self) -> Dict[str, Any]:
        return self.request("GET", "/api/v1/rules")

    def list_sla(self) -> Dict[str, Any]:
        return self.request("GET", "/api/v1/sla")

    def list_audit(self, limit: int = 100) -> Dict[str, Any]:
        return self.request("GET", "/api/v1/audit", params={"limit": limit})


__all__ = ["HAS_HTTPX", "MailGeniusClient", "TransportFn"]
