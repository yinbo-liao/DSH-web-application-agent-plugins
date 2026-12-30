# Project profile and stack adapters (v0.6)

`qa_gate.py` is profile-driven. A repository describes its stack, check commands and required
dimensions once in `.qa-suite.yml` (JSON-compatible YAML; PyYAML is used if available, otherwise
the JSON subset). Without a profile, the gate derives a detected profile in memory so existing
repositories keep working.

## Quick start

```powershell
# Inspect the stack and write a portable profile (JSON-compatible YAML)
python dsh-plugins/qa-engineering-suite/scripts/qa_gate.py --root . --init

# Validate profile, paths and required dimensions
python dsh-plugins/qa-engineering-suite/scripts/qa_gate.py --root . --doctor

# Dry-run, then execute after approval
python dsh-plugins/qa-engineering-suite/scripts/qa_gate.py --root . --profile quick
python dsh-plugins/qa-engineering-suite/scripts/qa_gate.py --root . --profile quick --run
```

`--force` overwrites an existing `.qa-suite.yml`. `--profile-file` points at another profile.

## Profile shape (version 1)

```json
{
  "version": 1,
  "adapter": "fastapi-react",
  "project": "my-app",
  "runtime": {
    "pythonCandidates": ["backend/venv/Scripts/python.exe", "backend/venv/bin/python", "python3", "python"],
    "env": {
      "passThrough": ["E2E_EMAIL", "E2E_PASSWORD", "E2E_BASE_URL"],
      "set": {}
    }
  },
  "checks": {
    "backend-pytest": {
      "title": "Backend pytest (quick)",
      "dimension": "Functional",
      "command": ["{python}", "-m", "pytest", "tests", "-q"],
      "cwd": "backend",
      "required": true,
      "env": {"ENVIRONMENT": "development"},
      "when": {"pathExists": "backend/tests"}
    }
  },
  "profiles": {
    "quick": {
      "checks": ["secret-scan", "backend-pytest"],
      "requiredDimensions": ["Functional", "Security"]
    }
  }
}
```

### Placeholders

- `{python}` — first usable `runtime.pythonCandidates` entry (relative to root, or executable on PATH).
- `{suite_python}` — Python running `qa_gate.py`.
- `{scripts}` — the suite's `scripts/` directory.
- `{root}` — resolved repository root.

### Check fields

| Field | Meaning |
|---|---|
| `title` | Human label shown in terminal/evidence |
| `dimension` | `Functional`, `Security`, `Reliability`, `UX`, `RAG Memory`, or `Performance` |
| `command` | Argument array executed without a shell where possible (`null` = explicit skip) |
| `cwd` | Working directory relative to the project root |
| `required` | Required checks that fail or are skipped block the gate |
| `env` | Explicit check environment (never inherit secrets by default) |
| `requiresFlag` | `network` or `e2e`; skipped unless `--include-network` / `--include-e2e` |
| `when` | `pathExists`, `pathExistsAll`, `pathExistsAny`, `commandExists`, `nodeMajorIn` |
| `allowNetwork` | Marks a network-dependent check in the report |
| `timeoutSeconds` | Per-check timeout (capped by `--timeout`) |

## Environment safety

The gate does **not** inherit the whole operator environment. It passes only a cross-platform
safe allowlist (`PATH`, `HOME`/`USERPROFILE`, `TEMP`, `SYSTEMROOT`, `CI`, etc.), profile
`runtime.env.passThrough` names, profile `runtime.env.set` values and per-check `env` values.
Secret-shaped output and literal secret-like values are redacted; logs are capped at 200,000
characters.

## Adapters

`--init` detects `fastapi-react`, `fastapi`, `django`, `express`, `next`, `vue`, or `generic` and
drafts checks accordingly. Detection is a starting point: review the generated file, add your
real lint/typecheck/test/migration commands, and keep only required checks you actually intend
to enforce. `--doctor` warns about missing paths, cwd directories and commands.

## Required dimensions and the verdict policy

Each profile lists `requiredDimensions`. `render_report.py` (and the Cordis
`qa_evidence_read` tool) enforce them:

- a failing required dimension → **FAIL**;
- a missing/blocked/not-run required dimension → **CONDITIONAL** (never PASS);
- all required dimensions passed → **PASS** (unless a high/critical finding or override says otherwise).

Performance artifacts (`artifacts/qa/perf-report.json`, `load-test-report.json`,
`postgres-explain-report.json`) are merged as checks before the verdict is computed.

## Task verification (v0.7)

For Team Relay / `task-inputs` work, use `scripts/qa_task_verify.py`:

```powershell
# Read .teamrelay/tasks/T-002.md or task-inputs/SEC-001-{spec,acceptance,checks,scope}
python scripts/qa_task_verify.py --root . --task T-002            # dry-run plan
python scripts/qa_task_verify.py --root . --task T-002 --run \
  --report-file .teamrelay/reports/T-002-candidate.json --json
```

It parses acceptance criteria, required checks and write scope; runs task checks (plus an optional
`--profile`), enforces changed files against write scope (ignoring `.teamrelay/**`,
`.qa-evidence/**`, `artifacts/qa/**` by default), writes `qa-task-evidence-v1` evidence with
per-check logs and SHA-256 hashes, and emits a report-template-compatible relay report. Network
and E2E task checks require `--include-network` / `--include-e2e`. Acceptance criteria remain
`unverified` for coordinator sign-off; scope violations force FAIL and skipped required checks
force CONDITIONAL. Exit codes: `0` dry-run/PASS, `1` FAIL, `2` CONDITIONAL.

## Self-contained evidence (v0.7)

`scripts/assemble_evidence.py` merges `artifacts/qa/{perf-report,load-test-report,postgres-explain-report}.json`
into the gate report with `sourceSha256`/timestamps and writes `artifacts/qa/merged-evidence.json`
(`render_report.py` also writes `merged-evidence.json` next to its HTML/JSON report). Feed that
merged file to the Cordis `qa_evidence_read`/`qa_report_render` tools so they compute the same
required-dimension verdict as `render_report.py`. Invalid supplemental artifacts become failed
checks; they are never silently ignored.

## Evidence schema

`report.json` carries `schemaVersion: "qa-evidence-v1"`, suite version, profile source/hash,
git commit + dirty flag, required dimensions, per-check dimension/status/timing and a SHA-256 of
each evidence log. The machine-readable schemas live in `schemas/`.
