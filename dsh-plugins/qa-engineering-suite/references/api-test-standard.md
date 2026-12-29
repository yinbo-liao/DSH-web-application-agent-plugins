# API Test Standard — FastAPI (structure_project)

Route coverage is derived from `backend/app/routes/*` and `openapi.json`; current contract tests
live in `backend/tests/test_openapi_contract.py` and auth/tenant tests in
`tests/test_authorization.py`.

For each endpoint / feature change:

| Case family | Required cases | Example |
|---|---|---|
| Happy path | valid auth + role + schema; response model fields/types | create/list/get inspection |
| Validation | missing required, wrong type, unknown field, empty/oversized payload | 422 envelope, field names stable |
| AuthN | missing/invalid/expired token, revoked `ver` token | 401; `POST /logout` revokes |
| AuthZ / RBAC | wrong role (visitor vs editor vs admin), project not assigned | 403; admin allowed |
| Tenant isolation | user from project B accessing project A resources; AI/RAG retrieval too | 403/404; no record leakage |
| Existence/conflict | 404 not found, 409 duplicate/unique constraint, stale update | material piece mark, joint tuple |
| Idempotency / concurrency | repeated POST with same key; parallel writes; race on unique key | no duplicate rows / stable conflict |
| Pagination/filter/sort | default `limit=1000`, max 5000, `skip`, invalid params | contract pins current defaults |
| Uploads | CSV/XLSX size, MIME/magic, row caps, macro rejection, malformed encoding | 400/413 with safe message |
| Error envelope | consistent error shape; no stack traces/secrets | JSON details only |
| AI/RAG | read-only tools, citations, fallback when no key, rate limit, prompt injection, memory isolation | see `rag-memory-evaluation.md` |
| Reliability | timeout/upstream failure → 502/fallback; DB failure on readiness | deterministic behaviour |

Test implementation rules:

- Use `backend/tests/conftest.py` fixtures (`client`, `db_session`, `make_user`,
  `make_project`); each test must be independent and leave no global state; clear RAG/data-quality
  caches where relevant.
- Prefer asserting exact paths/schemas/status codes and side effects; no real network; monkeypatch
  upstream calls.
- Every bug fix adds a failing regression test first; every new route adds authz negative tests
  and OpenAPI contract coverage.
- Record command + exit code + evidence path in the Team Relay report (see
  `security-evidence.md`).
