# Tool reference

All six tools are deterministic and side-effect-free. They never read the filesystem,
execute processes or make network requests. Arguments/values are validated defensively; JSON
parse failures surface as tool errors.

## `qa_stack_snapshot`

Input: `signals` (required string; newline/comma-separated observed paths, manifests,
framework names or stack details).

Output: `adapter`, `signals`, `observed`, `frameworks`, `missing`, `suggestedCommands`,
`nextSteps`.

Use when the host has already performed read-only stack discovery (e.g.
`check_stack.py --json` or a directory listing) and you want an adapter recommendation and
next-step plan. The tool does not claim to have read the repository itself.

## `qa_gate_plan`

Inputs:

| Input | Meaning |
|---|---|
| `profile` | `quick`, `full`, `security`, `e2e`, `rag` (defaults to plugin config) |
| `adapter` | Built-in catalog adapter when `profile_json` is absent |
| `profile_json` | `.qa-suite.yml` contents (JSON-compatible YAML) |
| `include_network` / `include_e2e` | Mark flagged checks planned instead of skipped |
| `node_major` | Optional observed Node major version (evaluates `nodeMajorIn` conditions) |
| `available_paths` / `available_commands` | Optional newline/comma lists of existing paths / PATH commands (evaluates `pathExists*` / `commandExists`) |

Output: selected checks with dimension, required flag, status/skip reason, placeholder command
(`{python}`, `{suite_python}`, `{scripts}`, `{root}`), cwd, required dimensions, validation
errors/warnings. Without host facts, checks with `when` conditions are marked
`conditionUnchecked: true` and remain planned; with host facts they are evaluated and skipped
with a reason.

The real command/file-condition resolution happens in `qa_gate.py`; the tool plan is for
review and approval before execution.

## `qa_task_review`

Inputs: `task_id`, `title`, `acceptance` (newline), `required_checks` (newline), `write_scope`
(newline/comma), `changed_files` (newline), optional `scope_ignore`, optional `evidence`
(`qa-task-evidence-v1`, `qa-evidence-v1` gate report, or merged evidence).

Computes changed-file write-scope violations (ignoring `.teamrelay/**`, `.qa-evidence/**`,
`artifacts/qa/**` + `scope_ignore`), matches required checks against evidence check titles/ids,
and returns verdict (`PASS`/`CONDITIONAL`/`FAIL`), `requiredCheckCoverage`, `failures`,
`skippedRequired`, and notes. It does not inspect git or verify evidence; acceptance criteria
remain coordinator sign-off items. Write-scope violations or failures => FAIL; missing/unmatched
required checks or non-PASS evidence => CONDITIONAL.

## `qa_profile_review`

Input: `profile_json` string. Output: `valid`, `errors`, `warnings`, `counts` and the parsed
profile (when valid). Validates:

- `version: 1`, adapter, non-empty checks and profiles, required profiles
  (`quick`, `full`, `security`, `rag`);
- check title/dimension/command/cwd/`requiresFlag`/`when` conditions;
- profile check references and required dimensions.

Use `qa_gate.py --doctor` for filesystem/cwd/command-path warnings.

## `qa_evidence_read`

Input: `evidence` JSON string, optional `required_dimensions` comma-separated override.
Feed **merged evidence** (`artifacts/qa/merged-evidence.json` from `assemble_evidence.py` or
`render_report.py`) when the profile requires Performance, because raw gate reports do not
contain the separate perf/load/explain artifact checks. Invalid supplemental artifacts become
failed checks with source SHA-256 metadata.

Output: schema validity/errors/warnings, dimension statuses (`pass`, `blocked`, `fail`,
`not_run`), normalized checks, failures, required checks not executed, required dimensions not
passed, verdict (`PASS`/`CONDITIONAL`/`FAIL`), and an explicit self-reported verification note.

Verdict rules:

1. failing required dimension or any failed check / `overall=fail` → `FAIL`;
2. schema errors / dry-run (`dryRun=true`) / blocked required checks / missing or not-run
   required dimensions → at best `CONDITIONAL`;
3. required dimensions all pass with `overall=pass` (or compatible custom evidence) → `PASS`
   unless overridden/unsupported.

These rules mirror `render_report.py`; when the two ever disagree, treat the report as the
authoritative implementation to be fixed.

## `qa_report_render`

Same inputs as `qa_evidence_read`; output adds a `markdown` report. For HTML/JSON files run
`scripts/render_report.py --root . --gate-report .qa-evidence/<run>/report.json`.

## Profile schema notes

`.qa-suite.yml` is JSON-compatible YAML. `qa_gate.py` uses PyYAML when available and falls back
to JSON parsing otherwise; write JSON syntax if you need portability without PyYAML. Full
schema: `schemas/qa-suite-profile.schema.json`. Evidence schemas:
`schemas/qa-evidence.schema.json`, `schemas/qa-task-evidence.schema.json`.
