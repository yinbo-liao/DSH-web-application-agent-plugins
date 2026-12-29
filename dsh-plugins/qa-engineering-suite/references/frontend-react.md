# Frontend gates — React (CRA) / Vite notes

**Stack mismatch warning:** the original briefing said "React/Vite", but `structure_project`
currently uses **Create React App** (`react-scripts` 5, React 18, MUI 5, TypeScript 4.9,
Playwright 1.65). `qa_gate.py`/`check_stack.py` detect CRA vs Vite; do not assume Vite commands
(`vite build`, `vitest`) are present.

## Toolchain pins

- `frontend/package.json` engines: `node >=18 <21`; `.nvmrc` = 18; CI uses Node 18.
- Local baseline used Node 20.19.5 + npm 11.12.1 because the npm 11 lockfile reports
  `Missing: yaml@2.9.1` under npm 10. Pin Node/npm or regenerate the lockfile; record the exact
  versions in evidence.
- `frontend/node_modules` and `build/` are generated; never commit them.

## Gates

| Gate | Command (from `frontend/`) | Pass rule | Notes |
|---|---|---|---|
| Typecheck | `npx tsc --noEmit` | exit 0 | Fast; run in quick profile. |
| Build | `npm run build` | exit 0 | CRA + ESLint warnings are non-fatal; record warnings/bundle sizes. |
| Unit tests | `CI=true npm test -- --watchAll=false` | exit 0 | Needs Node 18–20 (Jest 27 stalls on Node 24). Can take minutes. |
| Axe/a11y + component tests | included in Jest suites (`jest-axe`, `src/setupTests.ts`) | exit 0 | New screens need render/error/retry + axe coverage. |
| Playwright list | `npx playwright test --list` | exit 0, expected specs listed | Opt-in (`--include-e2e`); browsers must be installed. |
| E2E unauthenticated | `npx playwright test e2e/login.spec.ts` | pass | Requires running backend `:8000` + frontend `:5000` (or config base URL). |
| E2E authenticated | `E2E_EMAIL=… E2E_PASSWORD=… npx playwright test` | pass | Needs a seeded test stack; skipped by design without credentials. Never commit credentials. |
| Dependency audit (network) | `npm audit --omit=dev --audit-level=high` | exit 0 | CI gate; network opt-in. Dev-chain findings (react-scripts) are reported but do not fail release gate. |

## Frontend quality risks to review (from docs/web-development-improvement-plan.md)

- JWTs in `localStorage` (XSS blast radius); token refresh/revocation now server-supported.
- Large screens (`NDTStatus`, `StructureFitUpInspection`, `StructureFinalInspection`) should be
  split; loading/empty/error/forbidden/read-only states must be consistent (`AsyncState`).
- Authenticated Playwright flow not yet run locally; wire a deterministic seed fixture before
  claiming E2E release evidence.
- CSV export quoting/cell counts and NDT duplicate grouping are covered by unit tests; keep
  them.
- For Vite projects (not this repo), substitute `npm run build`/`tsc --noEmit` and a Vite-aware
  bundle check after confirming `check_stack.py` detects `vite`.
