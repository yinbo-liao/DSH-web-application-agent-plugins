#!/usr/bin/env python3
"""QA Engineering Suite gate orchestrator (dry-run by default).

Read-only toward product code: writes only an evidence folder (with --run) under
`.qa-evidence/<utc-run-id>/`. Never auto-fixes. Never prints environment values.
"""
from __future__ import annotations

import argparse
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

SUITE_VERSION = "0.5.0"
SCRIPT_DIR = Path(__file__).resolve().parent
REDACT = re.compile(r"sk-[A-Za-z0-9_-]{20,}")

BACKEND_ENV = {
    "DB_TYPE": "sqlite",
    "ENVIRONMENT": "development",
    "SECRET_KEY": "qa-test-secret-key",
    "DEFAULT_ADMIN_PASSWORD": "admin123",
    "ALLOWED_HOSTS": "testserver,localhost,127.0.0.1",
}


def find_root(value: str | None) -> Path:
    if value:
        return Path(value).resolve()
    here = Path.cwd().resolve()
    for candidate in (here, *here.parents):
        if (candidate / "backend").is_dir() or (candidate / "frontend").is_dir():
            return candidate
    return here


def redact(text: str) -> str:
    return REDACT.sub("[REDACTED_KEY]", text)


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


def display_command(cmd: list[str]) -> str:
    return subprocess.list2cmdline(cmd) if os.name == "nt" else " ".join(cmd)


def node_major() -> int | None:
    exe = shutil.which("node")
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe, "-v"], capture_output=True, text=True, timeout=10, check=False
        ).stdout.strip()
        m = re.match(r"v?(\d+)", out)
        return int(m.group(1)) if m else None
    except Exception:
        return None


def add(checks: list[dict], cid: str, title: str, cmd: list[str] | None, cwd: Path,
        required: bool = True, env: dict[str, str] | None = None, skip_reason: str | None = None,
        allow_network: bool = False) -> None:
    checks.append({
        "id": cid,
        "title": title,
        "command": cmd,
        "cwd": str(cwd),
        "required": required,
        "env": env or {},
        "status": "skipped" if skip_reason else "planned",
        "skipReason": skip_reason,
        "allowNetwork": allow_network,
    })


