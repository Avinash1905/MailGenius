# MailGenius Deployment Guide

## Local Development (Docker Compose)

```bash
docker compose -f infra/docker-compose.yml up --build
```

Services started:
- API: `http://localhost:8000` (health check at `/health`)
- Frontend: `http://localhost:5173`
- PostgreSQL: `localhost:5432`
- Redis: `localhost:6379`

## Building the Production Container

```bash
docker build -f infra/Dockerfile -t ghcr.io/mailgenius/mailgenius-api:0.1.0 .
```

The image uses a multi-stage build on `python:3.12-slim` and runs as the unprivileged `mailgenius` user.

## Kubernetes / Helm Deployment

1. Create the required secret:
   ```bash
   kubectl create secret generic mailgenius-secrets \
     --from-literal=database-url="postgresql://user:pass@host:5432/mailgenius" \
     --from-literal=redis-url="redis://redis:6379/0"
   ```
2. Apply the base deployment manifest:
   ```bash
   kubectl apply -f infra/k8s/deployment.yaml
   ```
3. Or override defaults with Helm values in `infra/helm/values.yaml` (replica counts, ingress hosts, TLS secret names, autoscaling thresholds, and resource budgets).

## Verification

- Confirm `/health` returns `{"status": "ok", "service": "mailgenius", ...}`.
- Verify `X-Request-ID`, `X-Process-Time-Ms`, and security headers are present on API responses.
- Monitor HTTP `429` rates and adjust `RATE_LIMIT_REQUESTS` / `RATE_LIMIT_WINDOW_SECONDS` as needed.
