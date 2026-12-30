# Security & Reliability Checklist — structure_project

Interpretation: these are **review/test gates** for the FastAPI + React/CRA app. Enforcement
must come from OS/DSH sandboxing, approvals, code changes and CI — a Markdown checklist or
manifest is not a security boundary.

## Security

- [ ] Every non-public route requires auth; `require_editor`/`require_admin` used consistently
      for mutations; `/ai/*` routes enforce auth + per-user rate limits.
- [ ] Project scoping uses `auth.ensure_project_access` / `user_can_access_project`; legacy
      `assigned_projects` membership checks in `projects.py`, `ai.py`,
      `structure_inspections.py` list endpoint are migrated and covered by cross-tenant tests.
- [ ] Cross-user and cross-project negative tests exist for reads, writes, AI chat, AI memory,
      conversation detail/delete, and RAG retrieval (no leaked record ids/labels).
- [ ] JWT: expiry, `ver` token_version revocation (`/logout`, password change/reset), clock
      skew; token stored in localStorage is a residual XSS risk (CSP + output escaping +
      consider httpOnly cookie/CSRF design).
- [ ] Input validation via Pydantic v2; unknown fields rejected where relevant; upload size,
      row caps, MIME/magic validation, macro rejection (CSV/XLSX).
- [ ] SQL injection prevented by ORM/parameterized queries; `text()` only with bound params.
- [ ] SSRF protection for any URL fetcher / RAG ingestion (currently RAG reads local DB only —
      keep it that way or add allowlist + egress filtering).
- [ ] CORS allowlist from env; CSRF protection if cookie auth introduced; HSTS/TLS at nginx;
      security headers/CSP reviewed (`docs/production-deployment.md`).
- [ ] Rate limits on auth, expensive exports, and AI routes; multi-worker note: in-process
      limiter is per-worker (`CLAUDE.md` rate-limit note).
- [ ] Secrets: never logged/committed; `.env*` excluded; secret scan + redacted evidence;
      `AI_ALLOW_MOCK=false` in production; no real key in docs/tests.
- [ ] Dependencies: `pip-audit --strict`, `npm audit --omit=dev --audit-level=high`, CodeQL;
      accepted risk has owner + expiry.
- [ ] Uploads/downloads: CSV injection escaping, filename sanitization, no path traversal,
      size/row limits, safe export headers.
- [ ] AI-specific: prompt-injection corpus, memory isolation, citation enforcement, no secret
      or cross-project context in prompts/logs, DeepSeek timeout/retry, refusal when no evidence.

## Reliability

- [x] Request timeouts on outbound calls (DeepSeek/HTTP) with bounded retries + equal-jitter
      backoff (`llm_client.py`, legacy `routes/ai.py`); explicit 502/fallback behavior.
      Circuit breaker remains a follow-up if upstream instability warrants it.
- [ ] DB transaction boundaries for multi-write flows (uploads, NDT sync, user/project admin);
      rollback on failure; no partial rows; verify with tests.
- [x] Durable `Idempotency-Key` (`idempotency_records` + migration `e4f5a6b7c8d9`): replay,
      409 payload/in-flight conflict, 422 invalid key, per-user scope, TTL expiry, reservation
      release on handler failure. Covered on assistant chat, master-joint/material/WPS/welder
      uploads (file SHA-256 hash via `@idempotent_route`), and NDT sync joint/project/all
      routes (shared project path; `/sync/all` declared before `/sync/{project_id}`). Add
      concurrency/race tests for the invariant across workers.
- [ ] Connection pool size/timeouts tuned for SQLite (`StaticPool`) vs PostgreSQL (`QueuePool`)
      differences; no session leakage; read-only health check uses `text("SELECT 1")`.
- [x] Liveness vs readiness: `/health/live` (dependency-free) and `/health/ready` (DB check,
      503 when not ready); legacy `/health` summary retained and documented.
- [x] Graceful shutdown event disposes the SQLAlchemy engine/pools cleanly.
- [x] Request-id middleware (validated/generated `X-Request-ID`) + one structured log line per
      non-probe request (method/path/status/duration/request_id); no secrets/PII in logs.
      Audit events for auth/admin/seed actions remain partially covered (`audit-logs` route).
- [ ] Observability: `/metrics` authenticated + Prometheus format (prometheus-client is
      installed; current ad-hoc JSON is a known P1), latency/error counters, slow-query logs,
      alert thresholds documented.
- [ ] Migrations: Alembic is source of truth; fresh PostgreSQL migration CI job; no runtime
      `ALTER TABLE` in production; backup/restore drill documented.
- [ ] Failure-mode tests: missing `DEEPSEEK_API_KEY` deterministic fallback, upstream 5xx,
      DB unavailable at ready check, invalid token, expired token, rate-limit exhaustion.
- [ ] Docker/nginx config validated (`docker compose config`); deploy job manual-only with
      required variables.

## Evidence expectations

Each finding should include: severity (critical/high/medium/low), file:line / route / test,
reproduction command, expected vs observed, proposed fix (no silent edits), and verification
command. Do not mark a control "pass" from inspection alone when a test/verification exists.
