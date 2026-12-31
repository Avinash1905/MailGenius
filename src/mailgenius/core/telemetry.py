"""In-memory telemetry metrics (counters, gauges, histograms) and tracing spans."""

from __future__ import annotations

import threading
import time
import uuid
from collections import deque
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

_ACTIVE_SPAN: ContextVar[Span | None] = ContextVar("mailgenius_active_span", default=None)


def _label_key(name: str, labels: Mapping[str, str] | None) -> tuple[str, tuple[tuple[str, str], ...]]:
    if not labels:
        return (name, ())
    return (name, tuple(sorted((str(k), str(v)) for k, v in labels.items())))


@dataclass(slots=True)
class HistogramStats:
    """Summary statistics computed over recorded histogram observations."""

    count: int
    total: float
    minimum: float
    maximum: float
    mean: float
    p50: float
    p95: float
    p99: float


@dataclass(slots=True)
class Span:
    """Lightweight tracing span tracking duration, attributes, and events."""

    name: str
    trace_id: str
    span_id: str
    parent_span_id: str = ""
    start_ns: int = field(default_factory=time.perf_counter_ns)
    end_ns: int | None = None
    status: str = "ok"
    error: str = ""
    attributes: dict[str, Any] = field(default_factory=dict)
    events: list[dict[str, Any]] = field(default_factory=list)

    def set_attribute(self, key: str, value: Any) -> None:
        self.attributes[key] = value

    def add_event(self, name: str, attributes: Mapping[str, Any] | None = None) -> None:
        self.events.append(
            {
                "name": name,
                "timestamp_ns": time.perf_counter_ns(),
                "attributes": dict(attributes) if attributes else {},
            }
        )

    def finish(self, error: BaseException | None = None) -> None:
        if self.end_ns is None:
            self.end_ns = time.perf_counter_ns()
        if error is not None:
            self.status = "error"
            self.error = f"{type(error).__name__}: {error}"

    @property
    def duration_ms(self) -> float:
        end = self.end_ns if self.end_ns is not None else time.perf_counter_ns()
        return (end - self.start_ns) / 1_000_000.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "parent_span_id": self.parent_span_id,
            "duration_ms": round(self.duration_ms, 3),
            "status": self.status,
            "error": self.error,
            "attributes": dict(self.attributes),
            "events": list(self.events),
        }


class TelemetryRegistry:
    """Thread-safe collector for metrics and bounded completed span history."""

    def __init__(self, service_name: str = "mailgenius", max_spans: int = 2000) -> None:
        self.service_name = service_name
        self._lock = threading.Lock()
        self._counters: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
        self._gauges: dict[tuple[str, tuple[tuple[str, str], ...]], float] = {}
        self._histograms: dict[tuple[str, tuple[tuple[str, str], ...]], list[float]] = {}
        self._spans: deque[Span] = deque(maxlen=max_spans)

    def increment(
        self,
        name: str,
        value: float = 1.0,
        labels: Mapping[str, str] | None = None,
    ) -> float:
        key = _label_key(name, labels)
        with self._lock:
            updated = self._counters.get(key, 0.0) + value
            self._counters[key] = updated
            return updated

    def set_gauge(
        self,
        name: str,
        value: float,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        key = _label_key(name, labels)
        with self._lock:
            self._gauges[key] = value

    def observe(
        self,
        name: str,
        value: float,
        labels: Mapping[str, str] | None = None,
    ) -> None:
        key = _label_key(name, labels)
        with self._lock:
            bucket = self._histograms.setdefault(key, [])
            bucket.append(value)

    def get_counter(self, name: str, labels: Mapping[str, str] | None = None) -> float:
        key = _label_key(name, labels)
        with self._lock:
            return self._counters.get(key, 0.0)

    def get_gauge(self, name: str, labels: Mapping[str, str] | None = None) -> float | None:
        key = _label_key(name, labels)
        with self._lock:
            return self._gauges.get(key)

    def get_histogram_stats(
        self,
        name: str,
        labels: Mapping[str, str] | None = None,
    ) -> HistogramStats | None:
        key = _label_key(name, labels)
        with self._lock:
            values = list(self._histograms.get(key, ()))
        if not values:
            return None
        values.sort()
        count = len(values)
        total = sum(values)
        return HistogramStats(
            count=count,
            total=total,
            minimum=values[0],
            maximum=values[-1],
            mean=total / count,
            p50=_percentile(values, 0.50),
            p95=_percentile(values, 0.95),
            p99=_percentile(values, 0.99),
        )

    @contextmanager
    def start_span(
        self,
        name: str,
        attributes: Mapping[str, Any] | None = None,
    ) -> Iterator[Span]:
        parent = _ACTIVE_SPAN.get()
        trace_id = parent.trace_id if parent is not None else uuid.uuid4().hex
        parent_id = parent.span_id if parent is not None else ""
        span = Span(
            name=name,
            trace_id=trace_id,
            span_id=uuid.uuid4().hex[:16],
            parent_span_id=parent_id,
            attributes=dict(attributes) if attributes else {},
        )
        token = _ACTIVE_SPAN.set(span)
        try:
            yield span
        except BaseException as exc:
            span.finish(exc)
            raise
        else:
            span.finish()
        finally:
            _ACTIVE_SPAN.reset(token)
            with self._lock:
                self._spans.append(span)
            self.observe("span.duration_ms", span.duration_ms, {"span": name, "status": span.status})

    def recent_spans(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self._spans)[-limit:]
        return [span.to_dict() for span in items]

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            counters = {
                f"{n}|{dict(lbl)}" if lbl else n: v for (n, lbl), v in self._counters.items()
            }
            gauges = {f"{n}|{dict(lbl)}" if lbl else n: v for (n, lbl), v in self._gauges.items()}
            span_count = len(self._spans)
        return {
            "service": self.service_name,
            "counters": counters,
            "gauges": gauges,
            "span_count": span_count,
        }

    def reset(self) -> None:
        with self._lock:
            self._counters.clear()
            self._gauges.clear()
            self._histograms.clear()
            self._spans.clear()


def _percentile(sorted_values: list[float], fraction: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = fraction * (len(sorted_values) - 1)
    low = int(rank)
    high = min(low + 1, len(sorted_values) - 1)
    weight = rank - low
    return sorted_values[low] * (1.0 - weight) + sorted_values[high] * weight
