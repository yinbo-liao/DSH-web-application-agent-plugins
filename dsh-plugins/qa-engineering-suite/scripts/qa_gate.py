#!/usr/bin/env python3
"""QA Engineering Suite gate orchestrator (dry-run by default).

Read-only toward product code: writes only an evidence folder (with --run) under
`.qa-evidence/<utc-run-id>/`. Never auto-fixes. Never prints environment values.

v0.6 uses a project profile (`.qa-suite.yml`, JSON-compatible YAML) plus stack
adapters; `--init` writes a detected profile and `--doctor` validates it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from qa_profile import (  # noqa: E402
    PROFILE_FILENAMES,
    PROFILES,
    SUITE_VERSION,
    build_profile_checks,
    default_profile,
    doctor as profile_doctor,
    env_for_check,
    find_profile,
    init_profile,
    redact_text,
    validate_profile,
)

MAX_LOG_CHARS = 200_000
GIT_TIMEOUT = 5


def find_root(value: str | None) -> Path:
    if value:
        return Path(value).resolve()
    here = Path.cwd().resolve()
    for candidate in (here, *here.parents):
        if any((candidate / name).is_file() for name in PROFILE_FILENAMES):
            return candidate
        if (candidate / "backend").is_dir() or (candidate / "frontend").is_dir():
            return candidate
    return here


def redact(text: str, extra_secrets: list[str] | None = None) -> str:
    return redact_text(text, extra_secrets)


def resolve_command(cmd: list[str]) -> tuple[list[str], bool]:
    """Return (argv, use_shell). Windows npm/npx are .cmd shims; shell=True with an argv
    list lets cmd.exe resolve them while preserving argument boundaries."""
    if os.name == "nt":
        exe = shutil.which(cmd[0])
        if exe and exe.lower().endswith((".cmd", ".bat")):
            return cmd, True
        if exe:
            return [exe, *cmd[1:]], False
        return cmd, False
    return cmd, False


def display_command(cmd: list[str] | None) -> str:
    if not cmd:
        return "<none>"
    return subprocess.list2cmdline(cmd) if os.name == "nt" else " ".join(cmd)


def _git(root: Path, args: list[str]) -> str:
    try:
        return subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, text=True,
            timeout=GIT_TIMEOUT, check=False,
        ).stdout.strip()
    except Exception:
        return ""


def _git_meta(root: Path) -> dict[str, object]:
    commit = _git(root, ["rev-parse", "--short", "HEAD"])
    status = _git(root, ["status", "--porcelain"])
    return {
        "commit": commit or "unknown",
        "gitDirty": bool(status) if commit else None,
    }


def _sha256_file(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def _truncate(text: str, limit: int = MAX_LOG_CHARS) -> str:
    if len(text) <= limit:
        return text
    omitted = len(text) - limit
    return text[:limit] + f"\n...[output truncated: {omitted} characters omitted]...\n"


def _extra_secrets(check: dict) -> list[str]:
    """Secret-like explicit check env values that must be redacted if echoed."""
    env = check.get("env") if isinstance(check.get("env"), dict) else {}
    return [
        value for key, value in env.items()
        if isinstance(value, str) and len(value) >= 6
        and re.search(r"SECRET|PASSWORD|TOKEN|KEY", key, re.I)
    ]


def _redacted_command(command: list[str] | None, extra_secrets: list[str]) -> list[str] | None:
    if command is None:
        return None
    return [redact(str(part), extra_secrets) for part in command]


def run_check(check: dict, evidence_dir: Path | None, timeout: int) -> dict:
    if check["status"] == "skipped":
        return check
    if check["command"] is None:
        check["status"] = "skipped"
        return check
    cwd = Path(check["cwd"])
    if not cwd.is_dir():
        check["status"] = "skipped"
        check["skipReason"] = f"cwd missing: {cwd}"
        return check
    env = dict(check.get("env") or {})
    if not env:
        env = env_for_check({}, {})
    extra_secrets = _extra_secrets(check)
    raw_command = list(check["command"])
    cmd, use_shell = resolve_command(raw_command)
    started_at = datetime.now(timezone.utc).isoformat()
    started = time.monotonic()
    result = subprocess.run(
        cmd, cwd=str(cwd), env=env, capture_output=True, text=True,
        timeout=timeout, check=False, shell=use_shell,
    )
    duration = int((time.monotonic() - started) * 1000)
    finished_at = datetime.now(timezone.utc).isoformat()
    raw_output = (result.stdout or "") + "\n" + (result.stderr or "")
    output = _truncate(redact(raw_output.strip(), extra_secrets))
    log_path = None
    log_hash = None
    if evidence_dir is not None:
        evidence_dir.mkdir(parents=True, exist_ok=True)
        log_file = evidence_dir / f"{check['id']}.log"
        redacted_cmd = redact(display_command(raw_command), extra_secrets)
        log_text = (
            f"$ {redacted_cmd}\n# cwd: {cwd}\n"
            f"# started: {started_at}\n# exit: {result.returncode}\n\n{output}\n"
        )
        log_file.write_text(log_text, encoding="utf-8")
        log_path = str(log_file)
        log_hash = hashlib.sha256(log_text.encode("utf-8")).hexdigest()
    check.update({
        "status": "passed" if result.returncode == 0 else "failed",
        "exitCode": result.returncode,
        "durationMs": duration,
        "startedAt": started_at,
        "finishedAt": finished_at,
        "evidencePath": log_path,
        "evidenceSha256": log_hash,
        "command": _redacted_command(raw_command, extra_secrets),
        "outputTail": "\n".join(output.splitlines()[-8:]) if result.returncode != 0 else "",
    })
    return check


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="QA Engineering Suite gate runner (dry-run default, profile-driven v0.6)",
    )
    parser.add_argument("--root", help="repository root (defaults to cwd/parent with .qa-suite.yml or backend/frontend)")
    parser.add_argument("--profile", choices=PROFILES, default="quick")
    parser.add_argument("--profile-file", help="explicit .qa-suite.yml/.json path (relative to root unless absolute)")
    parser.add_argument("--task-id", help="optional Team Relay/task id recorded in evidence metadata (e.g. T-002)")
    parser.add_argument("--init", action="store_true", help="write a detected .qa-suite.yml profile and exit")
    parser.add_argument("--force", action="store_true", help="with --init, overwrite an existing profile")
    parser.add_argument("--doctor", action="store_true", help="validate the project profile and exit")
    parser.add_argument("--run", action="store_true", help="execute checks (default is dry-run)")
    parser.add_argument("--json", action="store_true", help="print machine-readable report")
    parser.add_argument("--include-network", action="store_true", help="allow network audit checks")
    parser.add_argument("--include-e2e", action="store_true", help="allow Playwright checks")
    parser.add_argument("--evidence-dir", help="evidence directory (default .qa-evidence/<utc>)")
    parser.add_argument("--timeout", type=int, default=900, help="per-check timeout seconds (caps profile values)")
    args = parser.parse_args(argv)

    root = find_root(args.root)
    if args.task_id is not None and not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$", args.task_id):
        print("task-id must match ^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$", file=sys.stderr)
        return 2

    if args.init:
        path, profile, wrote = init_profile(root, force=args.force)
        errors, warnings = validate_profile(profile, root)
        payload = {
            "ok": wrote and not errors,
            "wrote": wrote,
            "path": str(path),
            "adapter": profile.get("adapter"),
            "profiles": sorted(profile.get("profiles", {})),
            "errors": errors,
            "warnings": warnings,
        }
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            if wrote:
                print(f"Wrote {path} (adapter={payload['adapter']}, profiles={', '.join(payload['profiles'])})")
            else:
                print(f"Profile already exists: {path} (use --force to overwrite)")
            for warning in warnings:
                print(f"  warning: {warning}")
            for error in errors:
                print(f"  error: {error}")
        return 0 if wrote and not errors else 1

    if args.doctor:
        path, data, errors, warnings = profile_doctor(root, args.profile_file)
        payload = {
            "ok": not errors,
            "profilePath": str(path) if path else None,
            "adapter": data.get("adapter") if isinstance(data, dict) else None,
            "profiles": sorted(data.get("profiles", {})) if isinstance(data, dict) else [],
            "errors": errors,
            "warnings": warnings,
        }
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            status = "OK" if not errors else "FAILED"
            print(f"qa-suite profile doctor: {status} ({path or 'no profile'})")
            if isinstance(data, dict):
                print(f"  adapter: {data.get('adapter')}")
                print(f"  profiles: {', '.join(payload['profiles'])}")
            for warning in warnings:
                print(f"  warning: {warning}")
            for error in errors:
                print(f"  error: {error}")
        return 0 if not errors else 1

    profile_path, profile_data, load_error = find_profile(root, args.profile_file)
    if load_error:
        if args.json:
            print(json.dumps({"ok": False, "error": load_error}, indent=2))
        else:
            print(f"profile error: {load_error}", file=sys.stderr)
        return 2
    profile_source = "detected-default"
    if profile_data is None:
        profile_data = default_profile(root)
    else:
        profile_source = str(profile_path)
        errors, _warnings = validate_profile(profile_data, root)
        if errors:
            if args.json:
                print(json.dumps({"ok": False, "errors": errors}, indent=2))
            else:
                print("profile validation failed:", file=sys.stderr)
                for error in errors:
                    print(f"  - {error}", file=sys.stderr)
            return 2

    try:
        checks = build_profile_checks(
            root, profile_data, args.profile, args.include_network, args.include_e2e,
        )
    except ValueError as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            print(f"profile error: {exc}", file=sys.stderr)
        return 2

    profile_spec = profile_data.get("profiles", {}).get(args.profile, {})
    required_dimensions = [
        str(dim) for dim in profile_spec.get("requiredDimensions", [])
        if isinstance(dim, str)
    ]
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    evidence_dir = Path(args.evidence_dir).resolve() if args.evidence_dir else root / ".qa-evidence" / run_id

    started_at = datetime.now(timezone.utc).isoformat()
    if args.run:
        for check in checks:
            check_timeout = args.timeout
            per_check = check.get("timeoutSeconds")
            if isinstance(per_check, (int, float)) and per_check > 0:
                check_timeout = min(int(per_check), args.timeout)
            try:
                run_check(check, evidence_dir, check_timeout)
            except subprocess.TimeoutExpired:
                check.update({
                    "status": "failed", "exitCode": 124,
                    "detail": f"timeout after {check_timeout}s",
                })
            except Exception as exc:  # keep report honest on runner errors
                check.update({
                    "status": "failed", "exitCode": 125,
                    "detail": f"runner error: {exc}",
                })
    finished_at = datetime.now(timezone.utc).isoformat()
    # Never persist or print literal secret-shaped command arguments, even for
    # skipped checks that were never executed.
    for check in checks:
        check["command"] = _redacted_command(check.get("command"), _extra_secrets(check))

    if args.run:
        required = [c for c in checks if c.get("required")]
        if any(c["status"] == "failed" for c in checks):
            overall = "fail"
        elif not checks:
            overall = "blocked"
        elif any(c["required"] and c["status"] == "skipped" for c in checks):
            overall = "blocked"
        elif required and all(c["status"] == "skipped" for c in required):
            overall = "blocked"
        else:
            overall = "pass"
    else:
        overall = "planned"

    git_meta = _git_meta(root)
    report = {
        "schemaVersion": "qa-evidence-v1",
        "suite": "qa-engineering-suite",
        "version": SUITE_VERSION,
        "profile": args.profile,
        "profileSource": profile_source,
        "profileFile": str(profile_path) if profile_path else None,
        "profileSha256": _sha256_file(profile_path) if profile_path else None,
        **({"taskId": args.task_id} if args.task_id else {}),
        "requiredDimensions": required_dimensions,
        "root": str(root),
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "node": _node_version(),
        "startedAt": started_at,
        "finishedAt": finished_at,
        "dryRun": not args.run,
        "networkChecksEnabled": args.include_network,
        "e2eChecksEnabled": args.include_e2e,
        "overall": overall,
        **git_meta,
        "checks": checks,
    }
    if args.run:
        report["evidenceDir"] = str(evidence_dir)

    if args.run:
        evidence_dir.mkdir(parents=True, exist_ok=True)
        report_file = evidence_dir / "report.json"
        report_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
        lines = [
            f"# QA gate report ({args.profile})", "",
            f"- schema: `{report['schemaVersion']}`",
            f"- suite: `{report['suite']} {report['version']}`",
            f"- root: `{root}`",
            f"- commit: `{git_meta['commit']}` (gitDirty={git_meta['gitDirty']})",
            f"- profile: `{args.profile}` (`{profile_source}`)",
            *(
                [f"- task id: `{args.task_id}`"]
                if args.task_id else []
            ),
            f"- required dimensions: {', '.join(required_dimensions) or 'none'}",
            f"- overall: **{overall}**",
            f"- dryRun: {not args.run}", "",
            "| Check | Dimension | Required | Status | Exit | Duration ms | Evidence |",
            "|---|---|---|---|---|---|---|",
        ]
        for c in checks:
            lines.append(
                f"| {c['id']} | {c.get('dimension', '')} | {c['required']} | {c['status']} | "
                f"{c.get('exitCode', '')} | {c.get('durationMs', '')} | "
                f"{c.get('evidencePath') or c.get('skipReason') or ''} |"
            )
        (evidence_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        report_json_path = report_file
    else:
        report_json_path = None

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(
            f"QA Engineering Suite {SUITE_VERSION} - profile={args.profile} "
            f"overall={overall} dryRun={not args.run} source={profile_source}"
            + (f" task={args.task_id}" if args.task_id else "")
        )
        if required_dimensions:
            print(f"  required dimensions: {', '.join(required_dimensions)}")
        for c in checks:
            if c["status"] == "planned":
                print(
                    f"  [planned] {c['id']} ({c.get('dimension', 'Functional')}): "
                    f"{redact(display_command(c['command']), _extra_secrets(c))} (cwd={c['cwd']})"
                )
            elif c["status"] == "skipped":
                print(f"  [skipped] {c['id']}: {c.get('skipReason')}")
            else:
                print(
                    f"  [{c['status']}] {c['id']} exit={c.get('exitCode')} "
                    f"evidence={c.get('evidencePath')}"
                )
                if c.get("outputTail"):
                    for line in c["outputTail"].splitlines():
                        print(f"      {line}")
        if args.run and report_json_path:
            print(f"report: {report_json_path}")
        elif not args.run:
            print("dry run only - no project commands executed. Re-run with --run after approval.")
    if not args.run:
        return 0
    return 0 if overall == "pass" else 1


def _node_version() -> str | None:
    exe = shutil.which("node")
    if not exe:
        return None
    try:
        return subprocess.run(
            [exe, "-v"], capture_output=True, text=True, timeout=10, check=False,
        ).stdout.strip() or None
    except Exception:
        return None


if __name__ == "__main__":
    raise SystemExit(main())
