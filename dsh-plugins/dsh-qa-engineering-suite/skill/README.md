# QA Engineering Suite (DSH skill bundle)

Reconstructed, DSH-compatible replacement for the `qa-engineering-suite.zip` described in the
earlier chat. The original chat link returned HTTP 403 and no `build_dsh_plugin.py` /
`qa-engineering-suite.zip` existed locally, so this bundle was generated from the
`structure_project` repository facts (FastAPI, SQLAlchemy/Alembic, PostgreSQL, React/CRA + MUI,
Playwright, CI workflow) and DSH's actual extension contracts.

## What is inside

```text
qa-engineering-suite/          # v0.7.0 — skill bundle (also embedded in Cordis plugin)
├── SKILL.md                    # DSH skill entrypoint (real, discoverable)
├── plugin.manifest.json        # informational metadata only (not a DSH plugin format)
├── README.md
├── references/
│   ├── backend-fastapi.md
│   ├── postgresql.md
│   ├── frontend-react.md
│   ├── security-reliability.md
│   ├── rag-memory-evaluation.md
│   ├── ux-performance-budget.md
│   ├── api-test-standard.md
│   ├── ui-e2e-standard.md
│   ├── security-evidence.md
│   ├── project-profile.md      # .qa-suite.yml, adapters, required-dimension policy
│   └── task-verification.md    # Team Relay/task-input verifier + write scope
├── schemas/
│   ├── qa-suite-profile.schema.json
│   ├── qa-evidence.schema.json
│   └── qa-task-evidence.schema.json
├── tests/
│   └── test_qa_suite.py        # stdlib self-tests (profiles, gate, task verifier, evidence)
└── scripts/
    ├── qa_gate.py              # profile-driven, dry-run default gate runner (quick|full|security|e2e|rag)
    ├── qa_profile.py           # profile loader/validator, adapter detection, env redaction
    ├── qa_task_verify.py       # task/acceptance/checks/write-scope verifier + relay report
    ├── qa_evidence.py          # supplemental artifact merge + hashes
    ├── assemble_evidence.py    # write self-contained merged-evidence.json
    ├── check_stack.py          # read-only stack detector
    ├── scan_secrets.py         # redacted secret scan
    ├── rag_eval_readiness.py   # RAG/memory evaluation gap checker
    ├── generate_test_matrix.py # deterministic matrix/checklist from a spec
    ├── seed_postgres_rules.py  # safe dry-run SQL skeleton (never executes)
    ├── render_report.py        # safe HTML/JSON quality-gate report
    ├── qa_gate.sh              # POSIX wrapper (0755 in zip)
    └── qa_gate.ps1             # Windows wrapper
```

## How to load it in DSH

DSH discovers skills as `<root>/<name>/SKILL.md` one level under a scanned root
(project root = nearest ancestor with `.git`):

```powershell
# Project-scoped (recommended for structure_project)
New-Item -ItemType Directory -Force "C:\Users\yinbo\orca\projects\structure_project\.dsh\skills" | Out-Null
Copy-Item -Recurse -Force "C:\Users\yinbo\orca\projects\structure_project\dsh-plugins\qa-engineering-suite" "C:\Users\yinbo\orca\projects\structure_project\.dsh\skills\qa-engineering-suite"

# Or user-scoped
Copy-Item -Recurse -Force .\dsh-plugins\qa-engineering-suite "$env:USERPROFILE\.dsh\skills\qa-engineering-suite"
```

`plugin.manifest.json` is **not** a DSH plugin contract (DSH plugins are npm/Cordis bundles:
`package.json` with `dsh.bundle.patch` + `cordis.patch.yml`, installed with
`dsh plugin --profile web add <dir>`). The manifest is kept for metadata/compatibility with the
earlier snippet only. `SKILL.md` is the actual entrypoint.

## Rebuild

```powershell
python build_dsh_plugin.py
```

Outputs `dsh-plugins/qa-engineering-suite/` and `qa-engineering-suite.zip`
(zip entries under `qa-engineering-suite/...`).

## Use

