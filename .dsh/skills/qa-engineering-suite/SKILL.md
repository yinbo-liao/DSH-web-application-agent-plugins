---
name: qa-engineering-suite
description: "Quality-gate router and safe dry-run QA scripts for FastAPI + PostgreSQL + React/Vite repositories, tailored to the MPDMS structure_project. Use when planning, running, or evidencing backend, database, frontend, security, or release gates before review, Team Relay submission, or deployment."
whenToUse: "Use when asked for QA gates, pre-merge checks, baseline verification, release evidence, test strategy, or a quality review of a FastAPI/PostgreSQL/React change in this workspace."
metadata:
  version: "0.7.0"
  kind: "dsh-skill-bundle + cordis-plugin-source"
  stack: "FastAPI/Django/Express/Next/Vue + PostgreSQL/SQLite + React/Vite (adapter-driven)"
---

# QA Engineering Suite

A routing skill plus read-only/safe-dry-run QA automation for the MPDMS stack in
`structure_project` (FastAPI + SQLAlchemy/Alembic + PostgreSQL + React/CRA + MUI + Playwright).

This repository ships two distributions of the same content:

1. **DSH skill bundle** (`qa-engineering-suite.zip` / `.dsh/skills/qa-engineering-suite/`).
   DSH discovers it when the folder is placed under `<project>/.dsh/skills/`,
   `<project>/.agents/skills/`, or `~/.dsh/skills/` (`plugin.manifest.json` is informational
   metadata only).
2. **Cordis plugin** (`dsh-plugins/dsh-qa-engineering-suite/`, v0.7.0): an installable DSH
   bundle (`package.json` + `cordis.patch.yml`) that registers this skill via
   `ctx.skills.register(...)`, adds a concise system-prompt section and exposes six
   side-effect-free planning/evidence tools (including `qa_task_review`). Install it with
   `dsh plugin --profile web add file:<repo>/dsh-plugins/dsh-qa-engineering-suite`.

Scripts and references still execute through the host shell/approvals; read-only tools never
read files, execute commands or call the network.

## Operating rules (non-negotiable)

1. **Dry run first.** `scripts/qa_gate.py` never executes project commands unless `--run` is
   passed. Show the planned commands and get operator approval before `--run`.
2. **No network by default.** `pip-audit`, `npm audit`, Playwright downloads, and Docker pulls
   require explicit `--include-network` / `--include-e2e` flags and approval.
3. **No auto-fix, no destructive commands.** The suite reads, runs documented checks, and writes
   evidence only under `.qa-evidence/<run-id>/`. It never edits product code, tests, migrations,
   `state.json`, or git history.
4. **Evidence or it did not happen.** A gate is `pass` only when its command actually ran with
   exit code 0 and its output/evidence file is recorded in `report.json`.
5. **Never print secrets.** `scan_secrets.py` reports file/line/rule with values redacted.
   Do not paste `.env`, credential files, or API keys into chat or evidence logs.
6. **Respect the real toolchain.** Structure_project currently uses **CRA (`react-scripts` 5)**,
   not Vite; Node 18–20 is required (the npm 11 lockfile needs Node ≥20.17/npm 11). The suite
   reports this mismatch instead of assuming Vite.

## Route the task