def build_checks(root: Path, profile: str, include_network: bool, include_e2e: bool) -> list[dict]:
    backend = root / "backend"
    frontend = root / "frontend"
    venv_py = backend / "venv" / "Scripts" / "python.exe"
    if not venv_py.exists():
        venv_py = backend / "venv" / "bin" / "python"
    py = str(venv_py) if venv_py.exists() else (shutil.which("python") or "python")
    checks: list[dict] = []

    add(checks, "stack-check", "Stack detector (read-only)",
        [sys.executable, str(SCRIPT_DIR / "check_stack.py"), "--root", str(root), "--json"],
        root, required=False)
    add(checks, "secret-scan", "Secret scan (redacted)",
        [sys.executable, str(SCRIPT_DIR / "scan_secrets.py"), "--root", str(root), "--json"],
        root, required=True)

    has_backend = (backend / "app").is_dir() and (backend / "tests").is_dir()
    if profile == "rag":
        if has_backend:
            add(checks, "backend-rag-tests", "RAG / memory / eval backend tests",
                [py, "-m", "pytest", "tests/test_rag_service.py", "tests/test_ai_memory.py",
                 "tests/test_ai_eval.py", "tests/test_ai_legacy_guards.py", "-q"],
                backend, env=BACKEND_ENV)
            if (backend / "scripts" / "ai_eval.py").is_file():
                add(checks, "backend-ai-eval", "Offline AI/RAG golden eval (fake mode)",
                    [py, "scripts/ai_eval.py", "--mode", "fake"], backend, env=BACKEND_ENV)
            add(checks, "rag-readiness", "RAG/memory evaluation readiness report (strict)",
                [sys.executable, str(SCRIPT_DIR / "rag_eval_readiness.py"), "--root", str(root), "--json", "--strict"],
                root, required=False)
        else:
            add(checks, "backend-rag-tests", "RAG / memory / eval backend tests", None, backend,
                required=True, skip_reason="backend/app or backend/tests not found")
        return checks

    if has_backend:
        add(checks, "backend-syntax", "Backend syntax compile",
            [py, "-c", "import pathlib; [compile(p.read_text(encoding='utf-8'), str(p), 'exec') for p in list(pathlib.Path('app').rglob('*.py'))]; print('py_compile ok')"],
            backend)
        add(checks, "backend-pytest", "Backend pytest (quick)",
            [py, "-m", "pytest", "tests", "-q"],
            backend, env=BACKEND_ENV)
        if profile == "full":
            add(checks, "backend-coverage", "Backend pytest + coverage floor 55%",
                [py, "-m", "pytest", "tests", "-q", "--cov=app", "--cov-report=term-missing",
                 "--cov-fail-under=55"],
                backend, env=BACKEND_ENV)
            if (backend / "alembic.ini").exists():
                add(checks, "alembic-offline-sql", "Alembic offline SQL render (read-only)",
                    [py, "-m", "alembic", "upgrade", "head", "--sql"],
                    backend, env=BACKEND_ENV, required=True)
            if (backend / "scripts" / "ai_eval.py").is_file():
                add(checks, "backend-ai-eval", "Offline AI/RAG golden eval (fake mode)",
                    [py, "scripts/ai_eval.py", "--mode", "fake"], backend, env=BACKEND_ENV)
            add(checks, "rag-readiness", "RAG/memory evaluation readiness report",
                [sys.executable, str(SCRIPT_DIR / "rag_eval_readiness.py"), "--root", str(root), "--json"],
                root, required=False)
    else:
        add(checks, "backend-pytest", "Backend pytest", None, backend, required=True,
            skip_reason="backend/app or backend/tests not found")

    if profile == "security":
        if has_backend:
            add(checks, "backend-security-tests", "Backend security/authz tests",
                [py, "-m", "pytest", "tests/test_authorization.py", "tests/test_health_and_auth.py",
                 "tests/test_rate_limit.py", "tests/test_login_lockout.py",
                 "tests/test_token_lifecycle.py", "tests/test_security_startup.py", "-q"],
                backend, env=BACKEND_ENV)
        if include_network:
            add(checks, "pip-audit", "Python dependency audit (network)",
                [py, "-m", "pip_audit", "-r", str(backend / "requirements.txt"), "--strict", "--desc", "on"],
                root, required=False, allow_network=True)
        else:
            add(checks, "pip-audit", "Python dependency audit (network)", None, root,
                required=False, allow_network=True,
                skip_reason="network check disabled; pass --include-network to enable")

    has_frontend = (frontend / "package.json").is_file()
    if has_frontend:
        node_modules = (frontend / "node_modules").is_dir()
        add(checks, "frontend-typecheck", "Frontend TypeScript check",
            ["npx", "tsc", "--noEmit"] if node_modules else None,
            frontend, required=True,
            skip_reason=None if node_modules else "frontend/node_modules missing; run npm ci first")
        major = node_major()
        node_ok = major in (18, 19, 20)
        if profile in ("full", "security"):
            add(checks, "frontend-build", "Frontend production build",
                ["npm", "run", "build"] if node_modules else None,
                frontend, required=True,
                skip_reason=None if node_modules else "frontend/node_modules missing")
            if (frontend / "scripts" / "check_bundle.js").is_file() and node_modules:
                add(checks, "frontend-bundle-budget", "Frontend bundle gzip budget",
                    ["node", "scripts/check_bundle.js", "--dir", "build"], frontend, required=True)
            add(checks, "frontend-unit", "Frontend Jest + axe tests",
                (["npm", "test", "--", "--watchAll=false"] if node_modules and node_ok else None),
                frontend, required=False, env={"CI": "true"},
                skip_reason=(None if node_modules and node_ok else
                             ("frontend/node_modules missing" if not node_modules else
                              f"Node {major} detected; CRA 5/Jest 27 requires Node 18-20 (see references/frontend-react.md)")))
        if profile == "security":
            if include_network and node_modules:
                add(checks, "npm-audit", "npm production dependency audit (network)",
                    ["npm", "audit", "--omit=dev", "--audit-level=high"],
                    frontend, required=False, allow_network=True)
            else:
                add(checks, "npm-audit", "npm production dependency audit (network)", None,
                    frontend, required=False, allow_network=True,
                    skip_reason="network check disabled or node_modules missing; pass --include-network")
        if (frontend / "playwright.config.ts").exists():
            if include_e2e and node_modules:
                add(checks, "frontend-e2e-list", "Playwright test discovery",
                    ["npx", "playwright", "test", "--list"], frontend, required=False, allow_network=False)
                add(checks, "frontend-e2e-login", "Playwright login spec (needs local stack)",
                    ["npx", "playwright", "test", "e2e/login.spec.ts"], frontend, required=False)
            else:
                add(checks, "frontend-e2e", "Playwright E2E (opt-in)", None, frontend, required=False,
                    skip_reason="E2E disabled; pass --include-e2e with a running stack and browsers")
    else:
        add(checks, "frontend-typecheck", "Frontend TypeScript check", None, frontend,
            required=True, skip_reason="frontend/package.json not found")

    if profile == "full" and shutil.which("docker"):
        add(checks, "compose-config", "Docker Compose config validation",
            ["docker", "compose", "config", "-q"], root, required=False)
    elif profile == "full":
        add(checks, "compose-config", "Docker Compose config validation", None, root,
            required=False, skip_reason="docker CLI not found")
    return checks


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
    env = os.environ.copy()
    env.update({k: v for k, v in check["env"].items()})
    cmd, use_shell = resolve_command(check["command"])
    started = time.monotonic()
    result = subprocess.run(
        cmd, cwd=str(cwd), env=env, capture_output=True, text=True,
        timeout=timeout, check=False, shell=use_shell,
    )
    duration = int((time.monotonic() - started) * 1000)
    output = redact((result.stdout or "") + "\n" + (result.stderr or "")).strip()
    log_path = None
    if evidence_dir is not None:
        evidence_dir.mkdir(parents=True, exist_ok=True)
        log_file = evidence_dir / f"{check['id']}.log"
        log_file.write_text(
            f"$ {display_command(check['command'])}\n# cwd: {cwd}\n# exit: {result.returncode}\n\n{output}\n",
            encoding="utf-8",
        )
        log_path = str(log_file)
    check.update({
        "status": "passed" if result.returncode == 0 else "failed",
        "exitCode": result.returncode,
        "durationMs": duration,
        "evidencePath": log_path,
        "outputTail": "\n".join(output.splitlines()[-8:]) if result.returncode != 0 else "",
    })
    return check


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="QA Engineering Suite gate runner (dry-run default)")
    parser.add_argument("--root", help="repository root (defaults to cwd/parent with backend/frontend)")
    parser.add_argument("--profile", choices=["quick", "full", "security", "e2e", "rag"], default="quick")
    parser.add_argument("--run", action="store_true", help="execute checks (default is dry-run)")
    parser.add_argument("--json", action="store_true", help="print machine-readable report")
    parser.add_argument("--include-network", action="store_true", help="allow network audit checks")
    parser.add_argument("--include-e2e", action="store_true", help="allow Playwright checks")
    parser.add_argument("--evidence-dir", help="evidence directory (default .qa-evidence/<utc>)")
    parser.add_argument("--timeout", type=int, default=900, help="per-check timeout seconds")
    args = parser.parse_args(argv)

    root = find_root(args.root)
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    evidence_dir = Path(args.evidence_dir).resolve() if args.evidence_dir else root / ".qa-evidence" / run_id
    checks = build_checks(root, args.profile, args.include_network, args.include_e2e)

    started_at = datetime.now(timezone.utc).isoformat()
    if args.run:
        for check in checks:
            try:
                run_check(check, evidence_dir, args.timeout)
            except subprocess.TimeoutExpired:
                check.update({"status": "failed", "exitCode": 124, "detail": f"timeout after {args.timeout}s"})
            except Exception as exc:  # keep report honest on runner errors
                check.update({"status": "failed", "exitCode": 125, "detail": f"runner error: {exc}"})
    finished_at = datetime.now(timezone.utc).isoformat()

    statuses = [c["status"] for c in checks]
    if args.run:
        if any(c["status"] == "failed" for c in checks):
            overall = "fail"
        elif any(c["required"] and c["status"] == "skipped" for c in checks):
            overall = "blocked"
        elif all(c["status"] == "skipped" for c in checks if c["required"]):
            overall = "blocked"
        else:
            overall = "pass"
    else:
        overall = "planned"

    report = {
        "suite": "qa-engineering-suite",
        "version": SUITE_VERSION,
        "profile": args.profile,
        "root": str(root),
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "startedAt": started_at,
        "finishedAt": finished_at,
        "dryRun": not args.run,
        "networkChecksEnabled": args.include_network,
        "e2eChecksEnabled": args.include_e2e,
        "overall": overall,
        "checks": checks,
    }

    if args.run:
        evidence_dir.mkdir(parents=True, exist_ok=True)
        (evidence_dir / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        lines = [
            f"# QA gate report ({args.profile})", "",
            f"- root: `{root}`", f"- overall: **{overall}**", f"- dryRun: {not args.run}", "",
            "| Check | Required | Status | Exit | Evidence |", "|---|---|---|---|---|",
        ]
        for c in checks:
            lines.append(
                f"| {c['id']} | {c['required']} | {c['status']} | {c.get('exitCode', '')} | "
                f"{c.get('evidencePath') or c.get('skipReason') or ''} |"
            )
        (evidence_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        report["evidenceDir"] = str(evidence_dir)

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"QA Engineering Suite {SUITE_VERSION} - profile={args.profile} overall={overall} dryRun={not args.run}")
        for c in checks:
            if c["status"] == "planned":
                print(f"  [planned] {c['id']}: {display_command(c['command'])} (cwd={c['cwd']})")
            elif c["status"] == "skipped":
                print(f"  [skipped] {c['id']}: {c.get('skipReason')}")
            else:
                print(f"  [{c['status']}] {c['id']} exit={c.get('exitCode')} evidence={c.get('evidencePath')}")
                if c.get("outputTail"):
                    for line in c["outputTail"].splitlines():
                        print(f"      {line}")
        if args.run:
            print(f"report: {evidence_dir / 'report.json'}")
        else:
            print("dry run only - no project commands executed. Re-run with --run after approval.")
    if not args.run:
        return 0
    return 0 if overall == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
