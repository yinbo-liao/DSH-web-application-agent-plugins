# structure_project check templates (v0.7)

Add these checks to the project `.qa-suite.yml` `checks` map and select them from profiles
once the referenced tests/scripts exist. They turn roadmap items from `docs/relay-task-breakdown.md`
into repeatable evidence; adjust paths to match the final implementation.

| Roadmap item | Suggested check id / dimension | Command template | Notes |
|---|---|---|---|
| AUTHZ-001 | `authz-matrix` / Security | `["{python}", "-m", "pytest", "tests/test_authorization.py", "tests/test_authorization_matrix.py", "-q"]` | Run once `test_authorization_matrix.py` is added |
| PERF-004 / PERF-005 | `query-count` / Performance | `["{python}", "-m", "pytest", "tests/test_query_counts.py", "-q"]` | Test records SQLAlchemy statement counts |
| SEC-004 | `upload-hardening` / Security | `["{python}", "-m", "pytest", "tests/test_upload_hardening.py", "-q"]` | Oversize, wrong magic, `.xlsm`, row cap |
| SEC-002 / SEC-005 | `http-security-headers` / Security | `["{python}", "templates/scripts/check_http_headers.py", "--url", "http://127.0.0.1:5000/", "--json"]` | Copy the template script into the project or run against local stack |
| SEC-002 | `nginx-tls-config` / Security | `["docker", "compose", "--profile", "tls", "config"]` | Complements `compose-config`; needs docker CLI |
| SEC-003 | `csrf-auth-tests` / Security | `["{python}", "-m", "pytest", "tests/test_auth_cookies.py", "-q"]` | Plus Playwright login spec |
| REL-002 | `idempotency-race` / Reliability | `["{python}", "-m", "pytest", "tests/test_idempotency_flows.py", "tests/test_idempotency_concurrency.py", "-q"]` | Add concurrency test file |
| UX-002 | `inline-edit-conflict` / Functional | `["{python}", "-m", "pytest", "tests/test_inline_edit_conflicts.py", "-q"]` | Backend 409/version tests |
| UX-005 | `axe-e2e` / UX | `["npx", "playwright", "test", "e2e/accessibility.spec.ts"]` | Requires `@axe-core/playwright` + seeded stack |
| REL-005 | `backup-drill` / Reliability | manual/opt-in script under `scripts/` (pg_dump/restore into disposable container) | Run only against a disposable test DB |

Example check definition to merge into `.qa-suite.yml`:

```json
{
  "authz-matrix": {
    "title": "Authorization role/assignment matrix",
    "dimension": "Security",
    "command": ["{python}", "-m", "pytest", "tests/test_authorization.py", "tests/test_authorization_matrix.py", "-q"],
    "cwd": "backend",
    "required": true,
    "env": {"DB_TYPE": "sqlite", "ENVIRONMENT": "development", "SECRET_KEY": "qa-test-secret-key", "DEFAULT_ADMIN_PASSWORD": "admin123", "ALLOWED_HOSTS": "testserver,localhost,127.0.0.1"}
  }
}
```

Use `qa_task_verify.py --task <ID>` to run the task's required checks and check write scope; use
`assemble_evidence.py` + `render_report.py` for release/gate verdicts.
