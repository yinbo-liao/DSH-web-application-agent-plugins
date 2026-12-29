# UX & Performance Budget — structure_project

## UX gates (React 18 + CRA + MUI)

- [ ] Every async screen uses shared `useAsyncData` + `AsyncState` (`LoadingState`,
      `EmptyState`, `ErrorState`, `ForbiddenState`, `ReadOnlyBanner`) with retry.
- [ ] Loading/empty/error/forbidden/read-only states verified on: Material Register, Master
      Joint List, Fit-Up, Final, NDT Requests, NDT Status, Welder/WPS registers, dashboard,
      admin screens, AI assistant.
- [ ] Submitting/disabled states prevent double submit; destructive actions have confirm
      dialogs; optimistic updates (if any) have rollback; 401 redirect does not lose work.
- [ ] Keyboard navigable, visible focus, ARIA labels for icon buttons, WCAG AA contrast;
      axe checks in Jest (`jest-axe`); responsive breakpoints (desktop/tablet/mobile) tested.
- [ ] Empty/error copy is actionable; forbidden vs not-found states distinct; permission
      denial tested in Playwright.
- [ ] Large screens (NDTStatus, StructureFitUp/Final, NDTRequests, masterjointlist) have
      scoped refactor plan; table virtualization/server pagination for large datasets (current
      list defaults `limit=1000`, max 5000, frontend no pagination — known gap).
- [ ] AI assistant: shows citations, loading/streaming/fallback state, conversation history,
      error/retry, read-only/disabled when `AI_ASSISTANT_ENABLED=false`.

Reference implementation: `frontend/src/components/Common/AsyncState.tsx`,
`frontend/src/hooks/useAsyncData.ts`, `frontend/src/services/api.ts`,
`frontend/src/e2e/{login,inspection-flow}.spec.ts`.

## Performance budgets (proposed; record baseline first)

| Area | Budget (unless justified) | How to measure |
|---|---|---|
| API read p95 / write p95 | < 300 ms / < 800 ms | k6/Locust against test stack; record p50/p95/p99 |
| API p99 | < 1 s | same |
| DB query p95 | < 100 ms on hot paths | SQLAlchemy echo / pg_stat_statements / EXPLAIN (ANALYZE on test DB) |
| N+1 queries | 0 on hot lists | query-count tests / logs; eager loading where needed |
| List endpoints | server-side pagination/filtering for large tables | contract tests + UI |
| React LCP / INP / CLS | < 2.5 s / < 200 ms / < 0.1 | Lighthouse / Web Vitals on production build (`npm run build`, serve `build/`) |
| Initial JS per route | < 200 KB gzip (target; CRA baseline currently ~165 KB main JS) | build output + gzip size |
| RAG retrieval p95 | < 500 ms local dataset | eval harness timings |
| AI assistant latency | p95 budget defined; stream if long | metrics/logs; fallback labelled |

## Tooling notes

- **CRA, not Vite.** Use `npm run build` and serve `frontend/build` (via
  `frontend/scripts/serve_build.py --dir build` or nginx) for release E2E/perf; there is no
  `vite preview`. `react-scripts` 5 + Jest 27 need Node 18–20 (host Node 24 stalls tests).
- **Bundle budget (implemented):** `npm run perf:budget` (`frontend/scripts/check_bundle.js`)
  enforces main JS ≤ 200 KB gzip, initial entrypoints ≤ 250 KB, all JS chunks ≤ 350 KB; wired
  into `qa_gate --profile full` and CI. Baseline 2026-12-29: 161.7 / 162.2 / 274.9 KB.
- **API performance smoke (implemented):** `backend/scripts/perf_smoke.py --iterations 10`
  against a seeded SQLite stack enforces p95 budgets: health 150 ms, projects 500 ms,
  master-joint/material lists 700 ms, data-quality 1500 ms, deterministic assistant 2500 ms.
  CI job `perf` seeds 200 bulk rows; reports go to `artifacts/qa/perf-report.json`.
  Measured 2026-12-29 p95: 5.9 / 13.4 / 22.4 / 18.3 / 11.6 / 110.6 ms.
- **PostgreSQL EXPLAIN + load gates (implemented):** migration `f5a6b7c8d9e0` adds nine
  `(project_id, id)` indexes; `backend/scripts/seed_e2e.py --allow-postgres-test --bulk 2000`
  seeds a disposable PG database; `scripts/postgres_explain.py` verifies indexes exist,
  enforces per-query execution budgets, and rejects seq scans on ordered page/unique lookup
  queries; `scripts/load_test.py --workers 4 --requests 100` runs a concurrent mixed
  workload with zero-error + concurrent p95 budgets (500/1000/1000/1000/2000/3000 ms). CI
  job `postgres-perf` runs PostgreSQL 16. Local PG 18 baseline: EXPLAIN 0.07–0.51 ms;
  load 32.6 req/s, max p95 439 ms (both PASS). Reports under `artifacts/qa/`.
- **Full load test (remaining):** k6/Locust with production-size data and
  pg_stat_statements; never target production.
- **Frontend UX budget note:** index/route JS target < 200 KB gzip; CRA baseline main JS
  161.7 KB. Measure LCP/INP/CLS with Lighthouse/Web Vitals on the production build (not yet
  automated in CI).
- API waterfall: use browser devtools/Playwright trace; reduce sequential dashboard calls and
  cache static lookups; no N+1 in summary endpoints.
- Server pagination (implemented): Material Register + Master Joint List use
  `EditableTable.serverPagination` with debounced server filters and export-all paging; WPS
  and Welder registers use `ServerPager` with server-side tab filters; backend list routes
  order by `id` and support filter params. NDTStatus/fitup/final/requests still merge
  multiple endpoints and remain Phase 3 UX follow-ups.
- AI/RAG: measure retrieval latency separately from model latency; token/cost from provider
  response if available; context size cap enforced. Hybrid/pgvector is deferred pending a
  measured recall/faithfulness gap (see `docs/performance-baseline.md`).