| Need | Read | Run |
|---|---|---|
| Project profile / stack adapter / doctor | `references/project-profile.md` | `qa_gate.py --init`, `--doctor`; `.qa-suite.yml` |
| Task acceptance, required checks, write scope, Team Relay report | `references/task-verification.md` | `qa_task_verify.py --task <id>`; `--run --report-file ...` |
| Self-contained merged evidence for plugin/report alignment | `references/project-profile.md` | `assemble_evidence.py`; `render_report.py` writes `merged-evidence.json` |
| Backend/FastAPI tests, syntax, coverage, authz, OpenAPI contract | `references/backend-fastapi.md` | `python scripts/qa_gate.py --profile quick` then `--run` |
| PostgreSQL/Alembic migrations, constraints, indexes, Compose DB wiring | `references/postgresql.md` | `python scripts/qa_gate.py --profile full --run` (Postgres Docker/migrations optional) |
| React/CRA/Vite build, typecheck, Jest, axe, Playwright, bundle checks | `references/frontend-react.md` | `python scripts/qa_gate.py --profile full --run` |
| Security & reliability audit (authz/tenant, SSRF, uploads, timeouts, transactions, probes, observability) | `references/security-reliability.md` | `--profile security`; see also `references/security-evidence.md` |
| API test design & negative/authz/concurrency matrix | `references/api-test-standard.md` | `scripts/generate_test_matrix.py --spec <file>` |
| UI E2E/a11y standard for CRA/Playwright | `references/ui-e2e-standard.md` | `--profile full` (or `--include-e2e --run`) |
| RAG & memory evaluation (BM25/LangGraph/memory/eval harness, ACL/prompt-injection) | `references/rag-memory-evaluation.md` | `--profile rag --run`; `scripts/rag_eval_readiness.py --json` |
| UX states, WCAG, Web Vitals, API/DB/RAG performance budgets | `references/ux-performance-budget.md` | `frontend/npm run perf:budget`; `backend/scripts/perf_smoke.py --iterations 10`; `scripts/render_report.py` |
| Secrets/dependency scans, release evidence schema, Team Relay handoff | `references/security-evidence.md` | `python scripts/scan_secrets.py`; `--profile security --include-network --run` |
| Seeded E2E/perf stack, idempotent retries, durable `Idempotency-Key` | `references/ui-e2e-standard.md`, `references/security-reliability.md` | `backend/scripts/seed_e2e.py`; `frontend/scripts/serve_build.py`; `POST /api/v1/ai/assistant/chat` with `Idempotency-Key` |
| Test matrix / checklist from a feature spec | — | `python scripts/generate_test_matrix.py --spec docs/feature-spec.md` |
| Rule-based PostgreSQL seed SQL skeleton (dry-run only) | `references/postgresql.md` | `python scripts/seed_postgres_rules.py` |
| HTML/JSON quality-gate report | — | `python scripts/render_report.py --gate-report .qa-evidence/<run>/report.json` |
| Detect stack drift before choosing gates | `scripts/check_stack.py` | `python scripts/check_stack.py --json` |

## Scripts

| Script | Purpose |
|---|---|
| `scripts/qa_gate.py` | Profile-driven, dry-run-by-default gate orchestrator (v0.6). `--profile quick\|full\|security\|e2e\|rag`, `--root <repo>`, `--profile-file`, `--init [--force]`, `--doctor`, `--run`, `--json`, `--include-network`, `--include-e2e`, `--evidence-dir`, `--timeout`. Writes schema-versioned `report.json` + `report.md` + per-check logs with SHA-256 hashes. |
| `scripts/qa_profile.py` | Project profile loader/validator (`schemas/qa-suite-profile.schema.json`), adapter detection (`fastapi-react`, `fastapi`, `django`, `express`, `next`, `vue`, `generic`), token resolution, minimal environment allowlist and output redaction helpers. |
| `scripts/qa_task_verify.py` | Task/Team Relay verifier: parses task/acceptance/checks/write-scope, runs required checks without a shell where possible, enforces changed-file scope after checks, writes `qa-task-evidence-v1` + relay-shaped report. Dry-run default. |
| `scripts/qa_evidence.py` / `scripts/assemble_evidence.py` | Merge supplemental perf/load/explain artifacts into self-contained `qa-evidence-v1` with source SHA-256/timestamps so plugin tools and `render_report.py` agree. |
| `scripts/check_stack.py` | Read-only stack detector: Python/FastAPI/Alembic, PostgreSQL Compose env, React CRA vs Vite, Node engine, CI workflows, DSH skill roots. |
| `scripts/scan_secrets.py` | Read-only secret scan of tracked/untracked project files with redacted output; flags `.env` files and key-shaped tokens. |
| `scripts/rag_eval_readiness.py` | Read-only RAG/memory eval readiness: golden-set size/ACL/prompt-injection cases, eval metrics, cross-project & memory isolation tests, CI wiring, `AI_ALLOW_MOCK` risk. |
| `scripts/generate_test_matrix.py` | Deterministic test matrix + checklist from a markdown/JSON feature spec; writes `artifacts/qa/test-matrix.json` + `test-checklist.md`. |
| `scripts/seed_postgres_rules.py` | Dry-run-only PostgreSQL seed SQL skeleton; refuses production-looking DB URLs; never executes SQL. |
| `scripts/render_report.py` | Safe HTML/JSON quality-gate report from gate evidence or custom results; enforces required dimensions (failing required dimension → FAIL; missing/not_run → CONDITIONAL); escapes output. `--require-dimensions` overrides the profile list. |
| `scripts/qa_gate.sh` / `.ps1` | Thin wrappers around `qa_gate.py`. |

