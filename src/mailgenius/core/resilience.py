"""Retry policies, exponential backoff with jitter, and circuit breaker."""

from __future__ import annotations

import functools
import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Any, ParamSpec, TypeVar

from mailgenius.core.exceptions import CircuitOpenError, RetryExhaustedError

P = ParamSpec("P")
R = TypeVar("R")


class CircuitState(str, Enum):
    """Lifecycle states of a circuit breaker."""

    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Configuration controlling retry attempts and backoff delay."""

    max_attempts: int = 3
    base_delay_seconds: float = 0.25
    max_delay_seconds: float = 10.0
    backoff_multiplier: float = 2.0
    jitter_ratio: float = 0.2
    retryable_exceptions: tuple[type[BaseException], ...] = (OSError, TimeoutError, ConnectionError)

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if self.base_delay_seconds < 0:
            raise ValueError("base_delay_seconds must be >= 0")
        if self.max_delay_seconds < self.base_delay_seconds:
            raise ValueError("max_delay_seconds must be >= base_delay_seconds")
        if self.backoff_multiplier < 1.0:
            raise ValueError("backoff_multiplier must be >= 1.0")
        if not 0.0 <= self.jitter_ratio <= 1.0:
            raise ValueError("jitter_ratio must be in [0.0, 1.0]")

    def compute_delay(self, attempt: int, *, rng: random.Random | None = None) -> float:
        """Compute delay before the next retry after failed ``attempt`` (1-indexed)."""
        exp = self.base_delay_seconds * (self.backoff_multiplier ** max(0, attempt - 1))
        capped = min(exp, self.max_delay_seconds)
        if self.jitter_ratio == 0.0 or capped == 0.0:
            return capped
        generator = rng if rng is not None else random
        spread = capped * self.jitter_ratio
        return max(0.0, capped + generator.uniform(-spread, spread))


def execute_with_retry(
    func: Callable[[], R],
    policy: RetryPolicy | None = None,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
    on_retry: Callable[[int, BaseException, float], None] | None = None,
    rng: random.Random | None = None,
) -> R:
    """Invoke ``func`` repeatedly according to ``policy`` until success or exhaustion."""
    active = policy or RetryPolicy()
    last_error: BaseException | None = None
    for attempt in range(1, active.max_attempts + 1):
        try:
            return func()
        except active.retryable_exceptions as exc:
            last_error = exc
            if attempt >= active.max_attempts:
                break
            delay = active.compute_delay(attempt, rng=rng)
            if on_retry is not None:
                on_retry(attempt, exc, delay)
            if delay > 0:
                sleep_fn(delay)
    raise RetryExhaustedError(
        f"Operation failed after {active.max_attempts} attempt(s)",
        context={"attempts": active.max_attempts},
        cause=last_error,
    )


def retry(
    policy: RetryPolicy | None = None,
    *,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Decorator wrapping a callable with ``execute_with_retry``."""

    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        @functools.wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            return execute_with_retry(lambda: func(*args, **kwargs), policy, sleep_fn=sleep_fn)

        return wrapper

    return decorator


class CircuitBreaker:
    """Thread-safe circuit breaker guarding flaky external dependencies."""

    def __init__(
        self,
        name: str,
        *,
        failure_threshold: int = 5,
        recovery_timeout_seconds: float = 30.0,
        half_open_max_calls: int = 1,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if failure_threshold < 1:
            raise ValueError("failure_threshold must be >= 1")
        if recovery_timeout_seconds <= 0:
            raise ValueError("recovery_timeout_seconds must be positive")
        if half_open_max_calls < 1:
            raise ValueError("half_open_max_calls must be >= 1")

        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout_seconds = recovery_timeout_seconds
        self.half_open_max_calls = half_open_max_calls
        self._clock = clock
        self._lock = threading.Lock()
        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._half_open_calls = 0
        self._opened_at = 0.0

    @property
    def state(self) -> CircuitState:
        with self._lock:
            self._maybe_transition_to_half_open()
            return self._state

    def _maybe_transition_to_half_open(self) -> None:
        if self._state is CircuitState.OPEN:
            elapsed = self._clock() - self._opened_at
            if elapsed >= self.recovery_timeout_seconds:
                self._state = CircuitState.HALF_OPEN
                self._half_open_calls = 0

    def allow_request(self) -> bool:
        with self._lock:
            self._maybe_transition_to_half_open()
            if self._state is CircuitState.CLOSED:
                return True
            if self._state is CircuitState.HALF_OPEN:
                if self._half_open_calls < self.half_open_max_calls:
                    self._half_open_calls += 1
                    return True
                return False
            return False

    def record_success(self) -> None:
        with self._lock:
            self._failure_count = 0
            self._half_open_calls = 0
            self._state = CircuitState.CLOSED

    def record_failure(self) -> None:
        with self._lock:
            self._failure_count += 1
            if self._state is CircuitState.HALF_OPEN or self._failure_count >= self.failure_threshold:
                self._state = CircuitState.OPEN
                self._opened_at = self._clock()

    def call(self, func: Callable[..., R], *args: Any, **kwargs: Any) -> R:
        if not self.allow_request():
            raise CircuitOpenError(
                f"Circuit breaker {self.name!r} is open",
                context={"breaker": self.name, "state": self._state.value},
            )
        try:
            result = func(*args, **kwargs)
        except BaseException:
            self.record_failure()
            raise
        self.record_success()
        return result

    def reset(self) -> None:
        with self._lock:
            self._state = CircuitState.CLOSED
            self._failure_count = 0
            self._half_open_calls = 0
            self._opened_at = 0.0
