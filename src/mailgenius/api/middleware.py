"""Framework-agnostic middleware helpers for the MailGenius API."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import threading
import time
from typing import Any, Callable, Deque, Dict, Optional
import uuid

try:
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.requests import Request
    from starlette.responses import JSONResponse, Response

    HAS_STARLETTE = True
except ImportError:  # pragma: no cover - optional dependency fallback
    BaseHTTPMiddleware = object  # type: ignore[assignment,misc]
    Request = Any  # type: ignore[assignment,misc]
    JSONResponse = Any  # type: ignore[assignment,misc]
    Response = Any  # type: ignore[assignment,misc]
    HAS_STARLETTE = False


DEFAULT_SECURITY_HEADERS: Dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "X-XSS-Protection": "0",
    "Cache-Control": "no-store",
}


def generate_request_id(incoming: Optional[str] = None) -> str:
    """Return a validated incoming request ID or generate a new UUID4 hex."""
    if incoming and 1 <= len(incoming.strip()) <= 128:
        return incoming.strip()
    return f"req-{uuid.uuid4().hex}"


def build_security_headers(extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Build a copy of default HTTP security headers merged with optional overrides."""
    headers = dict(DEFAULT_SECURITY_HEADERS)
    if extra:
        headers.update(extra)
    return headers


@dataclass
class RequestContext:
    """Lightweight context record captured per HTTP request."""

    request_id: str
    method: str
    path: str
    client_id: str = "anonymous"
    started_at: float = field(default_factory=time.monotonic)
    status_code: int = 200
    duration_ms: float = 0.0

    def finish(self, status_code: int) -> "RequestContext":
        self.status_code = status_code
        self.duration_ms = round((time.monotonic() - self.started_at) * 1000.0, 3)
        return self


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter keyed by client ID."""

    def __init__(self, max_requests: int = 120, window_seconds: float = 60.0) -> None:
        if max_requests <= 0:
            raise ValueError("max_requests must be positive")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be positive")
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._buckets: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, now: Optional[float] = None) -> bool:
        """Record a request for ``key`` and return True if within the quota."""
        current = time.monotonic() if now is None else now
        cutoff = current - self.window_seconds
        with self._lock:
            bucket = self._buckets.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                return False
            bucket.append(current)
            return True

    def remaining(self, key: str, now: Optional[float] = None) -> int:
        """Return remaining requests allowed for ``key`` in the current window."""
        current = time.monotonic() if now is None else now
        cutoff = current - self.window_seconds
        with self._lock:
            bucket = self._buckets.get(key)
            if not bucket:
                return self.max_requests
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            return max(0, self.max_requests - len(bucket))

    def reset(self, key: Optional[str] = None) -> None:
        """Clear rate-limit history for a single key or all keys."""
        with self._lock:
            if key is None:
                self._buckets.clear()
            else:
                self._buckets.pop(key, None)


# Backwards-friendly alias
RateLimiter = SlidingWindowRateLimiter


def register_middleware(
    app: Any,
    *,
    rate_limiter: Optional[SlidingWindowRateLimiter] = None,
    extra_security_headers: Optional[Dict[str, str]] = None,
    audit_hook: Optional[Callable[[RequestContext], None]] = None,
) -> Any:
    """Attach request ID, timing, rate limiting, and security header middleware.

    No-op when ``starlette`` is not installed so tests and scripts can still invoke
    this safely in minimal environments.
    """
    if not HAS_STARLETTE:
        return app

    limiter = rate_limiter or SlidingWindowRateLimiter()
    sec_headers = build_security_headers(extra_security_headers)

    class MailGeniusMiddleware(BaseHTTPMiddleware):  # type: ignore[valid-type,misc]
        async def dispatch(self, request: Request, call_next: Callable[..., Any]) -> Response:
            req_id = generate_request_id(request.headers.get("X-Request-ID"))
            client_id = (
                request.headers.get("X-Tenant-ID")
                or (request.client.host if getattr(request, "client", None) else "anonymous")
            )
            ctx = RequestContext(
                request_id=req_id,
                method=request.method,
                path=request.url.path,
                client_id=client_id,
            )

            if not limiter.allow(client_id):
                ctx.finish(429)
                if audit_hook:
                    audit_hook(ctx)
                resp = JSONResponse(
                    status_code=429,
                    content={"detail": "Rate limit exceeded", "request_id": req_id},
                )
                resp.headers["X-Request-ID"] = req_id
                resp.headers["Retry-After"] = str(int(limiter.window_seconds))
                for k, v in sec_headers.items():
                    resp.headers[k] = v
                return resp

            response = await call_next(request)
            ctx.finish(response.status_code)
            response.headers["X-Request-ID"] = req_id
            response.headers["X-Process-Time-Ms"] = f"{ctx.duration_ms:.3f}"
            response.headers["X-RateLimit-Remaining"] = str(limiter.remaining(client_id))
            for k, v in sec_headers.items():
                response.headers.setdefault(k, v)
            if audit_hook:
                audit_hook(ctx)
            return response

    app.add_middleware(MailGeniusMiddleware)
    return app
