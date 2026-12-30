#!/usr/bin/env python3
"""Read-only stack detector for the QA Engineering Suite."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path


def read_text(path: Path, limit: int = 200_000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")[:limit]
    except Exception:
        return ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Detect repository stack vs QA suite assumptions")
    parser.add_argument("--root", default=".", help="repository root")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    mismatches: list[str] = []
    facts: dict[str, object] = {"root": str(root)}

    backend = root / "backend"
    frontend = root / "frontend"
    facts["backend"] = {"path": str(backend), "present": backend.is_dir()}
    if backend.is_dir():
        req = read_text(backend / "requirements.txt")
        facts["backend"].update({
            "fastapi": "fastapi" in req.lower(),
            "sqlalchemy": "sqlalchemy" in req.lower(),
            "alembic": "alembic" in req.lower(),
            "pytest": "pytest" in req.lower(),
            "venv": (backend / "venv").is_dir() or (backend / ".venv").is_dir(),
            "pytest_ini": (backend / "pytest.ini").is_file(),
            "alembic_ini": (backend / "alembic.ini").is_file(),
            "tests": len(list((backend / "tests").glob("test_*.py"))) if (backend / "tests").is_dir() else 0,
        })
        if not facts["backend"]["fastapi"]:
            mismatches.append("backend/requirements.txt has no fastapi marker")
        if not facts["backend"]["alembic_ini"]:
            mismatches.append("backend/alembic.ini missing (migration gate will be skipped)")

    facts["frontend"] = {"path": str(frontend), "present": frontend.is_dir()}
    if (frontend / "package.json").is_file():
        try:
            pkg = json.loads(read_text(frontend / "package.json"))
        except Exception:
            pkg = {}
        deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
        scripts = pkg.get("scripts", {})
        framework = "unknown"
        if "react-scripts" in deps:
            framework = "create-react-app"
        elif "vite" in deps:
            framework = "vite"
        facts["frontend"].update({
            "framework": framework,
            "react": "react" in deps,
            "typescript": "typescript" in deps,
            "mui": "@mui/material" in deps,
            "playwright": "@playwright/test" in deps,
            "node_engine": pkg.get("engines", {}).get("node"),
            "scripts": sorted(scripts.keys()),
            "node_modules": (frontend / "node_modules").is_dir(),
            "nvmrc": read_text(frontend.parent / ".nvmrc").strip() or read_text(frontend / ".nvmrc").strip(),
        })
        if framework == "create-react-app":
            mismatches.append("briefing said React/Vite; repository uses Create React App (react-scripts)")
        elif framework == "unknown":
            mismatches.append("frontend framework not detected (neither react-scripts nor vite)")
        if not facts["frontend"]["playwright"]:
            mismatches.append("Playwright not present; E2E gate will be skipped")

    compose = read_text(root / "docker-compose.yml")
    deploy = read_text(root / "deploy" / "docker-compose.yml")
    facts["compose"] = {
        "root_present": bool(compose),
        "deploy_present": bool(deploy),
        "db_type_postgres": bool(re.search(r"DB_TYPE\s*[:=]\s*[\"']?postgres", compose + deploy, re.I)),
        "run_startup_bootstrap_false": bool(re.search(r"RUN_STARTUP_BOOTSTRAP\s*[:=]\s*[\"']?false", compose + deploy, re.I)),
        "use_sqlite_mentioned": "USE_SQLITE" in (compose + deploy),
        "frontend_dockerfile": (frontend / "Dockerfile").is_file(),
    }
    if facts["compose"]["use_sqlite_mentioned"]:
        mismatches.append("compose references USE_SQLITE, which the app does not read (use DB_TYPE=postgres)")
    if facts["compose"]["root_present"] and not facts["compose"]["db_type_postgres"]:
        mismatches.append("compose files do not set DB_TYPE=postgres")

    workflows = root / ".github" / "workflows"
    ci = []
    if workflows.is_dir():
        for wf in sorted(workflows.glob("*.yml")):
            text = read_text(wf)
            ci.append({
                "file": wf.name,
                "pytest": "pytest" in text,
                "coverage": "--cov" in text or "cov-fail-under" in text,
                "tsc": "tsc --noEmit" in text,
                "build": "npm run build" in text,
                "alembic": "alembic upgrade" in text,
                "pip_audit": "pip-audit" in text,
                "npm_audit": "npm audit" in text,
                "codeql": "codeql" in text.lower(),
                "playwright": "playwright" in text.lower(),
            })
    facts["ci"] = ci

    skills = {
        "project_dsh": str(root / ".dsh" / "skills" / "qa-engineering-suite" / "SKILL.md"),
        "project_agents": str(root / ".agents" / "skills" / "qa-engineering-suite" / "SKILL.md"),
        "user_dsh": str(Path(os.environ.get("USERPROFILE", "~")) / ".dsh" / "skills" / "qa-engineering-suite" / "SKILL.md"),
    }
    facts["skill_roots"] = {k: {"path": v, "installed": Path(v).is_file()} for k, v in skills.items()}

    payload = {
        "suite": "qa-engineering-suite",
        "version": "0.7.0",
        "facts": facts,
        "mismatches": mismatches,
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"Stack check: {root}")
        print(f"  Backend: {facts['backend']}")
        print(f"  Frontend: {facts['frontend']}")
        print(f"  Compose: {facts['compose']}")
        print(f"  CI workflows: {len(ci)}")
        print("  Skill roots:")
        for name, info in facts["skill_roots"].items():
            print(f"    {name}: {'INSTALLED' if info['installed'] else 'not installed'}  {info['path']}")
        if mismatches:
            print("  Mismatches / advisories:")
            for m in mismatches:
                print(f"    - {m}")
        else:
            print("  No mismatches detected.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

