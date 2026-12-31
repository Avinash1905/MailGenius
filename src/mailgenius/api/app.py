"""FastAPI application factory for MailGenius with graceful import fallback."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .middleware import SlidingWindowRateLimiter, register_middleware

try:
    from fastapi import FastAPI
    from fastapi.middleware.cors import CORSMiddleware

    HAS_FASTAPI = True
except ImportError:  # pragma: no cover - optional dependency fallback
    FastAPI = None  # type: ignore[assignment,misc]
    CORSMiddleware = None  # type: ignore[assignment,misc]
    HAS_FASTAPI = False


APP_TITLE = "MailGenius API"
APP_VERSION = "0.1.0"
APP_DESCRIPTION = "AI-assisted email triage, drafting, workflow, and semantic search API."


@dataclass
class FallbackRoute:
    """Route descriptor stored when running without FastAPI."""

    method: str
    path: str
    name: str


@dataclass
class FallbackApp:
    """Minimal application container returned when FastAPI is unavailable."""

    title: str = APP_TITLE
    version: str = APP_VERSION
    description: str = APP_DESCRIPTION
    routes: List[FallbackRoute] = field(default_factory=list)
    state: Dict[str, Any] = field(default_factory=dict)

    def health(self) -> Dict[str, Any]:
        return {
            "status": "ok",
            "service": "mailgenius",
            "version": self.version,
            "fastapi": False,
        }


def get_app_metadata() -> Dict[str, Any]:
    """Return canonical service metadata for health checks and OpenAPI docs."""
    return {
        "title": APP_TITLE,
        "version": APP_VERSION,
        "description": APP_DESCRIPTION,
        "has_fastapi": HAS_FASTAPI,
    }


def _try_include_router(app: Any, module_path: str, prefix: str = "/api/v1") -> None:
    try:
        mod = __import__(module_path, fromlist=["router"])
        router = getattr(mod, "router", None)
        if router is not None:
            app.include_router(router, prefix=prefix)
    except ImportError:
        pass


def create_app(
    *,
    cors_origins: Optional[List[str]] = None,
    rate_limit_requests: int = 120,
    rate_limit_window_seconds: float = 60.0,
    enable_docs: bool = True,
) -> Any:
    """Create and configure the MailGenius FastAPI application.

    Returns a ``FallbackApp`` instance when ``fastapi`` is not installed so
    callers and unit tests can still inspect app metadata and configuration.
    """
    limiter = SlidingWindowRateLimiter(
        max_requests=rate_limit_requests,
        window_seconds=rate_limit_window_seconds,
    )

    if not HAS_FASTAPI:
        fallback = FallbackApp()
        fallback.state["rate_limiter"] = limiter
        fallback.state["cors_origins"] = list(cors_origins or ["http://localhost:5173"])
        fallback.routes.extend(
            [
                FallbackRoute("GET", "/health", "health"),
                FallbackRoute("GET", "/api/v1/inbox", "list_inbox"),
                FallbackRoute("POST", "/api/v1/triage", "triage_message"),
                FallbackRoute("POST", "/api/v1/drafts", "generate_draft"),
                FallbackRoute("POST", "/api/v1/search", "search_messages"),
                FallbackRoute("GET", "/api/v1/audit", "list_audit_events"),
            ]
        )
        return fallback

    app = FastAPI(
        title=APP_TITLE,
        version=APP_VERSION,
        description=APP_DESCRIPTION,
        docs_url="/docs" if enable_docs else None,
        redoc_url="/redoc" if enable_docs else None,
    )
    app.state.rate_limiter = limiter

    origins = cors_origins or ["http://localhost:5173", "http://localhost:3000"]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_middleware(app, rate_limiter=limiter)

    @app.get("/health", tags=["system"])
    async def health() -> Dict[str, Any]:
        return {
            "status": "ok",
            "service": "mailgenius",
            "version": APP_VERSION,
            "fastapi": True,
        }

    for mod_name in (
        "mailgenius.api.routes_inbox",
        "mailgenius.api.routes_drafts",
        "mailgenius.api.routes_admin",
    ):
        _try_include_router(app, mod_name)

    return app


def run_server(host: str = "0.0.0.0", port: int = 8000, reload: bool = False) -> None:
    """Launch the MailGenius API with uvicorn if installed."""
    try:
        import uvicorn
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise RuntimeError(
            "uvicorn is required to start the HTTP server. Install with `pip install uvicorn`."
        ) from exc

    uvicorn.run(create_app(), host=host, port=port, reload=reload)
