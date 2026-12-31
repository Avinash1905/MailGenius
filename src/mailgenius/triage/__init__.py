"""Automated email triage classifiers, scorers, and detection rules."""

from __future__ import annotations

from mailgenius.triage.base import (
    BaseTriageClassifier,
    TriageClassifier,
    TriageContext,
    TriagePipeline,
    TriageResult,
)

__all__ = [
    "BaseTriageClassifier",
    "TriageClassifier",
    "TriageContext",
    "TriagePipeline",
    "TriageResult",
]
