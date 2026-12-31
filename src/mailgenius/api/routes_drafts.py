"""Drafting, search, and digest routes for the MailGenius API."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional
import uuid

from .routes_inbox import _DEFAULT_MESSAGES
from .schemas import (
    DigestResponse,
    DraftRequest,
    DraftResponse,
    SearchHitSchema,
    SearchRequest,
    SearchResponse,
    model_to_dict,
)

try:
    from fastapi import APIRouter, Query

    HAS_FASTAPI = True
except ImportError:  # pragma: no cover - optional dependency fallback
    APIRouter = None  # type: ignore[assignment,misc]
    Query = None  # type: ignore[assignment]
    HAS_FASTAPI = False


_TONE_OPENERS = {
    "professional": "Hello,",
    "friendly": "Hi there,",
    "concise": "Hi,",
    "formal": "Dear colleague,",
}

_TONE_CLOSINGS = {
    "professional": "Best regards,\nMailGenius Assistant",
    "friendly": "Cheers,\nMailGenius Assistant",
    "concise": "Thanks,\nMailGenius",
    "formal": "Sincerely,\nMailGenius Assistant",
}

_DLP_PATTERNS = {
    "possible_ssn": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "possible_api_key": re.compile(r"\bsk-[A-Za-z0-9]{12,}\b"),
    "possible_card_number": re.compile(r"\b(?:\d[ -]*?){13,16}\b"),
}


def scan_dlp_warnings(text: str) -> List[str]:
    """Detect sensitive patterns in outgoing draft content."""
    warnings: List[str] = []
    for name, pattern in _DLP_PATTERNS.items():
        if pattern.search(text):
            warnings.append(name)
    return warnings


def _generate_draft_impl(payload: DraftRequest) -> Dict[str, Any]:
    tone = payload.tone if payload.tone in _TONE_OPENERS else "professional"
    opener = _TONE_OPENERS[tone]
    closing = _TONE_CLOSINGS[tone]
    context_line = (
        payload.context.strip()
        if payload.context.strip()
        else f"Thank you for reaching out regarding {payload.subject}."
    )
    body = f"{opener}\n\n{context_line}\n\nPlease let me know if you have any questions.\n\n{closing}"
    words = body.split()
    if payload.max_words > 0 and len(words) > payload.max_words:
        body = " ".join(words[: payload.max_words]) + "..."

    subject = payload.subject if payload.subject.lower().startswith("re:") else f"Re: {payload.subject}"
    warnings = scan_dlp_warnings(body)
    draft = DraftResponse(
        draft_id=f"drf-{uuid.uuid4().hex[:8]}",
        thread_id=payload.thread_id,
        subject=subject,
        body=body,
        tone=tone,
        dlp_warnings=warnings,
    )
    return model_to_dict(draft)


def _search_messages_impl(
    payload: SearchRequest,
    messages: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    source = messages if messages is not None else _DEFAULT_MESSAGES
    terms = [t for t in re.findall(r"[a-z0-9]+", payload.query.lower()) if t]
    hits: List[SearchHitSchema] = []

    for msg in source:
        if payload.sender and payload.sender.lower() not in msg.get("sender", "").lower():
            continue
        if payload.label and payload.label not in msg.get("labels", []):
            continue
        haystack = f"{msg.get('subject', '')} {msg.get('body', '')} {msg.get('sender', '')}".lower()
        matched = [t for t in terms if t in haystack]
        if terms and not matched:
            continue
        score = round(len(matched) / max(1, len(terms)), 4) if terms else 1.0
        hits.append(
            SearchHitSchema(
                message_id=msg["message_id"],
                thread_id=msg["thread_id"],
                subject=msg["subject"],
                sender=msg["sender"],
                snippet=msg["body"][:120],
                score=score,
                matched_terms=matched,
            )
        )

    hits.sort(key=lambda h: h.score, reverse=True)
    limited = hits[: max(1, payload.limit)]
    return model_to_dict(
        SearchResponse(
            query=payload.query,
            mode=payload.mode,
            total=len(hits),
            hits=limited,
        )
    )


def _build_digest_impl(
    period: str = "daily",
    messages: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    source = messages if messages is not None else _DEFAULT_MESSAGES
    urgent_count = sum(1 for m in source if m.get("priority") == "urgent")
    follow_up_count = sum(1 for m in source if "action-required" in m.get("labels", []))
    highlights = [
        f"[{m.get('priority', 'normal').upper()}] {m.get('subject', '')} ({m.get('sender', '')})"
        for m in source[:5]
    ]
    return model_to_dict(
        DigestResponse(
            period=period,
            total_messages=len(source),
            urgent_count=urgent_count,
            follow_up_count=follow_up_count,
            highlights=highlights,
        )
    )


if HAS_FASTAPI:
    router = APIRouter(tags=["drafts", "search"])

    @router.post("/drafts")
    async def generate_draft(payload: DraftRequest) -> Dict[str, Any]:
        return _generate_draft_impl(payload)

    @router.post("/search")
    async def search_messages(payload: SearchRequest) -> Dict[str, Any]:
        return _search_messages_impl(payload)

    @router.get("/digest")
    async def get_digest(period: str = Query(default="daily")) -> Dict[str, Any]:
        return _build_digest_impl(period=period)
else:
    router = None


__all__ = [
    "HAS_FASTAPI",
    "_build_digest_impl",
    "_generate_draft_impl",
    "_search_messages_impl",
    "router",
    "scan_dlp_warnings",
]
