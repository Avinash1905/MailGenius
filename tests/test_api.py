"""Tests for MailGenius API schemas, middleware, route handlers, SDK client, and CLI."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

import pytest

from mailgenius.api.app import create_app
from mailgenius.api.client import MailGeniusClient
from mailgenius.api.middleware import (
    RequestContext,
    SlidingWindowRateLimiter,
    generate_request_id,
)
from mailgenius.api.routes_drafts import _build_digest_impl
from mailgenius.api.routes_inbox import _get_thread_impl, _list_messages_impl
from mailgenius.api.schemas import (
    AuditEventSchema,
    DigestResponse,
    SLAStatusSchema,
    model_to_dict,
)
from mailgenius.cli import main as cli_main


def test_request_id_and_context_timing() -> None:
    assert generate_request_id("custom-123") == "custom-123"
    generated = generate_request_id(None)
    assert generated.startswith("req-") and len(generated) > 8

    ctx = RequestContext(request_id=generated, method="GET", path="/health")
    ctx.finish(200)
    assert ctx.status_code == 200
    assert ctx.duration_ms >= 0.0


def test_sliding_window_rate_limiter_enforces_quota() -> None:
    limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=10.0)
    assert limiter.allow("tenant-a", now=0.0) is True
    assert limiter.allow("tenant-a", now=1.0) is True
    assert limiter.remaining("tenant-a", now=2.0) == 0
    assert limiter.allow("tenant-a", now=3.0) is False
    # After window elapses, quota recovers.
    assert limiter.allow("tenant-a", now=11.0) is True
    limiter.reset("tenant-a")
    assert limiter.remaining("tenant-a", now=11.0) == 2

    with pytest.raises(ValueError):
        SlidingWindowRateLimiter(max_requests=0)


def test_inbox_thread_and_digest_handlers(sample_messages) -> None:
    urgent = _list_messages_impl(priority="urgent", unread_only=True, messages=sample_messages)
    assert len(urgent) == 1
    assert urgent[0]["message_id"] == "msg-102"

    thread = _get_thread_impl("thr-1", messages=sample_messages)
    assert thread is not None
    assert thread["message_count"] == 1
    assert _get_thread_impl("missing-thread", messages=sample_messages) is None

    digest = _build_digest_impl(period="weekly", messages=sample_messages)
    assert digest["period"] == "weekly"
    assert digest["total_messages"] == 3
    assert digest["urgent_count"] == 1


def test_sdk_client_uses_injected_transport() -> None:
    recorded: List[Tuple[str, str, Optional[Dict[str, Any]], Dict[str, str]]] = []

    def fake_transport(
        method: str,
        url: str,
        body: Optional[Dict[str, Any]],
        headers: Dict[str, str],
    ) -> Dict[str, Any]:
        recorded.append((method, url, body, headers))
        return {"ok": True}

    client = MailGeniusClient(
        base_url="https://api.mailgenius.example/",
        api_key="tok-123",
        transport=fake_transport,
    )
    assert client.list_inbox(priority="high", unread_only=True, limit=5) == {"ok": True}
    assert client.search("invoice", limit=3, mode="bm25") == {"ok": True}
    assert client.list_audit(limit=25) == {"ok": True}

    assert recorded[0][0] == "GET"
    assert "priority=high" in recorded[0][1]
    assert recorded[0][3]["Authorization"] == "Bearer tok-123"
    assert recorded[1][0] == "POST"
    assert recorded[1][2] == {"query": "invoice", "limit": 3, "mode": "bm25"}
    assert "limit=25" in recorded[2][1]


def test_schema_models_and_app_factory() -> None:
    audit = model_to_dict(
        AuditEventSchema(event_id="e1", actor="alice", action="login", resource="ui")
    )
    sla = model_to_dict(
        SLAStatusSchema(thread_id="thr-1", target_minutes=60, elapsed_minutes=15.0, status="ok")
    )
    digest = model_to_dict(DigestResponse(total_messages=2))
    assert audit["outcome"] == "success"
    assert sla["breached"] is False
    assert digest["period"] == "daily"
    assert create_app() is not None


def test_cli_inbox_and_search_commands(capsys) -> None:
    assert cli_main(["inbox", "--priority", "urgent"]) == 0
    items = json.loads(capsys.readouterr().out)
    assert len(items) == 1

    assert cli_main(["search", "invoice"]) == 0
    search_res = json.loads(capsys.readouterr().out)
    assert search_res["total"] >= 1