```powershell
# v0.6: create/validate the project profile (.qa-suite.yml, JSON-compatible YAML)
python dsh-plugins\qa-engineering-suite\scripts\qa_gate.py --root . --init
python dsh-plugins\qa-engineering-suite\scripts\qa_gate.py --root . --doctor

python dsh-plugins\qa-engineering-suite\scripts\check_stack.py --json
python dsh-plugins\qa-engineering-suite\scripts\qa_gate.py --profile quick        # dry run
python dsh-plugins\qa-engineering-suite\scripts\qa_gate.py --profile quick --run  # execute
python dsh-plugins\qa-engineering-suite\scripts\qa_gate.py --profile rag --run    # RAG/memory gates
python dsh-plugins\qa-engineering-suite\scripts\qa_task_verify.py --root . --task T-002      # dry-run task check
python dsh-plugins\qa-engineering-suite\scripts\qa_task_verify.py --root . --task T-002 --run --report-file .teamrelay\reports\candidate.json
python dsh-plugins\qa-engineering-suite\scripts\assemble_evidence.py --root .               # merged evidence for plugin tools
python dsh-plugins\qa-engineering-suite\scripts\render_report.py --root .
python dsh-plugins\qa-engineering-suite\scripts\rag_eval_readiness.py --json
python dsh-plugins\qa-engineering-suite\scripts\generate_test_matrix.py --spec docs\relay-task-breakdown.md
python dsh-plugins\qa-engineering-suite\scripts\render_report.py --root .
python dsh-plugins\qa-engineering-suite\scripts\seed_postgres_rules.py --root .
```

Default mode is **dry run**. `--run` executes the listed commands; `--include-network` adds
audit checks; `--include-e2e` adds Playwright listing/e2e (requires a seeded stack for
authenticated flows). Evidence is written under `.qa-evidence/<utc-timestamp>/` with a
schema-versioned report, per-check dimensions/timings and SHA-256 evidence hashes.

### v0.7 implementation notes

- **Task/Relay verifier:** `scripts/qa_task_verify.py` parses `.teamrelay/tasks/*.md` or
  `task-inputs/*-{spec,acceptance,checks,scope}`; runs task checks without a shell where
  possible (supports `cd <dir>; cmd`, substitutes resolved Python, rejects pipes/redirects and
  multi-command lines as manual/CONDITIONAL), enforces write scope **after** checks run, and
  emits `qa-task-evidence-v1` plus a relay-report-template-compatible JSON. Acceptance criteria
  stay `unverified` for coordinator sign-off.
- **Self-contained evidence:** `qa_evidence.py` + `assemble_evidence.py` merge perf/load/explain
  artifacts with source SHA-256 and timestamps. `render_report.py` writes `merged-evidence.json`;
  feeding that to Cordis `qa_evidence_read` / `qa_report_render` now matches the rendered verdict
  (`PASS` with all required dimensions). Invalid supplemental artifacts become failed checks;
  artifacts captured before the gate run are marked `stale` with `freshnessWarnings`
  (`assemble_evidence.py --require-fresh` exits 1).
- **Cordis plugin v0.7.0:** adds `qa_task_review` (scope/coverage/verdict review),
  host-fact-aware `qa_gate_plan` (`node_major`, `available_paths`, `available_commands`), and
  prompt/guidance updates. `check_stack.py` suite version drift fixed.
- **Structure_project templates:** `templates/checks/structure-project-checks.md` and
  `templates/scripts/check_http_headers.py` cover authz matrix, query counts, upload hardening,
  CSP/header checks, axe E2E, idempotency races and backup drill examples.

### v0.6 implementation notes

- Added project profile/adapter engine (`qa_profile.py`, `--init`, `--doctor`,
  `.qa-suite.yml`), schema-versioned evidence with SHA-256 log hashes, minimal environment
  allowlist + command/log redaction, required-dimension verdict policy in `render_report.py`,
  Python self-tests (`tests/test_qa_suite.py`), and JSON schemas.
- Cordis plugin `dsh-plugins/dsh-qa-engineering-suite` v0.7.0 embeds this skill, contributes a
  prompt section and exposes six deterministic tools; stub tests (17) and real Cordis/dsh-skill
  integration test pass locally. Package includes `checksums.json`; build script syncs skill and
  writes zip SHA-256.

### v0.6 highlights

- **Project profile + adapters:** `.qa-suite.yml` defines checks, commands, environment and
  `requiredDimensions`; `--init` detects `fastapi-react`, `fastapi`, `django`, `express`, `next`,
  `vue`, or `generic`; `--doctor` validates paths, commands and profiles. See
  `references/project-profile.md` and `schemas/`.
- **Safer execution defaults:** no full environment inheritance (safe allowlist + explicit
  profile/check env + E2E pass-through), expanded secret redaction, 200k-char log cap, per-check
  timeouts, and SHA-256 evidence log hashes.
- **Required-dimension verdict policy:** `render_report.py` downgrades missing/not-run required
  dimensions to `CONDITIONAL` and failing required dimensions to `FAIL`.
