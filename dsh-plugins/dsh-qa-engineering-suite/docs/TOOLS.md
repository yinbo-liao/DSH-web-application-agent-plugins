# Tool reference

All five tools are deterministic and side-effect-free. They never read the filesystem,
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

Output: selected checks with dimension, required flag, status/skip reason, placeholder command
(`{python}`, `{suite_python}`, `{scripts}`, `{root}`), cwd, required dimensions, validation
errors/warnings.

The real command/file-condition resolution happens in `qa_gate.py`; the tool plan is for
review and approval before execution.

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
schema: `schemas/qa-suite-profile.schema.json`. Evidence schema:
`schemas/qa-evidence.schema.json`.
