"""MailGenius HTTP API package.

Optional runtime dependencies (``fastapi``, ``pydantic``, ``httpx``, ``uvicorn``)
are guarded throughout this package so core logic and tests remain importable in
minimal environments.
"""

from __future__ import annotations

from .app import HAS_FASTAPI, create_app, get_app_metadata
from .middleware import (
    DEFAULT_SECURITY_HEADERS,
    RateLimiter,
    RequestContext,
    SlidingWindowRateLimiter,
    build_security_headers,
    generate_request_id,
)

__all__ = [
    "DEFAULT_SECURITY_HEADERS",
    "HAS_FASTAPI",
    "RateLimiter",
    "RequestContext",
    "SlidingWindowRateLimiter",
    "build_security_headers",
    "create_app",
    "generate_request_id",
    "get_app_metadata",
]
