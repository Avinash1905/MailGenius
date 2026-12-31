"""API schemas for MailGenius with Pydantic v2 and dataclass fallbacks."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

try:
    from pydantic import BaseModel, ConfigDict, Field

    HAS_PYDANTIC = True
except ImportError:  # pragma: no cover - optional dependency fallback
    BaseModel = object  # type: ignore[assignment,misc]
    ConfigDict = dict  # type: ignore[assignment,misc]
    Field = None  # type: ignore[assignment]
    HAS_PYDANTIC = False


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def model_to_dict(obj: Any) -> Dict[str, Any]:
    """Serialize either a Pydantic model or a dataclass instance to a dict."""
    if HAS_PYDANTIC and isinstance(obj, BaseModel):
        return obj.model_dump()
    if hasattr(obj, "__dataclass_fields__"):
        return asdict(obj)
    if isinstance(obj, dict):
        return dict(obj)
    raise TypeError(f"Unsupported schema object: {type(obj)!r}")


if HAS_PYDANTIC:

    class SchemaBase(BaseModel):
        model_config = ConfigDict(extra="ignore", populate_by_name=True)

    class EmailMessageSchema(SchemaBase):
        message_id: str
        thread_id: str
        sender: str
        recipients: List[str] = Field(default_factory=list)
        subject: str
        body: str
        received_at: str = Field(default_factory=utc_now_iso)
        labels: List[str] = Field(default_factory=list)
        priority: str = "normal"
        intent: str = "general"
        phishing_score: float = 0.0
        unread: bool = True

    class ThreadSummarySchema(SchemaBase):
        thread_id: str
        subject: str
        participants: List[str] = Field(default_factory=list)
        message_count: int = 1
        latest_message_at: str = Field(default_factory=utc_now_iso)
        snippet: str = ""
        priority: str = "normal"
        unread_count: int = 0
        messages: List[EmailMessageSchema] = Field(default_factory=list)

    class TriageRequest(SchemaBase):
        message_id: str
        subject: str
        body: str
        sender: str
        headers: Dict[str, str] = Field(default_factory=dict)

    class TriageResponse(SchemaBase):
        message_id: str
        intent: str
        priority: str
        confidence: float
        phishing_score: float
        is_suspicious: bool
        suggested_labels: List[str] = Field(default_factory=list)
        reasons: List[str] = Field(default_factory=list)

    class DraftRequest(SchemaBase):
        thread_id: str
        recipient: str
        subject: str
        context: str = ""
        tone: str = "professional"
        template_id: Optional[str] = None
        max_words: int = 180

    class DraftResponse(SchemaBase):
        draft_id: str
        thread_id: str
        subject: str
        body: str
        tone: str
        dlp_warnings: List[str] = Field(default_factory=list)
        created_at: str = Field(default_factory=utc_now_iso)

    class SearchRequest(SchemaBase):
        query: str
        limit: int = 10
        mode: str = "hybrid"
        sender: Optional[str] = None
        label: Optional[str] = None

    class SearchHitSchema(SchemaBase):
        message_id: str
        thread_id: str
        subject: str
        sender: str
        snippet: str
        score: float
        matched_terms: List[str] = Field(default_factory=list)

    class SearchResponse(SchemaBase):
        query: str
        mode: str
        total: int
        hits: List[SearchHitSchema] = Field(default_factory=list)

    class DigestResponse(SchemaBase):
        generated_at: str = Field(default_factory=utc_now_iso)
        period: str = "daily"
        total_messages: int = 0
        urgent_count: int = 0
        follow_up_count: int = 0
        highlights: List[str] = Field(default_factory=list)

    class TriageRuleSchema(SchemaBase):
        rule_id: str
        name: str
        condition_field: str = "subject"
        operator: str = "contains"
        value: str
        action_label: str = "triaged"
        priority_override: Optional[str] = None
        enabled: bool = True

    class SLAStatusSchema(SchemaBase):
        thread_id: str
        target_minutes: int
        elapsed_minutes: float
        status: str
        breached: bool = False

    class AuditEventSchema(SchemaBase):
        event_id: str
        actor: str
        action: str
        resource: str
        timestamp: str = Field(default_factory=utc_now_iso)
        outcome: str = "success"
        metadata: Dict[str, Any] = Field(default_factory=dict)

    class FollowUpSchema(SchemaBase):
        followup_id: str
        thread_id: str
        subject: str
        due_at: str
        owner: str = "me"
        status: str = "pending"

else:

    @dataclass
    class EmailMessageSchema:  # type: ignore[no-redef]
        message_id: str
        thread_id: str
        sender: str
        subject: str
        body: str
        recipients: List[str] = field(default_factory=list)
        received_at: str = field(default_factory=utc_now_iso)
        labels: List[str] = field(default_factory=list)
        priority: str = "normal"
        intent: str = "general"
        phishing_score: float = 0.0
        unread: bool = True

    @dataclass
    class ThreadSummarySchema:  # type: ignore[no-redef]
        thread_id: str
        subject: str
        participants: List[str] = field(default_factory=list)
        message_count: int = 1
        latest_message_at: str = field(default_factory=utc_now_iso)
        snippet: str = ""
        priority: str = "normal"
        unread_count: int = 0
        messages: List[EmailMessageSchema] = field(default_factory=list)

    @dataclass
    class TriageRequest:  # type: ignore[no-redef]
        message_id: str
        subject: str
        body: str
        sender: str
        headers: Dict[str, str] = field(default_factory=dict)

    @dataclass
    class TriageResponse:  # type: ignore[no-redef]
        message_id: str
        intent: str
        priority: str
        confidence: float
        phishing_score: float
        is_suspicious: bool
        suggested_labels: List[str] = field(default_factory=list)
        reasons: List[str] = field(default_factory=list)

    @dataclass
    class DraftRequest:  # type: ignore[no-redef]
        thread_id: str
        recipient: str
        subject: str
        context: str = ""
        tone: str = "professional"
        template_id: Optional[str] = None
        max_words: int = 180

    @dataclass
    class DraftResponse:  # type: ignore[no-redef]
        draft_id: str
        thread_id: str
        subject: str
        body: str
        tone: str
        dlp_warnings: List[str] = field(default_factory=list)
        created_at: str = field(default_factory=utc_now_iso)

    @dataclass
    class SearchRequest:  # type: ignore[no-redef]
        query: str
        limit: int = 10
        mode: str = "hybrid"
        sender: Optional[str] = None
        label: Optional[str] = None

    @dataclass
    class SearchHitSchema:  # type: ignore[no-redef]
        message_id: str
        thread_id: str
        subject: str
        sender: str
        snippet: str
        score: float
        matched_terms: List[str] = field(default_factory=list)

    @dataclass
    class SearchResponse:  # type: ignore[no-redef]
        query: str
        mode: str
        total: int
        hits: List[SearchHitSchema] = field(default_factory=list)

    @dataclass
    class DigestResponse:  # type: ignore[no-redef]
        generated_at: str = field(default_factory=utc_now_iso)
        period: str = "daily"
        total_messages: int = 0
        urgent_count: int = 0
        follow_up_count: int = 0
        highlights: List[str] = field(default_factory=list)

    @dataclass
    class TriageRuleSchema:  # type: ignore[no-redef]
        rule_id: str
        name: str
        value: str
        condition_field: str = "subject"
        operator: str = "contains"
        action_label: str = "triaged"
        priority_override: Optional[str] = None
        enabled: bool = True

    @dataclass
    class SLAStatusSchema:  # type: ignore[no-redef]
        thread_id: str
        target_minutes: int
        elapsed_minutes: float
        status: str
        breached: bool = False

    @dataclass
    class AuditEventSchema:  # type: ignore[no-redef]
        event_id: str
        actor: str
        action: str
        resource: str
        timestamp: str = field(default_factory=utc_now_iso)
        outcome: str = "success"
        metadata: Dict[str, Any] = field(default_factory=dict)

    @dataclass
    class FollowUpSchema:  # type: ignore[no-redef]
        followup_id: str
        thread_id: str
        subject: str
        due_at: str
        owner: str = "me"
        status: str = "pending"


__all__ = [
    "HAS_PYDANTIC",
    "AuditEventSchema",
    "DigestResponse",
    "DraftRequest",
    "DraftResponse",
    "EmailMessageSchema",
    "FollowUpSchema",
    "SLAStatusSchema",
    "SearchHitSchema",
    "SearchRequest",
    "SearchResponse",
    "ThreadSummarySchema",
    "TriageRequest",
    "TriageResponse",
    "TriageRuleSchema",
    "model_to_dict",
    "utc_now_iso",
]
