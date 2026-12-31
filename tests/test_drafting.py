"""Tests for AI draft generation, tone control, and DLP scanning."""

from __future__ import annotations

import pytest

from mailgenius.api.routes_drafts import _generate_draft_impl, scan_dlp_warnings
from mailgenius.api.schemas import DraftRequest


@pytest.mark.parametrize(
    ("tone", "expected_opener"),
    [
        ("professional", "Hello,"),
        ("friendly", "Hi there,"),
        ("concise", "Hi,"),
        ("formal", "Dear colleague,"),
    ],
)
def test_generate_draft_respects_tone(tone: str, expected_opener: str) -> None:
    draft = _generate_draft_impl(
        DraftRequest(
            thread_id="thr-1",
            recipient="billing@acme.example",
            subject="Invoice #4821",
            context="We approved invoice #4821.",
            tone=tone,
        )
    )
    assert draft["subject"] == "Re: Invoice #4821"
    assert draft["tone"] == tone
    assert draft["body"].startswith(expected_opener)
    assert draft["dlp_warnings"] == []


def test_generate_draft_preserves_existing_re_prefix() -> None:
    draft = _generate_draft_impl(
        DraftRequest(
            thread_id="thr-1",
            recipient="alex@partner.example",
            subject="Re: Q1 sync",
            context="Tuesday works.",
        )
    )
    assert draft["subject"] == "Re: Q1 sync"


def test_generate_draft_enforces_max_words() -> None:
    draft = _generate_draft_impl(
        DraftRequest(
            thread_id="thr-1",
            recipient="alex@partner.example",
            subject="Long update",
            context=" ".join(["word"] * 50),
            max_words=10,
        )
    )
    assert draft["body"].endswith("...")
    assert len(draft["body"].split()) == 10


def test_scan_dlp_warnings_detects_sensitive_tokens() -> None:
    text = "SSN 123-45-6789 and key sk-AbCdEf1234567890"
    warnings = scan_dlp_warnings(text)
    assert "possible_ssn" in warnings
    assert "possible_api_key" in warnings
