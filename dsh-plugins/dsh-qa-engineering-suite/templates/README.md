# Project profile templates

Copy a template to the project root as `.qa-suite.yml` (or run
`python dsh-plugins/qa-engineering-suite/scripts/qa_gate.py --root . --init` to generate a
detected profile), then edit commands/cwd/required dimensions to match the repository.

| Template | Adapter | Notes |
|---|---|---|
| `qa-suite.fastapi-react.yml` | `fastapi-react` | FastAPI app/tests/requirements + React frontend, Alembic, Playwright, bundle budget |
| `qa-suite.generic.yml` | `generic` | Minimal starting point: stack check, secret scan, Python/Node placeholders |
| `checks/structure-project-checks.md` | any | Roadmap-task check templates (authz matrix, query counts, upload hardening, HTTP headers, axe, backup drill) |
| `scripts/check_http_headers.py` | any | Stdlib-only read-only HTTP security-header checker (CSP/nosniff/frame/referrer/permissions) |

`.qa-suite.yml` is JSON-compatible YAML. Add your real lint/typecheck/test/migration commands;
keep `requiredDimensions` honest (missing measurements are `not_run`, never pass).

The reference implementation scripts (`seed_e2e.py`, `load_test.py`, `postgres_explain.py`,
`perf_smoke.py`, `serve_build.py`, `check_bundle.js`) remain in the application repository as
examples to adapt; the plugin embeds the generic suite scripts under `skill/scripts/`.
