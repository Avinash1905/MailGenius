"""Protocol, dataclasses, and base engine for inbox workflows."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Mapping, Protocol, Sequence, runtime_checkable


class MessageDirection(str, Enum):
    """Direction of an email relative to the mailbox owner."""

    INBOUND = "inbound"
    OUTBOUND = "outbound"
    DRAFT = "draft"


class WorkflowStatus(str, Enum):
    """Execution status of a workflow step or run."""

    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    SKIPPED = "skipped"
    FAILED = "failed"


@dataclass(frozen=True)
class WorkflowMessage:
    """Normalized email message representation for workflow engines."""

    message_id: str
    thread_id: str
    sender: str
    recipients: tuple[str, ...]
    subject: str
    body: str
    timestamp: datetime
    direction: MessageDirection = MessageDirection.INBOUND
    labels: frozenset[str] = field(default_factory=frozenset)
    headers: Mapping[str, str] = field(default_factory=dict)
    cc: tuple[str, ...] = ()
    has_attachments: bool = False

    def __post_init__(self) -> None:
        if self.timestamp.tzinfo is None:
            object.__setattr__(
                self, "timestamp", self.timestamp.replace(tzinfo=timezone.utc)
            )

    @property
    def all_recipients(self) -> tuple[str, ...]:
        """Return both To and Cc recipients."""
        return self.recipients + self.cc

    def has_label(self, label: str) -> bool:
        """Return True if the message carries the given label (case-insensitive)."""
        target = label.lower()
        return any(existing.lower() == target for existing in self.labels)


@dataclass(frozen=True)
class WorkflowAction:
    """Declarative side-effect emitted by a workflow."""

    action_type: str
    target_id: str
    parameters: Mapping[str, Any] = field(default_factory=dict)
    reason: str = ""


@dataclass(frozen=True)
class WorkflowEvent:
    """Structured event logged during workflow execution."""

    workflow_name: str
    message_id: str
    status: WorkflowStatus
    occurred_at: datetime
    detail: str = ""
    metadata: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class WorkflowResult:
    """Result returned by executing a workflow against a context."""

    workflow_name: str
    status: WorkflowStatus
    actions: tuple[WorkflowAction, ...] = ()
    events: tuple[WorkflowEvent, ...] = ()
    error: str | None = None

    @property
    def ok(self) -> bool:
        """Return True if execution succeeded or was cleanly skipped."""
        return self.status in {WorkflowStatus.SUCCEEDED, WorkflowStatus.SKIPPED}


@dataclass
class WorkflowContext:
    """Mutable per-run execution context shared across workflow stages."""

    owner_email: str
    now: datetime
    messages: tuple[WorkflowMessage, ...] = ()
    state: dict[str, Any] = field(default_factory=dict)
    workspace_id: str = "default"

    def __post_init__(self) -> None:
        if self.now.tzinfo is None:
            self.now = self.now.replace(tzinfo=timezone.utc)

    def messages_for_thread(self, thread_id: str) -> list[WorkflowMessage]:
        """Return messages belonging to thread_id ordered chronologically."""
        items = [m for m in self.messages if m.thread_id == thread_id]
        items.sort(key=lambda m: m.timestamp)
        return items

    def threads(self) -> dict[str, list[WorkflowMessage]]:
        """Group all context messages by thread_id in chronological order."""
        grouped: dict[str, list[WorkflowMessage]] = {}
        for msg in self.messages:
            grouped.setdefault(msg.thread_id, []).append(msg)
        for items in grouped.values():
            items.sort(key=lambda m: m.timestamp)
        return grouped


@runtime_checkable
class WorkflowProtocol(Protocol):
    """Structural protocol implemented by all inbox workflows."""

    name: str

    def should_run(self, context: WorkflowContext) -> bool:
        """Return True if the workflow applies to the given context."""

    def execute(self, context: WorkflowContext) -> WorkflowResult:
        """Execute the workflow and return actions and events."""


class BaseWorkflow(ABC):
    """Abstract base class providing shared event and error helpers."""

    def __init__(self, name: str, *, enabled: bool = True) -> None:
        self.name = name
        self.enabled = enabled

    def should_run(self, context: WorkflowContext) -> bool:
        """Run only when enabled and at least one message is present."""
        return self.enabled and bool(context.messages)

    @abstractmethod
    def _run(self, context: WorkflowContext) -> tuple[list[WorkflowAction], list[WorkflowEvent]]:
        """Subclasses implement core workflow logic here."""

    def execute(self, context: WorkflowContext) -> WorkflowResult:
        """Safely execute the workflow and wrap outcomes in WorkflowResult."""
        if not self.should_run(context):
            return WorkflowResult(
                workflow_name=self.name,
                status=WorkflowStatus.SKIPPED,
            )
        try:
            actions, events = self._run(context)
        except Exception as exc:  # noqa: BLE001
            event = WorkflowEvent(
                workflow_name=self.name,
                message_id="*",
                status=WorkflowStatus.FAILED,
                occurred_at=context.now,
                detail=str(exc),
            )
            return WorkflowResult(
                workflow_name=self.name,
                status=WorkflowStatus.FAILED,
                events=(event,),
                error=str(exc),
            )
        return WorkflowResult(
            workflow_name=self.name,
            status=WorkflowStatus.SUCCEEDED,
            actions=tuple(actions),
            events=tuple(events),
        )


class WorkflowEngine:
    """Sequential runner for registered inbox workflows."""

    def __init__(self, workflows: Sequence[WorkflowProtocol] | None = None) -> None:
        self._workflows: list[WorkflowProtocol] = list(workflows or [])

    def register(self, workflow: WorkflowProtocol) -> None:
        """Append a workflow to the execution list."""
        self._workflows.append(workflow)

    def run_all(self, context: WorkflowContext) -> list[WorkflowResult]:
        """Run every registered workflow against context and collect results."""
        return [workflow.execute(context) for workflow in self._workflows]
