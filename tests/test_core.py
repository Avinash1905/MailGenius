"""Core domain invariants and schema serialization tests."""

from __future__ import annotations

from mailgenius.api.schemas import (
    EmailMessageSchema,
    ThreadSummarySchema,
    model_to_dict,
)


def test_email_message_roundtrip(sample_messages) -> None:
    raw = sample_messages[0]
    msg = EmailMessageSchema(**raw)
    serialized = model_to_dict(msg)
    assert serialized["message_id"] == raw["message_id"]
    assert serialized["thread_id"] == raw["thread_id"]
    assert serialized["labels"] == ["finance", "action-required"]
    assert 0.0 <= serialized["phishing_score"] <= 1.0


def test_thread_summary_counts_unread(sample_messages) -> None:
    messages = [EmailMessageSchema(**m) for m in sample_messages[:2]]
    summary = ThreadSummarySchema(
        thread_id="thr-combined",
        subject="Combined thread",
        participants=sorted({m.sender for m in messages}),
        message_count=len(messages),
        unread_count=sum(1 for m in messages if m.unread),
        messages=messages,
    )
    data = model_to_dict(summary)
    assert data["message_count"] == 2
    assert data["unread_count"] == 2
    assert len(data["messages"]) == 2
