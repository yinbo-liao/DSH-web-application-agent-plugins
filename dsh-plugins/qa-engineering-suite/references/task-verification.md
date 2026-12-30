# Task verification, write scope and Team Relay handoff (v0.7)

`scripts/qa_task_verify.py` turns a Team Relay task or `task-inputs` bundle into repeatable
evidence and a relay-report-shaped JSON file. It is read-only with respect to product code
and `.teamrelay` state; default mode is dry-run.

## Sources it accepts

- `.teamrelay/tasks/<id>.md` (`--task T-002`, or a direct path):
  sections `Objective`/`Brief`, `Acceptance criteria`, `Required verification`/`Required checks`,
  `Write scope`.
- `task-inputs/<id>-spec.md` + `<id>-acceptance.txt`, `<id>-checks.txt`, `<id>-scope.txt`
  (`--task SEC-002` or a direct `*-spec.md` path).

## Commands

```powershell
# Dry run: parse task, required checks, write scope, current changed files; executes nothing.
python dsh-plugins\qa-engineering-suite\scripts\qa_task_verify.py --root . --task T-002

# Execute task checks + write-scope enforcement and write evidence + relay report.
python dsh-plugins\qa-engineering-suite\scripts\qa_task_verify.py --root . --task T-002 `
  --run --report-file .teamrelay\reports\T-002-candidate.json --json

# Optional broader gate profile checks in addition to task checks:
... --task T-002 --profile quick --run
```

Flags: `--base-ref` (git ref for changed-file diff, default `HEAD`), `--scope-ignore` (extra
glob), `--no-scope-check`, `--include-network`, `--include-e2e`, `--evidence-dir`,
`--report-file`, `--revision`, `--timeout`, `--profile-file`.

## What it does

1. **Parses** acceptance criteria, required verification commands, and write-scope patterns.
2. **Parses task checks without a shell** where possible: supports `cd <dir>; <command>` and a
   single executable command; substitutes the profile's resolved Python for `python`/`python3`;
   rejects unquoted shell pipes/redirects and multi-command lines as `manual`/skipped rather
   than executing unpredictably. Network/E2E checks require explicit flags.
3. **Runs checks** (with `--run`) using the suite's minimal environment allowlist, redaction,
   timeouts and per-check logs/SHA-256.
4. **Enforces write scope after checks run** (checks can create/modify files): changed files come
   from `git diff --name-only <base-ref>` + untracked files; `.teamrelay/**`, `.qa-evidence/**`,
   `artifacts/qa/**`, the evidence directory and the relay report path are ignored by default.
   Scope supports file paths, directory prefixes (`backend/tests/`), and `*`/`**` globs.
5. **Emits** `qa-task-evidence-v1` (`task-report.json` + `task-report.md`) and, with
   `--report-file`, a report matching `.teamrelay/report-template.json`
   (`taskId`, `revision`, `summary`, `changedFiles`, `checks`, `blockers`, `risks`).

## Verdict rules and exit codes

- **FAIL** (`exit 1`): any check failed or any write-scope violation.
- **CONDITIONAL** (`exit 2`): required check skipped/manual/not run, no task checks, or
  missing evidence; acceptance criteria still need coordinator sign-off.
- **PASS** (`exit 0`): all required task checks passed and changed files are within scope.
- Dry-run returns `0` with `verdict: PLANNED`.

Acceptance criteria are listed as `unverified` with `coordinatorReviewRequired`; automated
checks cannot prove subjective acceptance. The plugin tool `qa_task_review` performs the same
scope/coverage/verdict logic on caller-supplied inputs without filesystem or git access.

## Recommended Team Relay handoff

1. Developer runs `qa_task_verify.py --task <id>` (dry-run), then `--run --report-file ...`.
2. Developer reviews `blockers`/`risks` and submits the relay report via `relay.mjs submit`.
3. Coordinator independently verifies with `relay.mjs`/git diff and, when needed, reruns the
   checks or the merge/report scripts; the verifier does not mutate relay state or approve work.
4. If the task's task-file checks differ from the project profile, prefer the task checks for
   acceptance and use `--profile` for extra regression coverage.
