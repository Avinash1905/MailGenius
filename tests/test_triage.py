"""Tests for triage intent, priority, and phishing scoring."""

from __future__ import annotations

from mailgenius.api.routes_inbox import _score_triage
from mailgenius.api.schemas import TriageRequest


def test_triage_detects_billing_high_priority() -> None:
    result = _score_triage(
        TriageRequest(
            message_id="m-bill",
            sender="billing@acme.example",
            subject="Invoice #4821 due Friday",
            body="Please confirm payment for invoice #4821.",
        )
    )
    assert result["intent"] == "billing"
    assert result["priority"] == "high"
    assert result["is_suspicious"] is False
    assert "finance" in result["suggested_labels"]


def test_triage_flags_phishing_as_urgent_and_suspicious() -> None:
    result = _score_triage(
        TriageRequest(
            message_id="m-phish",
            sender="fake@attacker.invalid",
            subject="URGENT: Verify your password immediately",
            body="Click here to reset your password now or your account will be suspended.",
        )
    )
    assert result["is_suspicious"] is True
    assert result["priority"] == "urgent"
    assert result["phishing_score"] >= 0.6
    assert "quarantine" in result["suggested_labels"]


def test_triage_classifies_meeting_request() -> None:
    result = _score_triage(
        TriageRequest(
            message_id="m-meet",
            sender="alex@partner.example",
            subject="Schedule Q1 sync",
            body="Can we meet Tuesday afternoon?",
        )
    )
    assert result["intent"] == "meeting"
    assert result["priority"] == "normal"
    assert "scheduling" in result["suggested_labels"]
