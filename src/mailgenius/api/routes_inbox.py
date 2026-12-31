"""Inbox, thread, and triage routes for the MailGenius API."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .schemas import (
    EmailMessageSchema,
    ThreadSummarySchema,
    TriageRequest,
    TriageResponse,
    model_to_dict,
)

try:
    from fastapi import APIRouter, HTTPException, Query

    HAS_FASTAPI = True
except ImportError:  # pragma: no cover - optional dependency fallback
    APIRouter = None  # type: ignore[assignment,misc]
    HTTPException = RuntimeError  # type: ignore[assignment,misc]
    Query = None  # type: ignore[assignment]
    HAS_FASTAPI = False


_DEFAULT_MESSAGES: List[Dict[str, Any]] = [
    {
        "message_id": "msg-101",
        "thread_id": "thr-1",
        "sender": "billing@acme.example",
        "recipients": ["ops@mailgenius.example"],
        "subject": "Invoice #4821 due Friday",
        "body": "Hi team, please review invoice #4821 due this Friday and confirm payment.",
        "received_at": "2026-12-30T09:15:00+00:00",
        "labels": ["finance", "action-required"],
        "priority": "high",
        "intent": "billing",
        "phishing_score": 0.04,
        "unread": True,
    },
    {
        "message_id": "msg-102",
        "thread_id": "thr-2",
        "sender": "alerts@security-check.invalid",
        "recipients": ["ops@mailgenius.example"],
        "subject": "URGENT: Verify your password immediately",
        "body": "Click here to reset your password now or your account will be suspended.",
        "received_at": "2026-12-30T10:02:00+00:00",
        "labels": ["quarantine"],
        "priority": "urgent",
        "intent": "security_alert",
        "phishing_score": 0.91,
        "unread": True,
    },
    {
        "message_id": "msg-103",
        "thread_id": "thr-3",
        "sender": "alex@partner.example",
        "recipients": ["ops@mailgenius.example"],
        "subject": "Q1 rollout sync",
        "body": "Can we meet Tuesday at 10am to finalize the Q1 onboarding milestones?",
        "received_at": "2026-12-30T11:30:00+00:00",
        "labels": ["scheduling"],
        "priority": "normal",
        "intent": "meeting",
        "phishing_score": 0.01,
        "unread": False,
    },
]

_PHISHING_MARKERS = (
    "verify your password",
    "account will be suspended",
    "click here",
    "wire transfer",
    "urgent action required",
    "reset your password now",
)
_URGENT_MARKERS = ("urgent", "asap", "immediately", "outage", "escalation")
_HIGH_MARKERS = ("invoice", "deadline", "contract", "due Friday", "payment")


def _list_messages_impl(
    *,
    label: Optional[str] = None,
    priority: Optional[str] = None,
    unread_only: bool = False,
    limit: int = 50,
    messages: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    source = messages if messages is not None else _DEFAULT_MESSAGES
    results: List[Dict[str, Any]] = []
    for raw in source:
        if label and label not in raw.get("labels", []):
            continue
        if priority and raw.get("priority") != priority:
            continue
        if unread_only and not raw.get("unread", False):
            continue
        results.append(model_to_dict(EmailMessageSchema(**raw)))
        if len(results) >= max(1, limit):
            break
    return results


def _get_thread_impl(
    thread_id: str,
    messages: Optional[List[Dict[str, Any]]] = None,
) -> Optional[Dict[str, Any]]:
    source = messages if messages is not None else _DEFAULT_MESSAGES
    matched = [EmailMessageSchema(**m) for m in source if m.get("thread_id") == thread_id]
    if not matched:
        return None
    participants = sorted({m.sender for m in matched} | {r for m in matched for r in m.recipients})
    latest = max(matched, key=lambda m: m.received_at)
    priority_rank = {"low": 0, "normal": 1, "high": 2, "urgent": 3}
    top_priority = max((m.priority for m in matched), key=lambda p: priority_rank.get(p, 1))
    summary = ThreadSummarySchema(
        thread_id=thread_id,
        subject=matched[0].subject,
        participants=participants,
        message_count=len(matched),
        latest_message_at=latest.received_at,
        snippet=latest.body[:120],
        priority=top_priority,
        unread_count=sum(1 for m in matched if m.unread),
        messages=matched,
    )
    return model_to_dict(summary)


def _score_triage(payload: TriageRequest) -> Dict[str, Any]:
    text = f"{payload.subject}\n{payload.body}".lower()
    reasons: List[str] = []
    labels: List[str] = []

    phishing_hits = [m for m in _PHISHING_MARKERS if m in text]
    phishing_score = min(1.0, round(0.05 + 0.3 * len(phishing_hits), 2))
    if phishing_hits:
        reasons.append(f"phishing markers detected: {', '.join(phishing_hits)}")
        labels.append("quarantine")

    if "invoice" in text or "payment" in text or "billing" in text:
        intent = "billing"
        labels.append("finance")
    elif "meet" in text or "schedule" in text or "calendar" in text:
        intent = "meeting"
        labels.append("scheduling")
    elif phishing_hits or "password" in text:
        intent = "security_alert"
    elif "bug" in text or "error" in text or "outage" in text:
        intent = "support"
        labels.append("support")
    else:
        intent = "general"

    if phishing_score >= 0.6 or any(m in text for m in _URGENT_MARKERS):
        priority = "urgent"
        reasons.append("urgent keyword or high phishing risk")
    elif any(m.lower() in text for m in _HIGH_MARKERS):
        priority = "high"
        reasons.append("high-priority business keyword matched")
    else:
        priority = "normal"

    is_suspicious = phishing_score >= 0.6
    confidence = 0.92 if (phishing_hits or intent != "general") else 0.72
    response = TriageResponse(
        message_id=payload.message_id,
        intent=intent,
        priority=priority,
        confidence=confidence,
        phishing_score=phishing_score,
        is_suspicious=is_suspicious,
        suggested_labels=sorted(set(labels)),
        reasons=reasons,
    )
    return model_to_dict(response)


if HAS_FASTAPI:
    router = APIRouter(tags=["inbox"])

    @router.get("/inbox")
    async def list_inbox(
        label: Optional[str] = Query(default=None),
        priority: Optional[str] = Query(default=None),
        unread_only: bool = Query(default=False),
        limit: int = Query(default=50, ge=1, le=200),
    ) -> Dict[str, Any]:
        items = _list_messages_impl(
            label=label, priority=priority, unread_only=unread_only, limit=limit
        )
        return {"count": len(items), "items": items}

    @router.get("/threads/{thread_id}")
    async def get_thread(thread_id: str) -> Dict[str, Any]:
        thread = _get_thread_impl(thread_id)
        if thread is None:
            raise HTTPException(status_code=404, detail=f"Thread {thread_id!r} not found")
        return thread

    @router.post("/triage")
    async def triage_message(payload: TriageRequest) -> Dict[str, Any]:
        return _score_triage(payload)
else:
    router = None


__all__ = [
    "HAS_FASTAPI",
    "_get_thread_impl",
    "_list_messages_impl",
    "_score_triage",
    "router",
]
