# Database gates — PostgreSQL + Alembic

Repository target: `structure_project/backend` (Alembic history, SQLAlchemy models) and
`docker-compose.yml` / `deploy/docker-compose.yml`.

## Configuration facts to verify

- The app selects its engine from `DB_TYPE` (`sqlite` default, `postgres` for PostgreSQL);
  `USE_SQLITE` is **not** read by the app. Compose files must set `DB_TYPE=postgres`.
- Production should set `RUN_STARTUP_BOOTSTRAP=false` and run `alembic upgrade head` before
  uvicorn. Runtime `ALTER TABLE` paths must not run in production.
- `alembic/env.py` reuses `app.database.DATABASE_URL`, so migration and app resolve the same DB.
- Composite uniqueness (examples): material register `(project_id, piece_mark_no)`, master
  joint list `(project_id, draw_no, system_no, line_no, spool_no, joint_no)`, NDT keys.
- PostgreSQL identifier limit is 63 chars; generated constraint/index names must stay ≤ 63
  (covered by tests).
- SQLite-only batch mode is used only when `DB_TYPE=sqlite`.

## Gates

| Gate | Command | Pass rule | Notes |
|---|---|---|---|
| Metadata drift (no DB write) | `cd backend && alembic check` | "No new upgrade operations detected" | Needs importable app + configured DB URL; run in `--profile full`. |
| Offline SQL render | `cd backend && alembic upgrade head --sql` | exit 0, expected enum/types/tables | Read-only; safe without a running PostgreSQL. |
| Fresh-database migration (CI) | PostgreSQL 16 service → `alembic upgrade head` → inspect tables vs `Base.metadata` | all application tables present | `.github/workflows/deploy.yml` `migrations` job owns this; replicate only when a Postgres is available (Docker opt-in). |
| Downgrade/upgrade check | `alembic downgrade base` then `alembic upgrade head` on a **throwaway** DB | exit 0 | Destructive: only on a disposable database; never on dev/prod data. |
| Compose wiring | `docker compose config` (root and `deploy/`) | exit 0 | Client-side check; no Docker engine required. Requires Docker CLI. |
| Index/constraint review | model review + `alembic check` | matches migration | Audit common filters (`project_id`, dates, status, NDT type); no duplicate indexes. |
| SQLite → PostgreSQL parity | `tests/test_migrations.py` + fresh migration job | exit 0 | Preserve IDs/relationships in data migration scripts. |

## Safety

- Do not run downgrade/upgrade or migration scripts against a real database as part of QA.
- Do not commit `*.db`, dumps, or `.env`; Postgres passwords stay in env/secrets.
- Backups/restore rehearsal and WAL/archive policy belong to deployment evidence, not this local
  dry-run suite.
- When PostgreSQL/Docker is unavailable, report the gate as `not_run` with the exact reason; a
  missing database is never a pass.
