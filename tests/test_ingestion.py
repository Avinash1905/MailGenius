"""Tests for EML parsing, conversation threading, and quote stripping."""

from __future__ import annotations

from email import message_from_string
from email.policy import default as default_policy
import re
from typing import Dict, List


def _strip_quoted_reply(body: str) -> str:
    lines: List[str] = []
    for line in body.splitlines():
        if re.match(r"^On .+ wrote:\s*$", line.strip()):
            break
        if line.lstrip().startswith(">"):
            continue
        lines.append(line)
    return "\n".join(lines).strip()


def _group_by_thread(messages: List[Dict[str, str]]) -> Dict[str, List[str]]:
    id_to_thread: Dict[str, str] = {}
    groups: Dict[str, List[str]] = {}
    for msg in messages:
        msg_id = msg["message_id"]
        parent = msg.get("in_reply_to")
        root = id_to_thread.get(parent, parent) if parent else msg_id
        id_to_thread[msg_id] = root
        groups.setdefault(root, []).append(msg_id)
    return groups


def test_parse_eml_headers_and_body(sample_eml: str) -> None:
    parsed = message_from_string(sample_eml, policy=default_policy)
    assert parsed["Message-ID"] == "<msg-1@example.com>"
    assert "billing@acme.example" in parsed["From"]
    assert parsed["Subject"] == "Invoice #4821 due Friday"
    body = parsed.get_content()
    assert "invoice #4821" in body.lower()


def test_strip_quoted_reply(sample_eml: str) -> None:
    parsed = message_from_string(sample_eml, policy=default_policy)
    cleaned = _strip_quoted_reply(parsed.get_content())
    assert "Please review invoice #4821 due Friday." in cleaned
    assert "Can you resend the invoice?" not in cleaned


def test_thread_grouping_via_in_reply_to() -> None:
    msgs = [
        {"message_id": "m1"},
        {"message_id": "m2", "in_reply_to": "m1"},
        {"message_id": "m3", "in_reply_to": "m2"},
        {"message_id": "m4"},
    ]
    groups = _group_by_thread(msgs)
    assert groups == {"m1": ["m1", "m2", "m3"], "m4": ["m4"]}
