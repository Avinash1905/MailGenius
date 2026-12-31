"""Command-line interface for MailGenius."""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from .api.app import get_app_metadata, run_server
from .api.routes_drafts import _build_digest_impl, _generate_draft_impl, _search_messages_impl
from .api.routes_inbox import _list_messages_impl, _score_triage
from .api.schemas import DraftRequest, SearchRequest, TriageRequest


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mailgenius",
        description="MailGenius AI email triage, drafting, and search CLI.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("info", help="Print API service metadata.")

    inbox_p = sub.add_parser("inbox", help="List inbox messages.")
    inbox_p.add_argument("--label", default=None)
    inbox_p.add_argument("--priority", default=None)
    inbox_p.add_argument("--unread-only", action="store_true")
    inbox_p.add_argument("--limit", type=int, default=20)

    triage_p = sub.add_parser("triage", help="Classify and score a message.")
    triage_p.add_argument("--message-id", default="msg-cli")
    triage_p.add_argument("--sender", required=True)
    triage_p.add_argument("--subject", required=True)
    triage_p.add_argument("--body", required=True)

    draft_p = sub.add_parser("draft", help="Generate a reply draft.")
    draft_p.add_argument("--thread-id", default="thr-cli")
    draft_p.add_argument("--recipient", required=True)
    draft_p.add_argument("--subject", required=True)
    draft_p.add_argument("--context", default="")
    draft_p.add_argument("--tone", default="professional")

    search_p = sub.add_parser("search", help="Search messages.")
    search_p.add_argument("query")
    search_p.add_argument("--limit", type=int, default=10)
    search_p.add_argument("--mode", default="hybrid")

    digest_p = sub.add_parser("digest", help="Generate an inbox digest.")
    digest_p.add_argument("--period", default="daily")

    serve_p = sub.add_parser("serve", help="Run the FastAPI server with uvicorn.")
    serve_p.add_argument("--host", default="0.0.0.0")
    serve_p.add_argument("--port", type=int, default=8000)
    serve_p.add_argument("--reload", action="store_true")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "info":
        result = get_app_metadata()
    elif args.command == "inbox":
        result = _list_messages_impl(
            label=args.label,
            priority=args.priority,
            unread_only=args.unread_only,
            limit=args.limit,
        )
    elif args.command == "triage":
        result = _score_triage(
            TriageRequest(
                message_id=args.message_id,
                sender=args.sender,
                subject=args.subject,
                body=args.body,
            )
        )
    elif args.command == "draft":
        result = _generate_draft_impl(
            DraftRequest(
                thread_id=args.thread_id,
                recipient=args.recipient,
                subject=args.subject,
                context=args.context,
                tone=args.tone,
            )
        )
    elif args.command == "search":
        result = _search_messages_impl(
            SearchRequest(query=args.query, limit=args.limit, mode=args.mode)
        )
    elif args.command == "digest":
        result = _build_digest_impl(period=args.period)
    elif args.command == "serve":
        run_server(host=args.host, port=args.port, reload=args.reload)
        return 0
    else:  # pragma: no cover - argparse enforces subcommands
        parser.error(f"Unknown command: {args.command}")
        return 2

    sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
