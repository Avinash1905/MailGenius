# MailGenius

An AI email productivity platform featuring MIME/EML/IMAP/thread ingestion, smart triage & priority scoring, intent/category classification, reply drafting & tone control, follow-up/SLA reminders, phishing/PII checks, semantic inbox search, FastAPI backend, and React console.

## Module Layout

- `src/mailgenius/core/` — config, exceptions, domain models, logging, telemetry, registry, resilience, cache, utils
- `src/mailgenius/ingestion/` — EML/MBOX/IMAP/webhook adapters, thread grouping, quote stripping & attachments
- `src/mailgenius/triage/` — intent/urgency classifier, priority scorer, VIP rules, spam/phishing signals & routing
- `src/mailgenius/drafting/` — templates, style/tone adapter, reply composer, summarizer, LLM fallback & guardrails
- `src/mailgenius/workflow/` — follow-up detector, snooze/SLA scheduler, action items, auto-labels & digests
- `src/mailgenius/search/` — inbox analyzer, BM25, vector store, hybrid search, filters & analytics
- `src/mailgenius/api/` & `cli.py` — FastAPI app, schemas, REST/SSE routes, SDK client & CLI
- `frontend/` — TypeScript/React inbox console
- `tests/`, `infra/`, `.github/workflows/ci.yml`, `docs/`

## Quick Start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

## License

MIT
