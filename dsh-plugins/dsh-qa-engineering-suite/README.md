# dsh-qa-engineering-suite

Real DeepSeek Harness **Cordis plugin** (v0.7.0) for the QA Engineering Suite. It embeds the
`qa-engineering-suite` skill, contributes a concise QA prompt section, and exposes six
deterministic, side-effect-free tools for planning, task review and evidence policy.

> Command execution, filesystem access, network and log verification stay with the host
> shell/CI, DSH approvals and the sandbox. The plugin tools never read files, execute
> processes or call the network.

## Install

The package declares `dsh.bundle.patch` (`cordis.patch.yml`), so it installs like any DSH
bundle from a local checkout or Git:

```powershell
# local checkout (built lib/ and embedded skill/ are committed)
dsh plugin --profile web add file:D:/path/to/DSH-web-application-agent-plugins/dsh-plugins/dsh-qa-engineering-suite
```

The plugin package lives in a subdirectory of the repository, so a plain `git+...` install of
the repository root is not a valid bundle root. Use `npm pack`/publish the package or a local
`file:` path (or a git URL that supports package subdirectories). After adding it,
reload/restart the profile. Verify the bundle is listed and the skill catalog includes
`qa-engineering-suite`.

The skill-only distribution remains available as `qa-engineering-suite.zip` /
`.dsh/skills/qa-engineering-suite/` for agents that do not load Cordis plugins.

## What it registers

| Surface | Details |
|---|---|
| **Embedded skill** | `qa-engineering-suite` via `ctx.skills.register(...)` (optional `skills` service; plugin still loads without it). Content comes from bundled `skill/SKILL.md`; `resourceBase` points at `skill/` (references, scripts, schemas). |
| **Prompt section** | `qa-engineering-suite:playbook` (order 950): dry-run/approval workflow, profile-driven gates, evidence policy and redaction rules. |
| **Tools** | `qa_stack_snapshot`, `qa_gate_plan`, `qa_profile_review`, `qa_task_review`, `qa_evidence_read`, `qa_report_render`. Each is pure/deterministic and returns JSON plus Markdown rendering. |
| **Config** | `prompt`, `embeddedSkill`, per-tool booleans (`taskReview` added in v0.7), `defaultProfile` (`quick\|full\|security\|e2e\|rag`), validated by schemastery. |

### Tools

| Tool | Purpose |
|---|---|
| `qa_stack_snapshot` | Analyze user-supplied repository signals (paths/frameworks/manifests) and recommend an adapter plus missing signals/next steps. Does not inspect disk. |
| `qa_gate_plan` | Build a dry-run check plan from `.qa-suite.yml` JSON or the built-in adapter catalog, including required dimensions and flag-skipped network/E2E checks. Optional host facts (`node_major`, `available_paths`, `available_commands`) evaluate `when` conditions. |
| `qa_profile_review` | Validate profile JSON (version, checks, profiles, dimensions, conditions) without file/path checks. |
| `qa_task_review` | Review caller-supplied task acceptance/required checks/write scope/changed files/evidence JSON; computes scope violations, required-check coverage and PASS/CONDITIONAL/FAIL. Does not inspect git/files or verify evidence. |
| `qa_evidence_read` | Validate `qa-evidence-v1` reports, compute dimension statuses and enforce required-dimension verdict policy (missing required => `CONDITIONAL`, failing required => `FAIL`). |
| `qa_report_render` | Return the structured evidence summary plus a Markdown quality-gate report. |

For full HTML/JSON artifacts and actual execution, run the bundled scripts:

```powershell
python dsh-plugins/qa-engineering-suite/scripts/qa_gate.py --root . --init
python dsh-plugins/qa-engineering-suite/scripts/qa_gate.py --root . --doctor
python dsh-plugins/qa-engineering-suite/scripts/qa_gate.py --root . --profile quick       # dry run
python dsh-plugins/qa-engineering-suite/scripts/qa_gate.py --root . --profile quick --run # after approval
python dsh-plugins/qa-engineering-suite/scripts/qa_gate.py --root . --profile full --run --task-id T-002
python dsh-plugins/qa-engineering-suite/scripts/qa_task_verify.py --root . --task T-002    # dry run
python dsh-plugins/qa-engineering-suite/scripts/qa_task_verify.py --root . --task T-002 --run --report-file .teamrelay/reports/T-002-candidate.json
python dsh-plugins/qa-engineering-suite/scripts/assemble_evidence.py --root .             # merged-evidence.json
python dsh-plugins/qa-engineering-suite/scripts/render_report.py --root .                  # also writes merged-evidence.json
```

Feed `artifacts/qa/merged-evidence.json` to `qa_evidence_read` / `qa_report_render` so the
plugin verdict matches `render_report.py` (which merges perf/load/explain artifacts).

## Evidence and safety

- `qa-evidence-v1` reports include suite/profile versions, profile hash, git commit/dirty flag,
  required dimensions, per-check dimension/status/timing and SHA-256 of each evidence log.
- `render_report.py` and `qa_evidence_read` enforce required dimensions: a missing/`not_run`
  required dimension caps the verdict at `CONDITIONAL`; a failing required dimension is `FAIL`.
- The gate uses a minimal environment allowlist (no full operator environment inheritance),
  redacts secret-shaped/literal secret values (including echoed command lines), caps logs at
  200,000 characters and applies per-check timeouts.
- Evidence is locally produced and **self-reported**. The coordinator/CI must independently
  verify logs/commits when that matters; the plugin never claims to verify them.

Schemas: `schemas/qa-suite-profile.schema.json`, `schemas/qa-evidence.schema.json`
(also inside `skill/schemas/`).

## Build and test

Built `lib/` and the synced `skill/` are committed so Git installs need no build step.
Rebuild after changing `src/` (TypeScript + DSH peer packages required):

```powershell
npm install
npm run build          # tsc -> lib/
npm run test:stub      # harness-free tests with local Cordis/tool/skill stubs
npm run test:real      # real Cordis + dsh-tools + dsh-skill; set DSH_PROFILE_NODE_MODULES
```

Sync the skill bundle and refresh checksums from the repository root:

```powershell
python build_dsh_plugin.py --sync-only
# or full build:
python build_dsh_plugin.py --install .
```

`checksums.json` lists SHA-256 hashes for `lib/`, `skill/`, `schemas/`, `docs/` and package
metadata.

## Package layout

```text
dsh-qa-engineering-suite/
├── package.json / cordis.patch.yml / checksums.json
├── lib/                    # compiled ESM plugin (committed)
├── skill/                  # embedded qa-engineering-suite skill (built from source bundle)
├── schemas/                # profile and evidence JSON schemas
├── templates/              # example .qa-suite.yml profiles, structure_project check templates, header checker
├── docs/                   # tool reference and operational notes
├── tests/                  # stub tests + optional real-profile integration test
└── src/                    # TypeScript source
```

## Limitations

- The six tools are planning/analysis/review only; they do not run tests, inspect git/files or verify evidence. Acceptance criteria always require coordinator sign-off; write-scope checks use caller-supplied changed files or the Python `qa_task_verify.py` script.
- `resolved` skill registration depends on the host profile mounting `@deepseek-ai/dsh-skill`
  and `@deepseek-ai/dsh-tool-skill`; without `ctx.skills` the plugin still registers tools and
  prompt, and the skill remains usable from `.dsh/skills/`.
- Plugin tests use Node's `registerHooks` resolver (Node 22+); the frontend/CRA unit runner
  still requires Node 18–20.
- Path/command execution checks (`qa_gate.py --doctor`) are host-side; the plugin's
  `qa_profile_review` validates schema semantics only.