- **Cordis plugin:** `dsh-plugins/dsh-qa-engineering-suite` (v0.7.0) embeds this skill and
  exposes six deterministic read-only tools; install with
  `dsh plugin --profile web add file:<repo>/dsh-plugins/dsh-qa-engineering-suite`.

## Evaluation summary (v0.4)

- **Reference brief:** good domain coverage (requirements → tests → security/reliability → RAG
  memory → UX/perf → report) and sensible safety intent, but its concrete DSH contract is not
  real (`plugin.manifest.json` is not a DSH plugin/skill loader; DSH skills need SKILL.md
  frontmatter and `.dsh/skills` placement; plugins need npm/Cordis bundles). Its generator had
  syntax/indentation corruption, its python/shell scripts were stubs (no execution, static
  report, SQL skeleton only), and it assumed React/Vite while the repo is CRA 5.
- **Value as a skill:** medium–high. It turns the repo's docs/CI gates into a repeatable,
  evidence-producing workflow for window1/window2 agents, adds RAG/memory readiness checks,
  secret scanning, test-matrix generation, safe reporting, and Team Relay handoff.
- **Value of the original "plugin.manifest.json" form:** low — not loadable as DSH plugin.
- **v0.6 Cordis plugin (implemented):** `dsh-plugins/dsh-qa-engineering-suite` is a real DSH
  bundle (`package.json` + `cordis.patch.yml` + built `lib/`) registering the embedded
  `qa-engineering-suite` skill, a prompt section and five side-effect-free tools
  (`qa_stack_snapshot`, `qa_gate_plan`, `qa_profile_review`, `qa_evidence_read`,
  `qa_report_render`). Command execution remains in the host shell/Team Relay with approvals and
  DSH's real sandbox/approval boundary. Install with
  `dsh plugin --profile web add file:<repo>/dsh-plugins/dsh-qa-engineering-suite`.

### RAG/memory readiness observed in structure_project (post Phase 0+1)

`rag_eval_readiness.py --strict` now passes with **0 high-priority gaps**: 63 golden cases
(retrieval with expected sources and answer points, data-quality scans, metrics/summary,
deterministic fallback, ACL/cross-tenant `must_not_contain` fixtures, prompt-injection corpus,
multi-turn memory), recall@k/citation-accuracy/faithfulness/prompt-injection/leakage metrics
with thresholds, CI runs the offline eval and RAG/memory test subset, and production startup
rejects `AI_ALLOW_MOCK=true`. Playwright E2E is now wired into CI via the seeded production-build
`e2e` job (local baseline 8/8 pass, including AI assistant, visitor permissions and
server pagination).

### Phase 2+ follow-ups (2026-12-29, part 2)

- E2E: 8/8 specs including AI assistant, visitor read-only/admin redirect, and server
  pagination/search with `--bulk 60`; seed creates visitor + WPS/welder typo; login rate
  limit configurable (`LOGIN_RATE_LIMIT`, raised in E2E CI); management routes use `AdminRoute`.
- PostgreSQL: migration `f5a6b7c8d9e0` adds `(project_id, id)` indexes; `postgres_explain.py`
  and concurrent `load_test.py` pass locally against PostgreSQL 18 (0.07–0.51 ms EXPLAIN,
  32.6 req/s, max p95 439 ms); new CI `postgres-perf` job; SQLAlchemy 2.1 URL normalized to
  `psycopg2`. Reports: `artifacts/qa/{postgres-explain-report,load-test-report}.json`.
- Server pagination: Material Register, Master Joint List, WPS Register, Welder Register;
  backend filters/order; debounced search; legacy `inspected` status accepted.
- Idempotency: uploads (file SHA-256 hash) and NDT sync routes added; fixed `/sync/all`
  route shadowing.

### Phase 2+ additions (2026-12-29)

- Durable `Idempotency-Key` replay on `POST /api/v1/ai/assistant/chat` (`idempotency_records`
  model + migration `e4f5a6b7c8d9`, replay/409/422/TTL/failure-release tests).
- Seeded E2E stack (`backend/scripts/seed_e2e.py`, `frontend/scripts/serve_build.py`) and CI
  `e2e` job; fixed an `AuthContext` full-reload hydration race found by the authenticated flow.
- Frontend bundle budget (`npm run perf:budget`, 200/250/350 KB gzip budgets) wired into
  `qa_gate --profile full` and CI; API performance smoke (`backend/scripts/perf_smoke.py`,
  p95 budgets) wired into CI `perf`. Baseline in `docs/performance-baseline.md`.
- Hybrid/pgvector retrieval deferred: lexical baseline recall@k=1.0/faithfulness=1.0 on the
  63-case set; revisit only with a measured gap and an ACL-safe experiment.
