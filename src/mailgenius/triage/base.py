"""Protocols, base classes, and pipeline runner for email triage classifiers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from mailgenius.core.models import Contact, EmailMessage, IntentLabel, PriorityLevel


def clamp_score(value: float) -> float:
    """Clamp a confidence or priority score into the closed interval ``[0.0, 1.0]``."""
    return max(0.0, min(1.0, value))


@dataclass(slots=True)
class TriageContext:
    """Optional contextual state passed alongside a message during triage."""

    sender_contact: Contact | None = None
    thread_message_count: int = 1
    recipient_addresses: frozenset[str] = field(default_factory=frozenset)
    vip_domains: frozenset[str] = field(default_factory=frozenset)
    vip_addresses: frozenset[str] = field(default_factory=frozenset)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class TriageResult:
    """Individual classifier output carrying score, label, reasons, and signals."""

    classifier: str
    score: float
    label: str = ""
    reasons: tuple[str, ...] = ()
    signals: dict[str, float] = field(default_factory=dict)
    intent: IntentLabel | None = None
    priority: PriorityLevel | None = None

    def __post_init__(self) -> None:
        self.score = clamp_score(self.score)

    def to_dict(self) -> dict[str, Any]:
        return {
            "classifier": self.classifier,
            "score": round(self.score, 4),
            "label": self.label,
            "reasons": list(self.reasons),
            "signals": {k: round(v, 4) for k, v in self.signals.items()},
            "intent": self.intent.value if self.intent is not None else None,
            "priority": self.priority.value if self.priority is not None else None,
        }


@runtime_checkable
class TriageClassifier(Protocol):
    """Structural interface implemented by all triage classifiers and scorers."""

    @property
    def name(self) -> str: ...

    def classify(
        self,
        message: EmailMessage,
        context: TriageContext | None = None,
    ) -> TriageResult: ...


class BaseTriageClassifier(ABC):
    """Abstract base class supplying standardized naming and result builders."""

    def __init__(self, name: str) -> None:
        if not name.strip():
            raise ValueError("Classifier name must be non-empty")
        self._name = name.strip()

    @property
    def name(self) -> str:
        return self._name

    @abstractmethod
    def classify(
        self,
        message: EmailMessage,
        context: TriageContext | None = None,
    ) -> TriageResult:
        """Evaluate ``message`` and return a normalized ``TriageResult``."""

    def make_result(
        self,
        score: float,
        *,
        label: str = "",
        reasons: Iterable[str] = (),
        signals: Mapping[str, float] | None = None,
        intent: IntentLabel | None = None,
        priority: PriorityLevel | None = None,
    ) -> TriageResult:
        return TriageResult(
            classifier=self.name,
            score=clamp_score(score),
            label=label,
            reasons=tuple(reasons),
            signals=dict(signals) if signals else {},
            intent=intent,
            priority=priority,
        )


class TriagePipeline:
    """Execute an ordered sequence of classifiers and collect their outputs."""

    def __init__(self, classifiers: Iterable[TriageClassifier] = ()) -> None:
        self._classifiers: list[TriageClassifier] = list(classifiers)

    def add(self, classifier: TriageClassifier) -> None:
        self._classifiers.append(classifier)

    def run(
        self,
        message: EmailMessage,
        context: TriageContext | None = None,
    ) -> dict[str, TriageResult]:
        active_ctx = context or TriageContext()
        results: dict[str, TriageResult] = {}
        for classifier in self._classifiers:
            results[classifier.name] = classifier.classify(message, active_ctx)
        return results
