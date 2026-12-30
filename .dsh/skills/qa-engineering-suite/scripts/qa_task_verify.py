#!/usr/bin/env python3
"""Task-aware verifier for Team Relay / task-input workflows (dry-run default).

Reads a task from `.teamrelay/tasks/<id>.md` or `task-inputs/<id>-{spec.md,
acceptance.txt,checks.txt,scope.txt}`, parses acceptance criteria, required
checks and write scope, optionally runs those checks plus a gate profile, checks
changed files against the write scope, and emits task evidence plus an optional
relay-report-shaped JSON. It never edits product files or `.teamrelay` state.

Exit codes: 0 = dry-run or PASS; 1 = FAIL; 2 = CONDITIONAL.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import qa_gate  # noqa: E402
from qa_profile import (  # noqa: E402
    PROFILE_FILENAMES,
    PROFILES,
    SUITE_VERSION,
    build_profile_checks,
    default_profile,
    env_for_check,
    find_profile,
    redact_text,
    resolve_runtime,
    validate_profile,
)

DEFAULT_SCOPE_IGNORE = [".teamrelay/**", ".qa-evidence/**", "artifacts/qa/**"]
DEFAULT_TIMEOUT = 900
NETWORK_PATTERNS = (
    "pip install", "pip_audit", "pip-audit", "npm audit", "npm ci", "npm install",
    "playwright install", "git clone", "curl ", "wget ",
)


def _git(root: Path, args: list[str]) -> tuple[int, str]:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, text=True,
            timeout=15, check=False,
        )
        return result.returncode, result.stdout.strip()
    except Exception as exc:
        return 1, str(exc)


def _clean_bullet(line: str) -> str:
    text = re.sub(r"^\s*[-*+]\s+", "", line).strip()
    text = text.strip("`").strip()
    return text


def _section_lines(text: str, names: tuple[str, ...]) -> list[str]:
    lines = text.splitlines()
    current = None
    collected: list[str] = []
    for line in lines:
        if line.startswith("## "):
            heading = line[3:].strip().lower()
            current = heading if any(name in heading for name in names) else None
            continue
        if current is not None:
            stripped = line.strip()
            if stripped:
                collected.append(stripped)
    return collected


def _bullets(lines: list[str]) -> list[str]:
    result: list[str] = []
    for line in lines:
        if line.startswith(("-", "*", "+")):
            value = _clean_bullet(line)
            if value:
                result.append(value)
    if result:
        return result
    return [line.strip() for line in lines if line.strip()]


def _parse_markdown_task(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    title_line = next((line for line in text.splitlines() if line.startswith("# ")), path.stem)
    title = title_line[2:].strip()
    match = re.match(r"^([A-Za-z0-9_.-]+)\s*[—–-]\s*(.+)$", title)
    task_id = match.group(1) if match else path.stem
    title_text = match.group(2).strip() if match else title
    acceptance = [_clean_bullet(item) for item in _bullets(_section_lines(text, ("acceptance",)))]
    checks = [_clean_bullet(item) for item in _bullets(_section_lines(text, ("required verification", "required checks", "verification")))]
    scope = [_clean_bullet(item) for item in _bullets(_section_lines(text, ("write scope",)))]
    objective_lines = _section_lines(text, ("objective", "brief", "context"))
    return {
        "id": task_id,
        "title": title_text,
        "source": str(path),
        "objective": "\n".join(objective_lines).strip(),
        "acceptance": [item for item in acceptance if item],
        "checks": [item for item in checks if item],
        "writeScope": [item for item in scope if item],
    }


def _parse_task_inputs(root: Path, task_id: str) -> dict[str, Any]:
    directory = root / "task-inputs"
    matches = sorted(directory.glob(f"{task_id}-spec.md")) if directory.is_dir() else []
    if not matches and directory.is_dir():
        matches = sorted(
            p for p in directory.iterdir()
            if p.is_file() and p.name.lower().startswith(task_id.lower() + "-") and p.name.lower().endswith("-spec.md")
        )
    if not matches:
        raise FileNotFoundError(f"no task-inputs spec found for {task_id}")
    spec_path = matches[0]
    prefix = spec_path.name[: -len("-spec.md")]
    spec_text = spec_path.read_text(encoding="utf-8").strip()
    first_line = next((line.strip() for line in spec_text.splitlines() if line.strip()), task_id)
    title = re.sub(r"^#+\s*", "", first_line).strip()

    def read_sibling(suffix: str) -> list[str]:
        path = directory / f"{prefix}-{suffix}.txt"
        if not path.is_file():
            return []
        return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    return {
        "id": prefix,
        "title": title if not title.lower().startswith(prefix.lower()) else title[len(prefix):].strip(" :-—"),
        "source": str(spec_path),
        "objective": spec_text,
        "acceptance": read_sibling("acceptance"),
        "checks": read_sibling("checks"),
        "writeScope": read_sibling("scope"),
    }


def resolve_task(root: Path, task_arg: str) -> tuple[dict[str, Any], Path]:
    candidate = Path(task_arg)
    if not candidate.is_absolute():
        candidate = (root / task_arg) if (root / task_arg).exists() else candidate
    if candidate.is_file():
        if candidate.name.endswith("-spec.md"):
            directory = candidate.parent
            prefix = candidate.name[: -len("-spec.md")]
            if directory.is_dir():
                spec_text = candidate.read_text(encoding="utf-8").strip()
                first_line = next((line.strip() for line in spec_text.splitlines() if line.strip()), prefix)
                title = re.sub(r"^#+\s*", "", first_line).strip()
                def sibling(suffix: str) -> list[str]:
                    p = directory / f"{prefix}-{suffix}.txt"
                    return [line.strip() for line in p.read_text(encoding="utf-8").splitlines() if line.strip()] if p.is_file() else []
                return {
                    "id": prefix,
                    "title": title,
                    "source": str(candidate),
                    "objective": spec_text,
                    "acceptance": sibling("acceptance"),
                    "checks": sibling("checks"),
                    "writeScope": sibling("scope"),
                }, candidate.resolve()
        if candidate.suffix.lower() == ".md":
            return _parse_markdown_task(candidate.resolve()), candidate.resolve()
        raise ValueError(f"unsupported task file: {candidate}")

    task_id = task_arg.strip()
    relay_path = root / ".teamrelay" / "tasks" / f"{task_id}.md"
    if relay_path.is_file():
        return _parse_markdown_task(relay_path.resolve()), relay_path.resolve()
    spec_path = root / "task-inputs" / f"{task_id}-spec.md"
    if spec_path.is_file():
        parsed = _parse_task_inputs(root, task_id)
        return parsed, spec_path.resolve()
    # Allow an explicit task file passed as a Markdown path relative to root.
    md_candidate = root / f"{task_id}.md"
    if md_candidate.is_file():
        return _parse_markdown_task(md_candidate.resolve()), md_candidate.resolve()
    raise FileNotFoundError(
        f"task {task_id!r} not found under .teamrelay/tasks/ or task-inputs/"
    )


def _extract_scope_patterns(lines: list[str]) -> list[str]:
    patterns: list[str] = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        backticked = re.findall(r"`([^`]+)`", line)
        candidates = backticked if backticked else [part.strip() for part in line.split(",")]
        for item in candidates:
            item = item.strip().strip("`").replace("\\", "/")
            if not item or " " in item:
                continue
            if not any(ch in item for ch in ("/", ".", "*", "?")):
                continue
            if item.startswith("(") or item.startswith("gitignored"):
                continue
            patterns.append(item)
    # Preserve order, remove duplicates.
    seen: set[str] = set()
    result: list[str] = []
    for pattern in patterns:
        if pattern not in seen:
            seen.add(pattern)
            result.append(pattern)
    return result


def _glob_regex(pattern: str) -> re.Pattern[str]:
    pattern = pattern.strip().replace("\\", "/")
    if pattern.endswith("/"):
        pattern += "**"
    out = "^"
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        elif pattern[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    out += "$"
    return re.compile(out)


def path_in_scope(path: str, patterns: list[str]) -> bool:
    normalized = path.replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    if not patterns:
        return True
    return any(_glob_regex(pattern).match(normalized) for pattern in patterns)


def changed_files(root: Path, base_ref: str) -> list[str]:
    code, output = _git(root, ["diff", "--name-only", base_ref])
    files: set[str] = set()
    if code == 0 and output:
        files.update(line.strip() for line in output.splitlines() if line.strip())
    elif code != 0:
        # Unborn HEAD or invalid base: fall back to working-tree status.
        status_code, status = _git(root, ["status", "--porcelain"])
        if status_code == 0:
            for line in status.splitlines():
                if len(line) > 3:
                    files.add(line[3:].strip().strip('"'))
    _, others = _git(root, ["ls-files", "--others", "--exclude-standard"])
    if others:
        files.update(line.strip() for line in others.splitlines() if line.strip())
    return sorted(path.replace("\\", "/") for path in files if path)


def _split_segments(line: str) -> tuple[list[str], str | None]:
    segments: list[str] = []
    buffer: list[str] = []
    quote: str | None = None
    i = 0
    while i < len(line):
        char = line[i]
        if quote:
            buffer.append(char)
            if char == "\\" and quote == '"' and i + 1 < len(line):
                buffer.append(line[i + 1])
                i += 2
                continue
            if char == quote:
                quote = None
        else:
            if char in ("'", '"'):
                quote = char
                buffer.append(char)
            elif char == ";":
                segments.append("".join(buffer).strip())
                buffer = []
            elif char == "&" and i + 1 < len(line) and line[i + 1] == "&":
                segments.append("".join(buffer).strip())
                buffer = []
                i += 2
                continue
            elif char in ("|", "`", ">", "<"):
                return [], f"unsupported shell syntax {char!r}"
            else:
                buffer.append(char)
        i += 1
    if quote:
        return [], "unterminated quote in check command"
    segments.append("".join(buffer).strip())
    return [segment for segment in segments if segment], None


def parse_check_command(
    raw: str,
    root: Path,
    runtime: dict[str, str],
) -> tuple[dict[str, Any] | None, str | None]:
    segments, error = _split_segments(raw)
    if error:
        return None, error
    cwd = root
    command: list[str] | None = None
    for segment in segments:
        try:
            tokens = shlex.split(segment, posix=True)
        except ValueError as exc:
            return None, f"cannot parse command: {exc}"
        if not tokens:
            continue
        if tokens[0].lower() in ("cd", "chdir"):
            if len(tokens) != 2:
                return None, "only 'cd <dir>' is supported in task checks"
            target = Path(tokens[1])
            if not target.is_absolute():
                target = (cwd / target).resolve()
            else:
                target = target.resolve()
            cwd = target
            continue
        if command is not None:
            return None, "multiple commands in one check require manual/shell execution"
        if tokens[0] in ("python", "python3", "python.exe"):
            tokens[0] = runtime["python"]
        command = tokens
    if command is None:
        return None, "no executable command found"
    if not cwd.is_dir():
        return {"command": command, "cwd": str(cwd)}, f"cwd missing: {cwd}"
    return {"command": command, "cwd": str(cwd)}, None


def _dimension_for_check(task_id: str, raw: str) -> str:
    lower = raw.lower()
    upper = task_id.upper()
    if any(token in lower for token in ("npm run build", "tsc", "playwright", "perf:budget")):
        return "UX"
    if "rag" in lower or "ai_eval" in lower or "ai_eval" in lower:
        return "RAG Memory"
    if any(token in lower for token in ("secret", "grep", "nginx", "header", "pip-audit", "npm audit")):
        return "Security"
    if any(token in lower for token in ("docker compose", "alembic")):
        return "Reliability"
    if upper.startswith("SEC"):
        return "Security"
    if upper.startswith("PERF"):
        return "Performance"
    if upper.startswith("REL"):
        return "Functional"
    return "Functional"


def build_task_checks(
    task: dict[str, Any],
    root: Path,
    profile_data: dict[str, Any],
    include_network: bool,
    include_e2e: bool,
) -> list[dict[str, Any]]:
    runtime = resolve_runtime(profile_data, root)
    base_env = env_for_check(profile_data, {})
    checks: list[dict[str, Any]] = []
    for index, raw in enumerate(task.get("checks", []), start=1):
        cid = f"task-check-{index}"
        cleaned = raw.strip()
        parsed, parse_error = parse_check_command(cleaned, root, runtime)
        dimension = _dimension_for_check(str(task.get("id", "")), cleaned)
        lower = cleaned.lower()
        needs_network = any(pattern in lower for pattern in NETWORK_PATTERNS)
        needs_e2e = "playwright test" in lower or "npm run e2e" in lower
        skip_reason = parse_error
        if skip_reason is None and needs_network and not include_network:
            skip_reason = "task check requires network; pass --include-network to enable"
        if skip_reason is None and needs_e2e and not include_e2e:
            skip_reason = "task check runs E2E; pass --include-e2e with a running stack/browsers"
        command = parsed["command"] if parsed else None
        cwd = parsed["cwd"] if parsed else str(root)
        checks.append({
            "id": cid,
            "title": cleaned,
            "dimension": dimension,
            "command": command,
            "cwd": cwd,
            "required": True,
            "env": base_env,
            "status": "skipped" if skip_reason else "planned",
            "skipReason": skip_reason,
            "allowNetwork": needs_network,
            "source": "task",
        })
    return checks


def _redacted_command(command: list[str] | None) -> list[str] | None:
    if command is None:
        return None
    return [redact_text(part) for part in command]


def _relay_report(
    task: dict[str, Any],
    checks: list[dict[str, Any]],
    changed: list[str],
    scope_violations: list[str],
    revision: int,
    overall: str,
) -> dict[str, Any]:
    executed = [c for c in checks if c.get("source") == "task" and c.get("status") in ("passed", "failed", "skipped")]
    report_checks = []
    for check in executed:
        report_checks.append({
            "command": check.get("title") or qa_gate.display_command(check.get("command")),
            "exitCode": check.get("exitCode"),
            "evidence": check.get("evidencePath") or check.get("skipReason") or "",
        })
    blockers = []
    if scope_violations:
        blockers.append("write scope violations: " + ", ".join(scope_violations))
    for check in checks:
        if check.get("required") and check.get("status") == "skipped":
            blockers.append(f"required check skipped: {check.get('id')}: {check.get('skipReason')}")
    risks = []
    if task.get("acceptance"):
        risks.append("acceptance criteria still require coordinator sign-off")
    return {
        "taskId": task.get("id"),
        "revision": revision,
        "summary": (
            f"qa_task_verify automated verdict {overall}; "
            f"{len(changed)} changed file(s), {len(scope_violations)} write-scope violation(s), "
            f"{sum(1 for c in checks if c.get('status') == 'passed')}/{len(checks)} check(s) passed."
        ),
        "changedFiles": changed,
        "checks": report_checks,
        "blockers": blockers,
        "risks": risks,
    }


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify a Team Relay/task-input task against its checks and write scope (dry-run default)",
    )
    parser.add_argument("--root", default=".", help="repository root")
    parser.add_argument("--task", required=True, help="task id (T-001/SEC-002) or path to task/spec file")
    parser.add_argument("--profile", choices=PROFILES, help="optional extra gate profile checks to run")
    parser.add_argument("--profile-file", help="explicit .qa-suite.yml/.json path")
    parser.add_argument("--run", action="store_true", help="execute checks (default: dry-run)")
    parser.add_argument("--json", action="store_true", help="print JSON report")
    parser.add_argument("--base-ref", default="HEAD", help="git base ref for changed-file scope check (default HEAD)")
    parser.add_argument("--scope-ignore", action="append", default=[], help="extra path glob to ignore in scope check")
    parser.add_argument("--no-scope-check", action="store_true", help="skip changed-file write-scope enforcement")
    parser.add_argument("--include-network", action="store_true", help="allow network task checks")
    parser.add_argument("--include-e2e", action="store_true", help="allow E2E task checks")
    parser.add_argument("--evidence-dir", help="evidence directory (default .qa-evidence/task-<id>-<utc>)")
    parser.add_argument("--report-file", help="write a Team Relay report-template-compatible JSON file")
    parser.add_argument("--revision", type=int, default=1, help="Team Relay revision number for --report-file")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="per-check timeout seconds")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    try:
        task, task_path = resolve_task(root, args.task)
    except Exception as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            print(f"task error: {exc}", file=sys.stderr)
        return 2

    profile_path, profile_data, load_error = find_profile(root, args.profile_file)
    if load_error:
        print(f"profile error: {load_error}", file=sys.stderr)
        return 2
    if profile_data is None:
        profile_data = default_profile(root)
    else:
        errors, _warnings = validate_profile(profile_data, root)
        if errors:
            print("profile validation failed:", file=sys.stderr)
            for error in errors:
                print(f"  - {error}", file=sys.stderr)
            return 2

    task_checks = build_task_checks(
        task, root, profile_data, args.include_network, args.include_e2e,
    )
    profile_checks: list[dict[str, Any]] = []
    if args.profile:
        try:
            profile_checks = build_profile_checks(
                root, profile_data, args.profile, args.include_network, args.include_e2e,
            )
        except ValueError as exc:
            print(f"profile error: {exc}", file=sys.stderr)
            return 2
    checks = [*task_checks, *profile_checks]

    scope_patterns = _extract_scope_patterns(task.get("writeScope", []))
    ignore_patterns = [*DEFAULT_SCOPE_IGNORE, *args.scope_ignore]
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    task_id_safe = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(task.get("id", "task")))
    evidence_dir = (
        Path(args.evidence_dir).resolve() if args.evidence_dir
        else root / ".qa-evidence" / f"task-{task_id_safe}-{run_id}"
    )
    report_file_path: Path | None = None
    if args.report_file:
        report_file_path = Path(args.report_file)
        if not report_file_path.is_absolute():
            report_file_path = root / report_file_path
        report_file_path = report_file_path.resolve()
    output_roots = [evidence_dir] + ([report_file_path] if report_file_path else [])

    def compute_scope() -> tuple[list[str], list[str], list[str]]:
        changed_now = changed_files(root, args.base_ref)
        ignore_regexes_now = [_glob_regex(pattern) for pattern in ignore_patterns]
        relevant_now: list[str] = []
        for path in changed_now:
            if any(regex.match(path) for regex in ignore_regexes_now):
                continue
            resolved = (root / path).resolve()
            excluded_output = False
            for output_root in output_roots:
                try:
                    resolved.relative_to(output_root)
                    excluded_output = True
                    break
                except ValueError:
                    continue
            if not excluded_output:
                relevant_now.append(path)
        violations_now: list[str] = []
        if not args.no_scope_check and scope_patterns:
            violations_now = [path for path in relevant_now if not path_in_scope(path, scope_patterns)]
        return changed_now, relevant_now, violations_now

    _all_changed, relevant, scope_violations = compute_scope()
    started_at = datetime.now(timezone.utc).isoformat()
    if args.run:
        for check in checks:
            check_timeout = args.timeout
            per_check = check.get("timeoutSeconds")
            if isinstance(per_check, (int, float)) and per_check > 0:
                check_timeout = min(int(per_check), args.timeout)
            try:
                qa_gate.run_check(check, evidence_dir, check_timeout)
            except subprocess.TimeoutExpired:
                check.update({"status": "failed", "exitCode": 124, "detail": f"timeout after {check_timeout}s"})
            except Exception as exc:
                check.update({"status": "failed", "exitCode": 125, "detail": f"runner error: {exc}"})
        # Scope is a post-condition: checks may create or modify files.
        _all_changed, relevant, scope_violations = compute_scope()
    finished_at = datetime.now(timezone.utc).isoformat()

    for check in checks:
        check["command"] = _redacted_command(check.get("command"))

    required_checks = [check for check in checks if check.get("required")]
    manual = [
        check["id"] for check in checks
        if check.get("status") == "skipped" and check.get("required")
    ]
    if args.run:
        if scope_violations:
            overall = "fail"
        elif any(check.get("status") == "failed" for check in checks):
            overall = "fail"
        elif not task_checks:
            overall = "conditional"
        elif not required_checks or any(check.get("status") in ("skipped", "planned") for check in required_checks):
            overall = "conditional"
        else:
            overall = "pass"
    else:
        overall = "planned"

    verdict = {"planned": "PLANNED", "pass": "PASS", "conditional": "CONDITIONAL", "fail": "FAIL"}[overall]
    commit = qa_gate._git(root, ["rev-parse", "--short", "HEAD"]) or "unknown"
    status_output = qa_gate._git(root, ["status", "--porcelain"])
    report: dict[str, Any] = {
        "schemaVersion": "qa-task-evidence-v1",
        "suite": "qa-engineering-suite",
        "version": SUITE_VERSION,
        "taskId": task.get("id"),
        "title": task.get("title"),
        "taskFile": str(task_path),
        "taskFileSha256": _sha256_text(task_path.read_text(encoding="utf-8")) if task_path.is_file() else None,
        "root": str(root),
        "baseRef": args.base_ref,
        "startedAt": started_at,
        "finishedAt": finished_at,
        "dryRun": not args.run,
        "commit": commit,
        "gitDirty": bool(status_output),
        "objective": task.get("objective", ""),
        "acceptanceCriteria": [
            {"text": item, "status": "unverified", "note": "coordinator review required"}
            for item in task.get("acceptance", [])
        ],
        "writeScope": scope_patterns,
        "scopeIgnore": ignore_patterns,
        "changedFiles": relevant,
        "scopeViolations": scope_violations,
        "checks": checks,
        "manualChecks": manual,
        "overall": overall,
        "verdict": verdict,
        "coordinatorReviewRequired": [
            "acceptance criteria sign-off",
            *(
                ["required checks skipped/unrun: " + ", ".join(manual)]
                if manual else []
            ),
        ],
        **({"evidenceDir": str(evidence_dir)} if args.run else {}),
    }
    relay = _relay_report(task, checks, relevant, scope_violations, args.revision, overall)

    if args.run:
        evidence_dir.mkdir(parents=True, exist_ok=True)
        (evidence_dir / "task-report.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n",
        )
        lines = [
            f"# Task verification — {task.get('id')}: {task.get('title')}", "",
            f"- verdict: **{verdict}**",
            f"- task file: `{task_path}`",
            f"- base ref: `{args.base_ref}`",
            f"- changed files (in scope view): {len(relevant)}",
            f"- write-scope violations: {(', '.join(scope_violations)) or 'none'}", "",
            "| Check | Dimension | Source | Required | Status | Exit | Evidence |",
            "|---|---|---|---|---|---|---|",
        ]
        for check in checks:
            lines.append(
                f"| {check['id']} | {check.get('dimension', '')} | {check.get('source', 'task')} | "
                f"{check.get('required')} | {check.get('status')} | {check.get('exitCode', '')} | "
                f"{check.get('evidencePath') or check.get('skipReason') or ''} |"
            )
        if task.get("acceptance"):
            lines.extend(["", "## Acceptance criteria (coordinator sign-off required)", ""])
            lines.extend(f"- [ ] {item}" for item in task["acceptance"])
        (evidence_dir / "task-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    if report_file_path is not None:
        report_file_path.parent.mkdir(parents=True, exist_ok=True)
        report_file_path.write_text(json.dumps(relay, indent=2) + "\n", encoding="utf-8", newline="\n")

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(
            f"Task {task.get('id')}: {verdict} (dryRun={not args.run}) "
            f"checks={len(checks)} scopeViolations={len(scope_violations)}"
        )
        if scope_violations:
            print("  write-scope violations:")
            for path in scope_violations:
                print(f"    - {path}")
        for check in checks:
            status = check.get("status")
            if status == "planned":
                print(f"  [planned] {check['id']}: {check.get('title')} (cwd={check.get('cwd')})")
            elif status == "skipped":
                print(f"  [skipped] {check['id']}: {check.get('skipReason')}")
            else:
                print(f"  [{status}] {check['id']} exit={check.get('exitCode')} evidence={check.get('evidencePath')}")
                if check.get("outputTail"):
                    for line in check["outputTail"].splitlines():
                        print(f"      {line}")
        if args.run:
            print(f"report: {evidence_dir / 'task-report.json'}")
            if args.report_file:
                print(f"relay report: {args.report_file}")
        else:
            print("dry run only - no commands executed. Re-run with --run after approval.")
    if not args.run:
        return 0
    return {"pass": 0, "fail": 1}.get(overall, 2)


if __name__ == "__main__":
    raise SystemExit(main())
