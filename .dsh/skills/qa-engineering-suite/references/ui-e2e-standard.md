# UI E2E Standard — Playwright (React/CRA)

Reality check: **CRA (`react-scripts` 5), not Vite**. There is no `vite preview`; build with
`npm run build` and serve `frontend/build` (e.g., `npx serve -s build` or nginx) for release
E2E. Playwright config: `frontend/playwright.config.ts`; specs: `frontend/e2e/login.spec.ts`,
`frontend/e2e/inspection-flow.spec.ts`.

## Gate rules

- [ ] Run against a **production build** + local test API (port 5000 / 8000 per
      `docs/environments.md`) — not only CRA dev server.
- [ ] Seed deterministic users/projects/data on a disposable test DB; never production; never
      commit credentials. Prefer env-injected test account (`E2E_EMAIL`/`E2E_PASSWORD`) and
      fixtures/API setup for data.
- [ ] Selectors: role/label/text or `data-testid`; avoid brittle CSS chains / positional
      selectors.
- [ ] Required coverage per release gate:
  - auth: login success, invalid login, logout/401 redirect, expired/revoked token;
  - critical CRUD read/write on core screens (material/joint/fit-up/final/NDT);
  - loading/empty/error/forbidden/read-only states (route fallback / `AsyncState`);
  - permission denial (visitor read-only vs editor/admin mutations);
  - AI assistant: ask question → citations visible; fallback/no-key state; history isolation;
  - upload validation error states (oversize/malformed) if touched.
- [ ] Assert **network status + UI state** together (e.g., wait for response, then toast/table).
- [ ] Accessibility smoke via `jest-axe` in component/Jest tests; optionally `@axe-core/playwright`
      if added. Keyboard/focus checks for dialogs/forms.
- [ ] Visual regression optional and scoped; snapshots must be deterministic (fixed data/time).
- [ ] Flaky policy: quarantine + ticket with evidence; never silently retry-until-green for the
      release gate. Record trace/screenshot/video on failure.

## Commands (seeded production-build stack)

```powershell
# backend (after creating a disposable SQLite path and starting uvicorn on :8000)
cd backend
python scripts/seed_e2e.py --sqlite "$env:SQLITE_PATH"   # SQLite only; refuses production-like paths

# frontend production build (API URL baked at build time)
cd frontend
$env:REACT_APP_API_URL = "http://127.0.0.1:8000/api/v1"
npm run build
python scripts/serve_build.py --dir build --host 127.0.0.1 --port 5000

npx playwright test --list
$env:E2E_BASE_URL = "http://127.0.0.1:5000"
$env:E2E_EMAIL = "e2e@example.test"; $env:E2E_PASSWORD = "E2E-Pass-2026!"
npx playwright test
```

CI job `e2e` runs this sequence automatically on a temp SQLite DB (Python 3.11 + Node 18,
Chromium install, artifact upload). `scripts/seed_e2e.py` is idempotent for the account/project
and supports `--bulk N` for performance runs; `serve_build.py` has no Node dependencies and
provides SPA history fallback.

Verified baseline (2026-12-29): **8/8 specs pass** against the production build + seeded
stack: login 3, inspection flow 2 (incl. reload persistence), AI assistant 1 (deterministic
typo scan + findings + fallback notice), permission states 1 (visitor read-only banner, no
admin nav, `/user-management` redirect), server pagination 1 (with `seed_e2e.py --bulk 60`:
page 2 shows 11 rows, debounced server search resets to page 1).
The authenticated run exposed and fixed an `AuthContext` hydration race on full reload
(`initializeAuth` hydrates `selectedProject` before clearing `loading`; `/login` +
`/verify-token` return `assigned_projects`), and management routes now use `AdminRoute`.
Seed defaults create both admin (`e2e@example.test`) and visitor (`e2e-visitor@example.test`);
set `E2E_VISITOR_EMAIL`/`E2E_VISITOR_PASSWORD` to run permission specs. Specs sign in
separately, so raise `LOGIN_RATE_LIMIT` (CI uses 1000) for E2E runs.

Node 18–20 is required for CRA/Jest and matches CI; host Node 24 runs the production build and
Playwright fine, but stalls Jest. Browser installation (`npx playwright install chromium`) needs
network permission.
