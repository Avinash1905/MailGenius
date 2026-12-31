# MailGenius API Guide

Base path for versioned routes: `/api/v1`. Health probe is served at `/health`.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Service liveness/readiness probe |
| `GET` | `/api/v1/inbox` | List messages (`label`, `priority`, `unread_only`, `limit`) |
| `GET` | `/api/v1/threads/{thread_id}` | Fetch thread summary and ordered messages |
| `POST` | `/api/v1/triage` | Classify intent, priority, and phishing risk |
| `POST` | `/api/v1/drafts` | Generate tone-aware reply draft with DLP warnings |
| `POST` | `/api/v1/search` | Search messages (`bm25`, `vector`, or `hybrid`) |
| `GET` | `/api/v1/digest` | Generate daily/weekly inbox digest |
| `GET` | `/api/v1/rules` | List configured triage rules |
| `POST` | `/api/v1/rules` | Create a new triage rule |
| `DELETE` | `/api/v1/rules/{rule_id}` | Delete a triage rule |
| `GET` | `/api/v1/sla` | List SLA compliance records |
| `GET` | `/api/v1/followups` | List active follow-ups |
| `GET` | `/api/v1/audit` | Query immutable audit events (`limit`) |

## Middleware Headers

Every response includes:

- `X-Request-ID`: Echoed from request or generated (`req-<uuid>`).
- `X-Process-Time-Ms`: Server-side request duration.
- `X-RateLimit-Remaining`: Remaining quota in the active sliding window.
- Standard security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Cache-Control: no-store`).

Rate-limited requests receive HTTP `429` with a `Retry-After` header.

## Python SDK

```python
from mailgenius.api.client import MailGeniusClient

client = MailGeniusClient(base_url="http://localhost:8000", api_key="your-token")
inbox = client.list_inbox(priority="urgent", unread_only=True)
draft = client.generate_draft(
    thread_id="thr-1",
    recipient="billing@acme.example",
    subject="Invoice #4821",
    context="Approved for Friday payment.",
    tone="concise",
)
```

## CLI

```bash
PYTHONPATH=src python -m mailgenius.cli info
PYTHONPATH=src python -m mailgenius.cli inbox --priority urgent
PYTHONPATH=src python -m mailgenius.cli search invoice
PYTHONPATH=src python -m mailgenius.cli digest --period daily
PYTHONPATH=src python -m mailgenius.cli serve --host 0.0.0.0 --port 8000
```
