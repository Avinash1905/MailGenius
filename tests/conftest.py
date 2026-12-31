"""Shared pytest fixtures for the MailGenius test suite."""

from __future__ import annotations

import pathlib
import sys
from typing import Any, Dict, List

import pytest

SRC_DIR = pathlib.Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


@pytest.fixture
def sample_eml() -> str:
    return (
        "Message-ID: <msg-1@example.com>\r\n"
        "From: Billing <billing@acme.example>\r\n"
        "To: Ops <ops@mailgenius.example>\r\n"
        "Subject: Invoice #4821 due Friday\r\n"
        "Date: Wed, 30 Dec 2026 09:15:00 +0000\r\n"
        "Content-Type: text/plain; charset=utf-8\r\n"
        "\r\n"
        "Hi team,\r\n"
        "Please review invoice #4821 due Friday.\r\n"
        "\r\n"
        "On Tue, 29 Dec 2026, Ops wrote:\r\n"
        "> Can you resend the invoice?\r\n"
    )


@pytest.fixture
def sample_messages() -> List[Dict[str, Any]]:
    return [
        {
            "message_id": "msg-101",
            "thread_id": "thr-1",
            "sender": "billing@acme.example",
            "recipients": ["ops@mailgenius.example"],
            "subject": "Invoice #4821 due Friday",
            "body": "Please review invoice #4821 due Friday and confirm payment.",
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
