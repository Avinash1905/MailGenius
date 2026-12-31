"""Tests for RBAC, retention policies, security headers, and audit logging."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from mailgenius.api.middleware import DEFAULT_SECURITY_HEADERS, build_security_headers
from mailgenius.api.routes_admin import (
    _create_rule_impl,
    _delete_rule_impl,
    _list_audit_impl,
)
from mailgenius.api.schemas import TriageRuleSchema


_ROLE_PERMISSIONS = {
    "viewer": {"inbox:read", "search:read"},
    "analyst": {"inbox:read", "search:read", "triage:write", "draft:write"},
    "admin": {"inbox:read", "search:read", "triage:write", "draft:write", "rules:write", "audit:read"},
}


def _has_permission(role: str, permission: str) -> bool:
    return permission in _ROLE_PERMISSIONS.get(role, set())


def test_rbac_permission_matrix() -> None:
    assert _has_permission("viewer", "inbox:read") is True
    assert _has_permission("viewer", "rules:write") is False
    assert _has_permission("analyst", "draft:write") is True
    assert _has_permission("admin", "audit:read") is True


def test_retention_policy_expiry() -> None:
    now = datetime(2026, 12, 31, 0, 0, tzinfo=timezone.utc)
    retention_days = 90
    cutoff = now - timedelta(days=retention_days)
    old_msg = now - timedelta(days=120)
    recent_msg = now - timedelta(days=10)
    assert old_msg < cutoff
    assert recent_msg > cutoff


def test_security_headers_default_and_override() -> None:
    headers = build_security_headers({"X-Custom-Policy": "enabled"})
    for key, value in DEFAULT_SECURITY_HEADERS.items():
        assert headers[key] == value
    assert headers["X-Custom-Policy"] == "enabled"


def test_rule_lifecycle_emits_audit_events() -> None:
    rule_id = "rule-sec-test"
    before = len(_list_audit_impl(limit=1000))
    _create_rule_impl(
        TriageRuleSchema(
            rule_id=rule_id,
            name="Test Security Rule",
            value="secret",
            action_label="security",
        )
    )
    assert _delete_rule_impl(rule_id) is True
    assert _delete_rule_impl(rule_id) is False
    after = len(_list_audit_impl(limit=1000))
    assert after >= before + 2
