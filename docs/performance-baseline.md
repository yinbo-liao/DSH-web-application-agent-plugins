# Performance & E2E Baseline — MPDMS

**Measured:** 2026-12-29 (local Windows host; PostgreSQL/CI numbers may differ)
**Updated by:** Phase 2+ hardening (seeded E2E/perf stack, bundle budget, idempotency).

## Reproduce

```powershell
# Backend + seeded SQLite stack (from backend/)
$env:DB_TYPE="sqlite"; $env:SQLITE_PATH="$env:TEMP\mpdms-perf.db"
$env:ALLOWED_HOSTS="127.0.0.1,localhost,testserver"; $env:DEEPSEEK_API_KEY=""
$env:AI_ASSISTANT_RATE_LIMIT="200"; $env:AI_RATE_LIMIT="200"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# In another shell:
python backend/scripts/seed_e2e.py --sqlite "$env:TEMP\mpdms-perf.db" --bulk 200
python backend/scripts/perf_smoke.py --base-url http://127.0.0.1:8000 --iterations 10

# Frontend bundle budget (after npm run build)
cd frontend
npm run perf:budget   # writes ../artifacts/qa/bundle-report.json
```

## API smoke baseline (SQLite, 201 master joints + 201 materials, n=10, warm-up excluded)

| Endpoint | p50 ms | p95 ms | p99 ms | p95 budget | Result |
|---|---:|---:|---:|---:|---|
| `GET /health/live` | 4.3 | 5.9 | 5.9 | 150 ms | pass |
| `GET /api/v1/projects` | 10.9 | 13.4 | 13.4 | 500 ms | pass |
| `GET /api/v1/structure/master-joint-list?limit=100` | 19.9 | 22.4 | 22.4 | 700 ms | pass |
| `GET /api/v1/structure/material-register?limit=100` | 16.7 | 18.3 | 18.3 | 700 ms | pass |
| `GET /api/v1/ai/data-quality/{project_id}` | 10.3 | 11.6 | 11.6 | 1500 ms | pass |
| `POST /api/v1/ai/assistant/chat` (deterministic, no key) | 101.3 | 110.6 | 110.6 | 2500 ms | pass |

Report: `artifacts/qa/perf-report.json`. CI job `perf` runs the same command against a
fresh SQLite database seeded with `--bulk 200`; the assistant is deterministic
(`DEEPSEEK_API_KEY` empty) and per-user AI rate limits are raised for the run.
These budgets are smoke gates, not a load test: they catch accidental N+1/queries,
blocking calls, and regressions in local latency. A true k6/Locust load test against
PostgreSQL plus production-like data remains a follow-up (record p50/p95/p99, error
rate, concurrency, warm-up, commit, dataset size).

## Frontend bundle baseline (CRA production build)

| Metric | Actual | Budget | Result |
|---|---:|---:|---|
| Main entry JS gzip | 161.7 KB | 200 KB | pass |
| Initial entrypoints (main JS + CSS) gzip | 162.2 KB | 250 KB | pass |
| All JS chunks gzip total | 274.9 KB | 350 KB | pass |

Report: `artifacts/qa/bundle-report.json`. `npm run perf:budget` (also in
`qa_gate --profile full` and CI `build-and-test`) fails on a breach. CRA is used, not
Vite; release E2E/perf must run against the production `build/` output, not the dev
server (`serve_build.py` provides SPA fallback).

## E2E baseline (Playwright, production build + seeded SQLite)

- `frontend/e2e/login.spec.ts`: 3/3 pass (form, empty-submit validation, bad-credential server error).
- `frontend/e2e/inspection-flow.spec.ts`: 2/2 pass (authenticated material → fit-up → final
  → NDT screens; selected-project persistence across a full reload).
- Local run found and fixed a real bug: `AuthContext.initializeAuth` did not hydrate the
  persisted `selectedProject` before clearing `loading`, and `verify-token` omitted
  `assigned_projects`, so a full page reload bounced authenticated users to `/projects`.
  Both are fixed; `/login` and `/verify-token` now return compact `assigned_projects`.
- CI job `e2e` builds with `REACT_APP_API_URL=http://127.0.0.1:8000/api/v1`, starts the
  backend on a temp SQLite DB, seeds with `scripts/seed_e2e.py`, serves `build/` with
  `frontend/scripts/serve_build.py`, and runs Playwright (Chromium). Artifacts are
  uploaded on failure. `deploy` now depends on `e2e` and `perf` as well.

## Server pagination / database notes

- Backend list endpoints support `skip`/`limit` (default `limit=1000`, max 5000; pinned in
  `tests/test_openapi_contract.py`). `MaterialRegister` already uses server page size via
  `getMaterialRegister(projectId, { skip, limit })`; other large screens still request the
  default limit and have no UI pagination — follow-up in Phase 3 UX.
- Performance indexes are owned by migration `b1f2c3d4e5f6`; `EXPLAIN (ANALYZE)` and
  `pg_stat_statements` on PostgreSQL are still required before claiming DB p95 budgets.
  The SQLite smoke run is not a substitute for PostgreSQL query plans.

## RAG retrieval decision (pgvector / hybrid)

The 63-case offline golden set scores **recall@k = 1.0**, citation accuracy 1.0,
faithfulness 1.0, prompt-injection pass rate 1.0, and 0 cross-tenant leakage with the
existing project-scoped lexical BM25 + identifier boost (`services/rag_service.py`).
There is no measured recall gap to close, so adding `pgvector`/embeddings now would add an
extension, embedding provider, cost, latency and ACL-prefiltering surface without evidence
of benefit. Decision: **keep lexical BM25 as the baseline**; revisit hybrid retrieval only
after (a) a golden set built from real multi-project data shows recall@5 or faithfulness
below threshold, and (b) an experiment measures recall/faithfulness, latency, cost and
cross-project ACL isolation against this same 63-case harness (including embeddings that
must be filtered by project before scoring).
