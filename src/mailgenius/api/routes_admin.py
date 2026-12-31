"""Admin routes for triage rules, SLA status, follow-ups, and audit events."""

from __future__ import annotations

from typing import Any, Dict, List
import uuid

from .schemas import (
    AuditEventSchema,
    FollowUpSchema,
    SLAStatusSchema,
    TriageRuleSchema,
    model_to_dict,
)

try:
    from fastapi import APIRouter, HTTPException

    HAS_FASTAPI = True
except ImportError:  # pragma: no cover - optional dependency fallback
    APIRouter = None  # type: ignore[assignment,misc]
    HTTPException = RuntimeError  # type: ignore[assignment,misc]
    HAS_FASTAPI = False


_RULES: List[Dict[str, Any]] = [
    model_to_dict(
        TriageRuleSchema(
            rule_id="rule-1",
            name="Flag invoices high priority",
            condition_field="subject",
            operator="contains",
            value="invoice",
            action_label="finance",
            priority_override="high",
            enabled=True,
        )
    ),
    model_to_dict(
        TriageRuleSchema(
            rule_id="rule-2",
            name="Quarantine password phishing",
            condition_field="body",
            operator="contains",
            value="verify your password",
            action_label="quarantine",
            priority_override="urgent",
            enabled=True,
        )
    ),
]

_SLA_RECORDS: List[Dict[str, Any]] = [
    model_to_dict(
        SLAStatusSchema(
            thread_id="thr-1",
            target_minutes=120,
            elapsed_minutes=48.5,
            status="on_track",
            breached=False,
        )
    ),
    model_to_dict(
        SLAStatusSchema(
            thread_id="thr-2",
            target_minutes=30,
            elapsed_minutes=41.0,
            status="breached",
            breached=True,
        )
    ),
]

_FOLLOWUPS: List[Dict[str, Any]] = [
    model_to_dict(
        FollowUpSchema(
            followup_id="fu-1",
            thread_id="thr-1",
            subject="Confirm payment for invoice #4821",
            due_at="2027-01-02T17:00:00+00:00",
            owner="finance-ops",
            status="pending",
        )
    ),
]

_AUDIT_LOG: List[Dict[str, Any]] = [
    model_to_dict(
        AuditEventSchema(
            event_id="evt-1",
            actor="system",
            action="triage.rule_loaded",
            resource="rule-1",
            outcome="success",
            metadata={"source": "defaults"},
        )
    )
]


def _list_rules_impl() -> List[Dict[str, Any]]:
    return [dict(r) for r in _RULES]


def _create_rule_impl(rule: TriageRuleSchema) -> Dict[str, Any]:
    data = model_to_dict(rule)
    _RULES.append(data)
    _AUDIT_LOG.append(
        model_to_dict(
            AuditEventSchema(
                event_id=f"evt-{uuid.uuid4().hex[:8]}",
                actor="api",
                action="triage.rule_created",
                resource=data["rule_id"],
                outcome="success",
                metadata={"name": data["name"]},
            )
        )
    )
    return data


def _delete_rule_impl(rule_id: str) -> bool:
    for idx, rule in enumerate(_RULES):
        if rule["rule_id"] == rule_id:
            _RULES.pop(idx)
            _AUDIT_LOG.append(
                model_to_dict(
                    AuditEventSchema(
                        event_id=f"evt-{uuid.uuid4().hex[:8]}",
                        actor="api",
                        action="triage.rule_deleted",
                        resource=rule_id,
                        outcome="success",
                    )
                )
            )
            return True
    return False


def _list_sla_impl() -> List[Dict[str, Any]]:
    return [dict(item) for item in _SLA_RECORDS]


def _list_followups_impl() -> List[Dict[str, Any]]:
    return [dict(item) for item in _FOLLOWUPS]


def _list_audit_impl(limit: int = 100) -> List[Dict[str, Any]]:
    return [dict(item) for item in _AUDIT_LOG[-max(1, limit) :]]


if HAS_FASTAPI:
    router = APIRouter(tags=["admin"])

    @router.get("/rules")
    async def list_rules() -> Dict[str, Any]:
        rules = _list_rules_impl()
        return {"count": len(rules), "items": rules}

    @router.post("/rules", status_code=201)
    async def create_rule(rule: TriageRuleSchema) -> Dict[str, Any]:
        return _create_rule_impl(rule)

    @router.delete("/rules/{rule_id}")
    async def delete_rule(rule_id: str) -> Dict[str, Any]:
        if not _delete_rule_impl(rule_id):
            raise HTTPException(status_code=404, detail=f"Rule {rule_id!r} not found")
        return {"deleted": True, "rule_id": rule_id}

    @router.get("/sla")
    async def list_sla() -> Dict[str, Any]:
        items = _list_sla_impl()
        return {"count": len(items), "items": items}

    @router.get("/followups")
    async def list_followups() -> Dict[str, Any]:
        items = _list_followups_impl()
        return {"count": len(items), "items": items}

    @router.get("/audit")
    async def list_audit(limit: int = 100) -> Dict[str, Any]:
        items = _list_audit_impl(limit=limit)
        return {"count": len(items), "items": items}
else:
    router = None


__all__ = [
    "HAS_FASTAPI",
    "_create_rule_impl",
    "_delete_rule_impl",
    "_list_audit_impl",
    "_list_followups_impl",
    "_list_rules_impl",
    "_list_sla_impl",
    "router",
]
