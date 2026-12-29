# Security, evidence and release handoff

## Security gates

| Gate | How | Pass rule |
|---|---|---|
| Secret scan | `python scripts/scan_secrets.py --root <repo>` | no high-confidence secrets; `.env` files not committed; output redacted |
| Python dependency audit | `python -m pip-audit -r backend/requirements.txt --strict --desc on` | exit 0 (CI `security` job) |
| npm production audit | `cd frontend && npm audit --omit=dev --audit-level=high` | exit 0 (CI `security` job) |
| SAST/CodeQL | CI CodeQL (`python`, `javascript-typescript`) | no new critical/high |
| Authz negative tests | `backend/tests/test_authorization.py` + tenant isolation tests | exit 0 |
| Startup fail-fast | `tests/test_security_startup.py` | exit 0 |
| Rate limits/lockout/revocation | `test_rate_limit.py`, `test_login_lockout.py`, `test_token_lifecycle.py` | exit 0 |
| Compose/edge config | `docker compose config`; review `nginx.conf`, CSP/TLS, `ALLOWED_HOSTS`/CORS | review + evidence |
| Threat model | `docs/threat-model.md` (own doc, no secrets) | reviewed and scoped to change |

## Safe-run rules

- Dry run is the default. Never run `--run` without operator approval.
- Allowlist only commands the suite defines; no arbitrary model-supplied command execution.
- Network/Docker/Postgres/e2e are opt-in (`--include-network`, `--include-e2e`, explicit DB).
- Evidence directory only (`.qa-evidence/<utc-run-id>/`); no product code or git changes.
- Redact secrets in console output and logs; do not tar `.env` or credential files.

## Evidence record (aligned with `dsh-fullstack-engineer`)

Each check in `report.json` contains:

```json
{
  "id": "backend-pytest",
  "required": true,
  "status": "passed",
  "command": ["python", "-m", "pytest", "tests", "-q"],
  "cwd": "backend",
  "exitCode": 0,
  "durationMs": 17190,
  "evidencePath": ".qa-evidence/20261228T123000Z/backend-pytest.log",
  "detail": null
}
```

`status` is one of `planned` (dry run), `passed`, `failed`, `skipped`. A skipped required gate
must carry a reason and must not be reported as passed.

## Team Relay mapping

For a task in `.teamrelay` (window1 developer / window2 coordinator):

1. Run `qa_gate.py --profile quick --run --json` (or `full` with approval).
2. Read `.qa-evidence/<run>/report.json`.
3. Put each executed check into the task report JSON:

```json
{
  "checks": [
    {
      "command": "cd backend && python -m pytest tests -q",
      "exitCode": 1,
      "evidence": ".qa-evidence/20261228T123000Z/backend-pytest.log"
    }
  ]
}
```

4. Nonzero exit codes trigger the relay's automatic correction cycle. Do not submit a passing
   report with a failed/skipped required gate; record `block` with the exact missing dependency
   (Docker not running, Node version, missing seed fixture).
5. The coordinator independently reruns or inspects evidence; self-reported scores are not
   verification.

## DSH full-stack plugin compatibility

`dsh-fullstack-engineer` exposes `fullstack_plan`, `fullstack_goal`, `fullstack_evaluate`,
`fullstack_compare`, `fullstack_ux_review`, `fullstack_security_review`,
`fullstack_rag_blueprint`, `fullstack_subagent_plan`, `fullstack_gate`. Use this suite's report
entries as evidence names for `fullstack_evaluate`/`fullstack_gate`; the plugin records but does
not verify evidence, so keep CI/coordinator verification independent.

## Release checklist

- [ ] All required gates ran on the release commit; no `planned`/`not_run` required gates.
- [ ] Coverage floor (55%) met; no lowered thresholds.
- [ ] Migrations proven on fresh PostgreSQL (CI `migrations` job) and rollback documented.
- [ ] Frontend typecheck/build/unit/axe pass; authenticated E2E pass or explicitly blocked.
- [ ] Secrets/dependency scans clean or accepted with owner + expiry.
- [ ] Evidence paths + commit SHA + tool versions captured; report archived with the release.
