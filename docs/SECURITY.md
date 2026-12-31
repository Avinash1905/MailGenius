# MailGenius Security Guide

## Threat Model & Controls

| Area | Control |
| --- | --- |
| Phishing & Spoofing | Deterministic heuristic scoring flags suspicious messages (`phishing_score >= 0.6`), marks them `urgent`, and suggests `quarantine`. |
| Data Loss Prevention (DLP) | Outgoing drafts are scanned for SSNs, API keys (`sk-...`), and card-like digit sequences before presentation. |
| API Abuse | Thread-safe sliding-window rate limiter enforces per-tenant/IP quotas and emits `429 Too Many Requests` with `Retry-After`. |
| Browser Hardening | Default headers set `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, and `Cache-Control: no-store`. |
| Access Control | Role-based permissions separate `viewer`, `analyst`, and `admin` scopes (least privilege for rule mutations and audit reads). |
| Auditability | Administrative mutations (creating/deleting triage rules) append structured audit events containing actor, action, resource, timestamp, and outcome. |
| Runtime Hardening | Containers run as a non-root user (`10001`), drop all Linux capabilities, disallow privilege escalation, and mount the root filesystem read-only. |

## Secrets Management

- Never commit API keys, OAuth secrets, or database credentials to source control.
- Inject `DATABASE_URL` and `REDIS_URL` via Kubernetes `Secret` objects or your platform secret manager.
- Rotate bearer tokens periodically and scope tokens to the minimal required tenant.

## Retention & Privacy

Configure automated retention policies to purge expired raw email payloads and keep audit metadata aligned with regulatory requirements.
