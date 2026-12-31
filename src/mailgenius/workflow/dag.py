"""DAG automation pipeline runner with cycle detection and conditional nodes."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from time import perf_counter
from typing import Any, Callable, Iterable


class NodeState(str, Enum):
    """Execution outcome for a single DAG node."""

    SUCCEEDED = "succeeded"
    SKIPPED = "skipped"
    FAILED = "failed"


class DAGCycleError(ValueError):
    """Raised when a workflow DAG contains a dependency cycle."""


@dataclass(frozen=True)
class DAGNode:
    """Single executable step within an automation pipeline."""

    node_id: str
    handler: Callable[[dict[str, Any]], Any]
    depends_on: tuple[str, ...] = ()
    condition: Callable[[dict[str, Any]], bool] | None = None
    continue_on_error: bool = False


@dataclass(frozen=True)
class NodeExecution:
    """Recorded trace for one executed DAG node."""

    node_id: str
    state: NodeState
    duration_ms: float
    output: Any = None
    error: str | None = None


@dataclass(frozen=True)
class PipelineReport:
    """Summary of a full DAG pipeline execution."""

    executions: tuple[NodeExecution, ...]
    order: tuple[str, ...]
    state: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        """Return True if no node ended in FAILED state."""
        return all(e.state != NodeState.FAILED for e in self.executions)

    def by_id(self, node_id: str) -> NodeExecution | None:
        """Look up execution trace by node_id."""
        for execution in self.executions:
            if execution.node_id == node_id:
                return execution
        return None


class DAGPipeline:
    """Validated directed acyclic graph runner for inbox automation rules."""

    def __init__(self, nodes: Iterable[DAGNode] | None = None) -> None:
        self._nodes: dict[str, DAGNode] = {}
        if nodes:
            for node in nodes:
                self.add_node(node)

    def add_node(self, node: DAGNode) -> None:
        """Register a node; duplicate node IDs raise ValueError."""
        if node.node_id in self._nodes:
            raise ValueError(f"Duplicate DAG node: {node.node_id}")
        self._nodes[node.node_id] = node

    def validate(self) -> list[str]:
        """Validate dependencies and return a deterministic topological order."""
        for node in self._nodes.values():
            for dep in node.depends_on:
                if dep not in self._nodes:
                    raise ValueError(f"Node '{node.node_id}' depends on unknown node '{dep}'")

        indegree: dict[str, int] = {nid: 0 for nid in self._nodes}
        children: dict[str, list[str]] = {nid: [] for nid in self._nodes}
        for node in self._nodes.values():
            for dep in node.depends_on:
                children[dep].append(node.node_id)
                indegree[node.node_id] += 1

        ready = deque(sorted(nid for nid, deg in indegree.items() if deg == 0))
        order: list[str] = []
        while ready:
            current = ready.popleft()
            order.append(current)
            for child in sorted(children[current]):
                indegree[child] -= 1
                if indegree[child] == 0:
                    ready.append(child)

        if len(order) != len(self._nodes):
            remaining = sorted(set(self._nodes) - set(order))
            raise DAGCycleError(f"Cycle detected involving nodes: {', '.join(remaining)}")
        return order

    def run(self, initial_state: dict[str, Any] | None = None) -> PipelineReport:
        """Execute all nodes in topological order against a shared mutable state dict."""
        order = self.validate()
        state: dict[str, Any] = dict(initial_state or {})
        outcomes: dict[str, NodeExecution] = {}
        traces: list[NodeExecution] = []

        for node_id in order:
            node = self._nodes[node_id]
            blocked_by_failure = any(
                outcomes[dep].state == NodeState.FAILED and not self._nodes[dep].continue_on_error
                for dep in node.depends_on
            )
            if blocked_by_failure:
                execution = NodeExecution(
                    node_id=node_id,
                    state=NodeState.SKIPPED,
                    duration_ms=0.0,
                    error="upstream dependency failed",
                )
                outcomes[node_id] = execution
                traces.append(execution)
                continue

            if node.condition is not None and not node.condition(state):
                execution = NodeExecution(
                    node_id=node_id,
                    state=NodeState.SKIPPED,
                    duration_ms=0.0,
                )
                outcomes[node_id] = execution
                traces.append(execution)
                continue

            started = perf_counter()
            try:
                output = node.handler(state)
            except Exception as exc:  # noqa: BLE001
                elapsed_ms = (perf_counter() - started) * 1000.0
                execution = NodeExecution(
                    node_id=node_id,
                    state=NodeState.FAILED,
                    duration_ms=round(elapsed_ms, 3),
                    error=str(exc),
                )
            else:
                elapsed_ms = (perf_counter() - started) * 1000.0
                state[f"output:{node_id}"] = output
                execution = NodeExecution(
                    node_id=node_id,
                    state=NodeState.SUCCEEDED,
                    duration_ms=round(elapsed_ms, 3),
                    output=output,
                )
            outcomes[node_id] = execution
            traces.append(execution)

        return PipelineReport(
            executions=tuple(traces),
            order=tuple(order),
            state=state,
        )
