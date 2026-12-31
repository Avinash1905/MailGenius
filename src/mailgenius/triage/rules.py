"""Declarative filter and auto-labeling rule engine for MailGenius triage."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import re
from typing import Any, Iterable, Mapping, Sequence


class MatchMode(str, Enum):
    """How multiple conditions within a rule are combined."""

    ALL = "all"
    ANY = "any"


class Operator(str, Enum):
    """Supported condition evaluation operators."""

    CONTAINS = "contains"
    NOT_CONTAINS = "not_contains"
    EQUALS = "equals"
    STARTS_WITH = "starts_with"
    ENDS_WITH = "ends_with"
    REGEX = "regex"
    IN = "in"
    GT = "gt"
    LT = "lt"


@dataclass(frozen=True)
class RuleCondition:
    """Single predicate evaluated against a message attribute dictionary."""

    field: str
    operator: Operator
    value: Any
    case_sensitive: bool = False

    def matches(self, message: Mapping[str, Any]) -> bool:
        actual = message.get(self.field)
        if actual is None:
            return self.operator == Operator.NOT_CONTAINS

        if self.operator in (Operator.GT, Operator.LT):
            try:
                left = float(actual)
                right = float(self.value)
            except (TypeError, ValueError):
                return False
            return left > right if self.operator == Operator.GT else left < right

        if self.operator == Operator.IN:
            candidates = self.value if isinstance(self.value, (list, tuple, set, frozenset)) else [self.value]
            if self.case_sensitive:
                return str(actual) in {str(c) for c in candidates}
            return str(actual).lower() in {str(c).lower() for c in candidates}

        actual_str = str(actual)
        target_str = str(self.value)
        if self.operator == Operator.REGEX:
            flags = 0 if self.case_sensitive else re.IGNORECASE
            return re.search(target_str, actual_str, flags) is not None

        if not self.case_sensitive:
            actual_str = actual_str.lower()
            target_str = target_str.lower()

        if self.operator == Operator.CONTAINS:
            return target_str in actual_str
        if self.operator == Operator.NOT_CONTAINS:
            return target_str not in actual_str
        if self.operator == Operator.EQUALS:
            return actual_str == target_str
        if self.operator == Operator.STARTS_WITH:
            return actual_str.startswith(target_str)
        if self.operator == Operator.ENDS_WITH:
            return actual_str.endswith(target_str)
        return False


@dataclass(frozen=True)
class RuleAction:
    """Declarative action applied when a rule matches."""

    kind: str
    value: Any = None


@dataclass(frozen=True)
class FilterRule:
    """Priority-ordered email triage rule."""

    rule_id: str
    name: str
    conditions: tuple[RuleCondition, ...]
    actions: tuple[RuleAction, ...]
    mode: MatchMode = MatchMode.ALL
    priority: int = 100
    enabled: bool = True
    stop_processing: bool = False

    def matches(self, message: Mapping[str, Any]) -> bool:
        if not self.enabled or not self.conditions:
            return False
        results = (cond.matches(message) for cond in self.conditions)
        return all(results) if self.mode == MatchMode.ALL else any(results)


@dataclass(frozen=True)
class RuleEvaluationResult:
    """Aggregated outcome of running all rules against a single message."""

    matched_rule_ids: tuple[str, ...]
    labels_to_add: tuple[str, ...]
    labels_to_remove: tuple[str, ...]
    target_folder: str | None = None
    mark_read: bool = False
    star: bool = False
    priority_override: str | None = None
    applied_actions: tuple[RuleAction, ...] = ()


class RuleEngine:
    """Evaluates declarative filter rules in ascending priority order."""

    def __init__(self, rules: Iterable[FilterRule] = ()) -> None:
        self._rules: list[FilterRule] = []
        for rule in rules:
            self.add_rule(rule)

    def add_rule(self, rule: FilterRule) -> None:
        self._rules = [r for r in self._rules if r.rule_id != rule.rule_id]
        self._rules.append(rule)
        self._rules.sort(key=lambda r: (r.priority, r.rule_id))

    def remove_rule(self, rule_id: str) -> bool:
        before = len(self._rules)
        self._rules = [r for r in self._rules if r.rule_id != rule_id]
        return len(self._rules) < before

    @property
    def rules(self) -> tuple[FilterRule, ...]:
        return tuple(self._rules)

    @classmethod
    def from_dicts(cls, specs: Sequence[Mapping[str, Any]]) -> "RuleEngine":
        """Build a RuleEngine from JSON-compatible rule dictionaries."""
        parsed_rules: list[FilterRule] = []
        for spec in specs:
            conditions = tuple(
                RuleCondition(
                    field=str(c["field"]),
                    operator=Operator(str(c["operator"]).lower()),
                    value=c.get("value"),
                    case_sensitive=bool(c.get("case_sensitive", False)),
                )
                for c in spec.get("conditions", ())
            )
            actions = tuple(
                RuleAction(kind=str(a["kind"]).lower(), value=a.get("value"))
                for a in spec.get("actions", ())
            )
            parsed_rules.append(
                FilterRule(
                    rule_id=str(spec["rule_id"]),
                    name=str(spec.get("name", spec["rule_id"])),
                    conditions=conditions,
                    actions=actions,
                    mode=MatchMode(str(spec.get("mode", "all")).lower()),
                    priority=int(spec.get("priority", 100)),
                    enabled=bool(spec.get("enabled", True)),
                    stop_processing=bool(spec.get("stop_processing", False)),
                )
            )
        return cls(parsed_rules)

    def evaluate(self, message: Mapping[str, Any]) -> RuleEvaluationResult:
        """Apply enabled rules to a message mapping and return merged actions."""
        matched: list[str] = []
        add_labels: list[str] = []
        remove_labels: list[str] = []
        applied: list[RuleAction] = []
        target_folder: str | None = None
        mark_read = False
        star = False
        priority_override: str | None = None

        for rule in self._rules:
            if not rule.matches(message):
                continue
            matched.append(rule.rule_id)
            for action in rule.actions:
                applied.append(action)
                if action.kind == "add_label" and action.value:
                    label = str(action.value)
                    if label not in add_labels:
                        add_labels.append(label)
                elif action.kind == "remove_label" and action.value:
                    label = str(action.value)
                    if label not in remove_labels:
                        remove_labels.append(label)
                elif action.kind == "move_folder" and action.value and target_folder is None:
                    target_folder = str(action.value)
                elif action.kind == "mark_read":
                    mark_read = True
                elif action.kind == "star":
                    star = True
                elif action.kind == "set_priority" and action.value:
                    priority_override = str(action.value)
            if rule.stop_processing:
                break

        filtered_add = tuple(lbl for lbl in add_labels if lbl not in remove_labels)
        return RuleEvaluationResult(
            matched_rule_ids=tuple(matched),
            labels_to_add=filtered_add,
            labels_to_remove=tuple(remove_labels),
            target_folder=target_folder,
            mark_read=mark_read,
            star=star,
            priority_override=priority_override,
            applied_actions=tuple(applied),
        )
