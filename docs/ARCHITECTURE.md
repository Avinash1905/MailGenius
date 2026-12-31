# MailGenius Architecture

MailGenius is an AI-assisted email triage, drafting, workflow automation, and semantic search platform structured as a modular Python backend paired with a React + TypeScript web client.

## High-Level Data Flow

```text
  [EML / IMAP / Webhook]
            |
            v
  +----------------------+     +-----------------------+
  | Ingestion & Threading| --> | Triage & Phishing     |
  | (parse, quote strip) |     | (intent, priority)    |
  +----------------------+     +-----------------------+
            |                             |
            v                             v
  +----------------------+     +-----------------------+
  | Hybrid Search Index  |     | Workflow & SLA Engine |
  | (BM25 + Vectors)     |     | (rules, follow-ups)   |
  +----------------------+     +-----------------------+
            \                             /
             v                           v
          +----------------------------------+
          |  FastAPI Layer + Guarded Fallbacks|
          |  (middleware, schemas, SDK, CLI) |
          +----------------------------------+
                          |
                          v
          +----------------------------------+
          |   React / TypeScript Frontend    |
          +----------------------------------+
```

## Module Boundaries

- **Ingestion**: Parses RFC 5322 EML payloads, threads related messages via `In-Reply-To`/`References`, and strips quoted history for clean downstream indexing.
- **Triage**: Scores intent, urgency, and phishing risk; emits label recommendations and quarantine signals.
- **Drafting**: Generates tone-aware replies (professional, friendly, concise, formal) with length caps and outgoing DLP pattern scanning.
- **Workflow**: Tracks follow-ups, snooze timers, SLA breach windows, and DAG-ordered rule automations.
- **Search**: Supports lexical BM25 matching, cosine vector similarity, and hybrid score fusion with sender/label filters.
- **API (`src/mailgenius/api`)**:
  - `app.py`: App factory (`create_app`) with CORS, rate limiting, and guarded FastAPI/uvicorn imports.
  - `middleware.py`: Request ID propagation, latency headers, security headers, and `SlidingWindowRateLimiter`.
  - `schemas.py`: Pydantic v2 request/response models with automatic stdlib dataclass fallbacks.
  - `routes_inbox.py`: Inbox listing, thread summaries, and triage endpoints.
  - `routes_drafts.py`: Draft generation, search, and daily/weekly digests.
  - `routes_admin.py`: Triage rules CRUD, SLA tracking, follow-ups, and audit events.
  - `client.py`: Synchronous Python SDK (`MailGeniusClient`) supporting `httpx` or stdlib `urllib`.
- **Frontend (`frontend/`)**: Accessible React components backed by a typed fetch client (`src/api.ts`).

## Optional Dependency Strategy

Optional runtime packages (`fastapi`, `pydantic`, `httpx`, `uvicorn`, `starlette`) are guarded with `try`/`except ImportError`. Every service handler has a pure-Python implementation (`_*_impl`) so the CLI, SDK, and unit test suite work identically in minimal environments.
