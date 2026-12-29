# Backend gates — FastAPI + SQLAlchemy

Repository target: `structure_project/backend` (FastAPI, SQLAlchemy 2, Alembic, pytest).
Current baseline evidence: `docs/baseline-report.md` (153 pass + 1 pre-existing FastAPI 0.169
lazy-router failure on 2026-12-28; fresh venv; coverage floor 55% in CI).

## Required gates

| Gate | Command (from repo root) | Pass rule | Notes |
|---|---|---|---|
| Syntax | `python -m py_compile backend/app/*.py backend/app/routes/*.py backend/app/models.py` | exit 0 | Use `backend\venv\Scripts\python.exe` when present. |
| Pytest (quick) | `cd backend && python -m pytest tests -q` | exit 0 | `pytest.ini` already sets `-q`; add `-o addopts=` to see the summary line. |
| Coverage ratchet | `cd backend && python -m pytest tests -q --cov=app --cov-report=term-missing --cov-fail-under=55` | exit 0, coverage ≥ floor | Raise the floor only with evidence; never lower it to pass. |
| OpenAPI contract | included in `tests/test_openapi_contract.py` | exit 0 | Pins paths, auth response schema, pagination defaults/max, unique operation IDs. |
| Authz negative matrix | `tests/test_authorization.py` + auth/tenant tests | exit 0 | Prefer `ensure_project_access` / `get_user_project_ids`; no legacy `assigned_projects` membership checks. |
| Health/auth/startup | `tests/test_health_and_auth.py`, `test_security_startup.py`, `test_rate_limit.py`, `test_login_lockout.py`, `test_token_lifecycle.py` | exit 0 | Runtime security gates (startup fail-fast, lockout, rate limits, token revocation). |
| Dependency audit (network) | `python -m pip-audit -r backend/requirements.txt --strict --desc on` | exit 0 | Opt-in (`--include-network`); requires `pip-audit`. CI already runs it. |

## Known failure to classify honestly

`tests/test_authorization.py::test_duplicate_bulk_update_route_is_removed` fails on the current
unpinned `fastapi>=0.104.0` (0.169.1 stores lazy `_IncludedRouter` in `app.routes`). Do not
report this as a new regression and do not hide it: pin FastAPI (and lock the environment) or
update the route-introspection test in a scoped task. Baseline evidence is recorded in
`docs/baseline-report.md`.

## Env for local test runs

```text
DB_TYPE=sqlite
ENVIRONMENT=development
SECRET_KEY=qa-test-secret-key            # test-only value, never a real secret
DEFAULT_ADMIN_PASSWORD=admin123
ALLOWED_HOSTS=testserver,localhost,127.0.0.1
```

Never write real credentials to `.env` or evidence logs. Pass these as process env vars in the
runner; `qa_gate.py` does not persist them.

## Review checks that tests cannot prove alone

- Project isolation on every list/get/mutation route (admin sees all; others assigned only).
- Upload limits, MIME/magic validation, macro rejection, row caps.
- Startup fail-fast for missing `SECRET_KEY`, CORS/hosts misconfiguration.
- `/metrics` auth + Prometheus text; `/health` liveness vs `/ready` (DB check).
- Structured logging with correlation IDs; no secrets in logs.