Typical flow:

```powershell
# 0. Create/validate the project profile (.qa-suite.yml, JSON-compatible YAML)
python dsh-plugins\qa-engineering-suite\scripts\qa_gate.py --root . --init
python dsh-plugins\qa-engineering-suite\scripts\qa_gate.py --root . --doctor

# 1. Inspect what the suite sees
python dsh-plugins\qa-engineering-suite\scripts\check_stack.py --json

# 2. Dry run (no project commands executed)
python dsh-plugins\qa-engineering-suite\scripts\qa_gate.py --profile quick

# 3. Execute after approval
python dsh-plugins\qa-engineering-suite\scripts\qa_gate.py --profile quick --run --json

# 4. Full local-gate pass (no network / no e2e)
python dsh-plugins\qa-engineering-suite\scripts\qa_gate.py --profile full --run
```

New projects should edit `.qa-suite.yml` after `--init`: replace detected placeholder commands
with the project's real test/build/lint commands and keep `requiredDimensions` honest.

Read the generated `report.json` path from stdout (default `.qa-evidence/<utc-timestamp>/`).

## Workflow phases (aligned with the QA suite brief)

1. **Context & stack** — `check_stack.py`; read `CLAUDE.md`/docs; record versions and known
   mismatches (e.g., CRA vs Vite; host Node 24 vs CRA 18–20).
2. **Requirements & risk** — extract features/acceptance from the spec; produce risk register
   across security, reliability, UX, RAG memory, performance; label assumptions.
3. **Test design** — `generate_test_matrix.py --spec <file>`; checklists for API & UI standards.
4. **Security & reliability audit** — `references/security-reliability.md` + gates/tests.
5. **RAG memory evaluation** — `--profile rag --run` + `rag_eval_readiness.py`; golden set,
   ACL pre-filtering, citations/groundedness, memory isolation/summary, prompt injection, latency.
6. **UX & performance budgets** — `references/ux-performance-budget.md`; measure on production
   build/test stack; record p95/p99, Web Vitals, bundle sizes, EXPLAIN.
7. **Deterministic seed & E2E/perf** — `seed_postgres_rules.py` (dry-run SQL only);
   Playwright against build; k6/Locust against a disposable test stack.
8. **Quality gate report** — `render_report.py` → `artifacts/qa/quality-gate-report.html`
   plus JSON with verdict, dimensions, checks, findings, commit. Missing measurement is
   `not_run`, never pass.

## Artifacts

- Evidence: `.qa-evidence/<utc-run-id>/{report.json,report.md,<check>.log}`
- Generated QA artifacts: `artifacts/qa/{test-matrix.json,test-checklist.md,seed-data.sql,quality-gate-report.html,quality-gate-report.json}`
- The suite never writes to product code, migrations, `.teamrelay/state.json`, or git history.

## Using the result with Team Relay and the full-stack plugin

- **Team Relay (window1 developer / window2 coordinator):** run the suite in the developer
  window; copy `.qa-evidence/<run>/report.json` into the task report `checks` list (one entry
  per executed check with command, exitCode, evidence path). Only submit a passing report when
  the checks you claim actually passed; record a block when a required tool/DB/network is
  unavailable instead of inventing evidence.
- **`dsh-fullstack-engineer` plugin:** treat `report.json` entries as evidence records for
  `fullstack_evaluate` / `fullstack_gate`; remember the plugin records but does not verify
  evidence — this suite is the producer, the coordinator/person is the independent verifier.
- **Do not weaken gates** to make a report green. Fix the cause, mark `not_run` with a reason,
  or block.

## Limitations

- The suite is a local **evidence producer**, not an OS security boundary or CI replacement.
  Execution isolation/sandboxing still belongs to DSH approvals and CI containers.
- The Cordis plugin's six tools are deterministic and side-effect-free; they plan, validate and
  review task/evidence inputs but do not execute commands, read the repository, mutate Team Relay
  state or verify logs independently. Acceptance criteria always require coordinator sign-off.
- Task checks containing unquoted pipes/redirects or multiple commands are reported as manual
  skipped checks (CONDITIONAL) instead of being executed through a shell.
- Static gate lists can drift from the repo; run `--doctor`/`check_stack.py` and update the
  profile/references when the stack or CI changes.
- Required-dimension enforcement downgrades missing measurements to `CONDITIONAL`; it does not
  fabricate evidence. A coordinator/CI must independently verify logs when that matters.
