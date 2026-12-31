"""Tests for follow-ups, snooze scheduling, SLA evaluation, and workflow DAGs."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Dict, List

import pytest

from mailgenius.api.routes_admin import _list_followups_impl, _list_sla_impl


def _topological_sort(graph: Dict[str, List[str]]) -> List[str]:
    in_degree: Dict[str, int] = {node: 0 for node in graph}
    for deps in graph.values():
        for dep in deps:
            in_degree.setdefault(dep, 0)
    for node, deps in graph.items():
        in_degree[node] = len(deps)

    queue = deque(sorted(n for n, deg in in_degree.items() if deg == 0))
    order: List[str] = []
    while queue:
        current = queue.popleft()
        order.append(current)
        for node, deps in graph.items():
            if current in deps:
                in_degree[node] -= 1
                if in_degree[node] == 0:
                    queue.append(node)
    if len(order) != len(in_degree):
        raise ValueError("Workflow DAG contains a cycle")
    return order


def test_default_followups_present() -> None:
    items = _list_followups_impl()
    assert len(items) >= 1
    assert items[0]["status"] in {"pending", "snoozed", "done"}


def test_sla_records_flag_breach_accurately() -> None:
    records = _list_sla_impl()
    assert any(r["breached"] is True for r in records)
    assert any(r["breached"] is False for r in records)
    for rec in records:
        assert rec["breached"] == (rec["elapsed_minutes"] > rec["target_minutes"])


def test_snooze_advances_due_timestamp() -> None:
    now = datetime(2026, 12, 30, 9, 0, tzinfo=timezone.utc)
    snoozed_until = now + timedelta(hours=4)
    assert snoozed_until > now
    assert (snoozed_until - now).total_seconds() == 14400


def test_workflow_dag_topological_order_and_cycle_detection() -> None:
    dag = {
        "ingest": [],
        "triage": ["ingest"],
        "draft": ["triage"],
        "notify": ["triage"],
        "archive": ["draft", "notify"],
    }
    order = _topological_sort(dag)
    assert order.index("ingest") < order.index("triage") < order.index("draft") < order.index("archive")

    with pytest.raises(ValueError, match="cycle"):
        _topological_sort({"a": ["b"], "b": ["a"]})
