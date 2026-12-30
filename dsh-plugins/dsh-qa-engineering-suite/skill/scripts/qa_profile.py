#!/usr/bin/env python3
"""Project profile loading, stack detection and validation for qa-engineering-suite.

`.qa-suite.yml` is accepted as JSON-compatible YAML. PyYAML is used when it is
installed; otherwise the JSON subset is parsed with the standard library so the
suite never gains a hard runtime dependency.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

SUITE_VERSION = "0.6.0"
PROFILE_FILENAMES = (".qa-suite.yml", ".qa-suite.json")
DIMENSIONS = ["Functional", "Security", "Reliability", "UX", "RAG Memory", "Performance"]
PROFILES = ["quick", "full", "security", "e2e", "rag"]
ADAPTERS = ["fastapi-react", "fastapi", "django", "express", "next", "vue", "generic"]
SCRIPT_DIR = Path(__file__).resolve().parent

BACKEND_TEST_ENV = {
    "DB_TYPE": "sqlite",
    "ENVIRONMENT": "development",
    "SECRET_KEY": "qa-test-secret-key",
    "DEFAULT_ADMIN_PASSWORD": "admin123",
    "ALLOWED_HOSTS": "testserver,localhost,127.0.0.1",
}

ALLOWED_ENV_KEYS = {
    # Cross-platform basics required by runtimes/build tools. Secrets and
    # provider keys are intentionally NOT inherited by default.
    "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "OS",
    "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA",
    "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "TEMP", "TMP", "TMPDIR",
    "LANG", "LC_ALL", "LC_CTYPE", "TERM", "CI", "NO_COLOR", "FORCE_COLOR",
    "NODE_ENV", "NPM_CONFIG_CACHE", "VIRTUAL_ENV", "PYTHONPATH",
}


def redact_text(text: str, extra_secrets: list[str] | None = None) -> str:
    """Redact key-shaped material and literal secret values from captured output."""
    patterns = [
        r"sk-[A-Za-z0-9_-]{20,}",
        r"ghp_[A-Za-z0-9]{20,}",
        r"github_pat_[A-Za-z0-9_]{20,}",
        r"AKIA[0-9A-Z]{16}",
        r"AIza[0-9A-Za-z_-]{20,}",
        r"xox[baprs]-[A-Za-z0-9-]{10,}",
        r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}",
        r"(?i)(bearer\s+)[A-Za-z0-9._~+/-]{12,}",
        r"(?i)((?:password|passwd|secret|api[_-]?key|access[_-]?token)\s*[=:]\s*)[^\s\"',;]{6,}",
    ]
    result = text
    for pattern in patterns:
        replacement = r"\1[REDACTED]" if "(?i)" in pattern and pattern.startswith("(?i)(") else "[REDACTED]"
        result = re.sub(pattern, replacement, result)
    for value in extra_secrets or []:
        if value and len(value) >= 6:
            result = result.replace(value, "[REDACTED]")
    return result


def _load_text_profile(path: Path) -> tuple[dict[str, Any], str | None]:
    text = path.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore
        data = yaml.safe_load(text)
        if not isinstance(data, dict):
            return {}, "profile root must be a mapping/object"
        return data, None
    except ImportError:
        pass
    except Exception as exc:  # pragma: no cover - defensive around PyYAML errors
        return {}, f"YAML parse error: {exc}"
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return {}, (
            "profile is not JSON-compatible YAML and PyYAML is unavailable: "
            f"{exc.msg} (line {exc.lineno})"
        )
    if not isinstance(data, dict):
        return {}, "profile root must be a JSON object"
    return data, None


def find_profile(root: Path, explicit: str | Path | None = None) -> tuple[Path | None, dict[str, Any] | None, str | None]:
    if explicit:
        path = Path(explicit)
        if not path.is_absolute():
            path = root / path
        if not path.is_file():
            return path, None, f"profile file not found: {path}"
        data, err = _load_text_profile(path)
        return path, data if err is None else None, err
    for name in PROFILE_FILENAMES:
        candidate = root / name
        if candidate.is_file():
            data, err = _load_text_profile(candidate)
            return candidate, data if err is None else None, err
    return None, None, None


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _dependency_names(package_json: dict[str, Any]) -> set[str]:
    names: set[str] = set()
    for key in ("dependencies", "devDependencies", "peerDependencies"):
        section = package_json.get(key)
        if isinstance(section, dict):
            names.update(str(k).lower() for k in section)
    return names


def _python_has_dependency(root: Path, name: str) -> bool:
    lower = re.escape(name.lower())
    # Dependencies in requirements/pyproject/setup metadata (skip comments).
    for candidate in (
        root / "backend" / "requirements.txt",
        root / "requirements.txt",
        root / "backend" / "pyproject.toml",
        root / "pyproject.toml",
        root / "setup.py",
        root / "setup.cfg",
    ):
        if not candidate.is_file():
            continue
        try:
            lines = candidate.read_text(encoding="utf-8", errors="ignore").splitlines()
        except OSError:
            continue
        for raw in lines:
            line = raw.split("#", 1)[0].strip().lower()
            if not line:
                continue
            if candidate.suffix == ".toml":
                if re.search(rf'["\']{lower}(?:\[|[<>=!~\s"]|$)', line):
                    return True
            elif re.search(rf'^(?:["\']?{lower})(?:\[|[<>=!~\s"\']|$)', line):
                return True
            elif re.search(rf'["\']{lower}(?:\[|[<>=!~\s]|$)', line):
                return True
    # Imports in application source (docstrings/comments are not imports).
    import_pattern = re.compile(rf"(?m)^\s*(?:from|import)\s+{lower}(?:\.|\s|$)")
    for candidate in (root / "backend" / "app", root / "app"):
        if candidate.is_dir():
            for py_file in list(candidate.rglob("*.py"))[:200]:
                try:
                    text = py_file.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                if import_pattern.search(text):
                    return True
    return False


def detect_adapter(root: Path) -> str:
    frontend_pkg = _read_json(root / "frontend" / "package.json") if (root / "frontend" / "package.json").is_file() else {}
    root_pkg = _read_json(root / "package.json") if (root / "package.json").is_file() else {}
    backend_pkg = _read_json(root / "backend" / "package.json") if (root / "backend" / "package.json").is_file() else {}
    front_deps = _dependency_names(frontend_pkg)
    root_deps = _dependency_names(root_pkg)
    backend_deps = _dependency_names(backend_pkg)
    has_manage_py = any((root / p / "manage.py").is_file() for p in (".", "backend"))
    has_django = has_manage_py or _python_has_dependency(root, "django")
    has_fastapi = _python_has_dependency(root, "fastapi")
    if has_django:
        return "django"
    if "next" in front_deps or "next" in root_deps:
        return "next"
    if "vue" in front_deps or "vue" in root_deps:
        return "vue"
    if "express" in backend_deps or "express" in root_deps:
        return "express"
    if has_fastapi and (frontend_pkg or root_pkg):
        return "fastapi-react"
    if has_fastapi:
        return "fastapi"
    if frontend_pkg and ("react" in front_deps or "react" in root_deps):
        return "fastapi-react"
    return "generic"


def _python_candidates(root: Path, adapter: str) -> list[str]:
    candidates = []
    for base in ("backend/venv", ".venv", "venv"):
        candidates.append(f"{base}/Scripts/python.exe")
        candidates.append(f"{base}/bin/python")
    candidates.extend(["python3", "python"])
    return candidates


def _check(
    title: str,
    dimension: str,
    command: list[str] | None,
    cwd: str = ".",
    required: bool = True,
    **extra: Any,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "title": title,
        "dimension": dimension,
        "command": command,
        "cwd": cwd,
        "required": required,
        "env": {},
    }
    data.update(extra)
    return data


def _frontend_checks(root: Path, adapter: str) -> dict[str, dict[str, Any]]:
    frontend = root / "frontend"
    pkg_path = frontend / "package.json"
    if not pkg_path.is_file():
        return {}
    pkg = _read_json(pkg_path)
    scripts = pkg.get("scripts") if isinstance(pkg.get("scripts"), dict) else {}
    checks: dict[str, dict[str, Any]] = {}
    tsconfig = frontend / "tsconfig.json"
    checks["frontend-typecheck"] = _check(
        "Frontend TypeScript check",
        "UX",
        ["npx", "tsc", "--noEmit"] if tsconfig.is_file() else ["npm", "run", "typecheck"],
        cwd="frontend",
        required=True,
        when={"pathExists": "frontend/node_modules"},
    )
    if "build" in scripts:
        checks["frontend-build"] = _check(
            "Frontend production build",
            "UX",
            ["npm", "run", "build"],
            cwd="frontend",
            required=True,
            when={"pathExists": "frontend/node_modules"},
        )
    if (frontend / "scripts" / "check_bundle.js").is_file():
        checks["frontend-bundle-budget"] = _check(
            "Frontend bundle gzip budget",
            "UX",
            ["node", "scripts/check_bundle.js", "--dir", "build"],
            cwd="frontend",
            required=False,
            when={"pathExistsAll": ["frontend/node_modules", "frontend/scripts/check_bundle.js"]},
        )
    unit_cmd = ["npm", "test", "--", "--watchAll=false"] if adapter in ("fastapi-react", "fastapi") else ["npm", "test"]
    if "test" in scripts:
        checks["frontend-unit"] = _check(
            "Frontend unit tests",
            "UX",
            unit_cmd,
            cwd="frontend",
            required=False,
            env={"CI": "true"},
            when={"pathExists": "frontend/node_modules", "nodeMajorIn": [18, 19, 20]} if adapter in ("fastapi-react", "fastapi") else {"pathExists": "frontend/node_modules"},
        )
    if (frontend / "playwright.config.ts").exists() or (frontend / "playwright.config.js").exists():
        checks["frontend-e2e-list"] = _check(
            "Playwright test discovery",
            "UX",
            ["npx", "playwright", "test", "--list"],
            cwd="frontend",
            required=False,
            requiresFlag="e2e",
            when={"pathExists": "frontend/node_modules"},
        )
        checks["frontend-e2e-login"] = _check(
            "Playwright login spec (needs local stack)",
            "UX",
            ["npx", "playwright", "test", "e2e/login.spec.ts"],
            cwd="frontend",
            required=False,
            requiresFlag="e2e",
            when={"pathExists": "frontend/node_modules"},
        )
    return checks


def default_profile(root: Path) -> dict[str, Any]:
    """Detection-derived portable profile for projects without .qa-suite.yml."""
    root = root.resolve()
    adapter = detect_adapter(root)
    checks: dict[str, dict[str, Any]] = {
        "stack-check": _check(
            "Stack detector (read-only)",
            "Functional",
            ["{suite_python}", "{scripts}/check_stack.py", "--root", "{root}", "--json"],
            required=False,
            timeoutSeconds=60,
        ),
        "secret-scan": _check(
            "Secret scan (redacted)",
            "Security",
            ["{suite_python}", "{scripts}/scan_secrets.py", "--root", "{root}", "--json"],
            required=True,
            timeoutSeconds=120,
        ),
    }
    backend = root / "backend"
    app_dir = backend / "app"
    tests_dir = backend / "tests"
    has_fastapi_layout = app_dir.is_dir() and tests_dir.is_dir() and adapter in ("fastapi-react", "fastapi")
    if has_fastapi_layout:
        python = "{python}"
        checks.update({
            "backend-syntax": _check(
                "Backend syntax compile", "Functional",
                [python, "-c", "import pathlib; [compile(p.read_text(encoding='utf-8'), str(p), 'exec') for p in list(pathlib.Path('app').rglob('*.py'))]; print('py_compile ok')"],
                cwd="backend", env=dict(BACKEND_TEST_ENV),
            ),
            "backend-pytest": _check("Backend pytest (quick)", "Functional", [python, "-m", "pytest", "tests", "-q"], cwd="backend", env=dict(BACKEND_TEST_ENV)),
            "backend-coverage": _check(
                "Backend pytest + coverage floor 55%", "Functional",
                [python, "-m", "pytest", "tests", "-q", "--cov=app", "--cov-report=term-missing", "--cov-fail-under=55"],
                cwd="backend", env=dict(BACKEND_TEST_ENV),
            ),
            "alembic-offline-sql": _check(
                "Alembic offline SQL render (read-only)", "Reliability",
                [python, "-m", "alembic", "upgrade", "head", "--sql"], cwd="backend",
                env=dict(BACKEND_TEST_ENV),
                when={"pathExists": "backend/alembic.ini"},
            ),
            "backend-ai-eval": _check(
                "Offline AI/RAG golden eval (fake mode)", "RAG Memory",
                [python, "scripts/ai_eval.py", "--mode", "fake"], cwd="backend",
                env=dict(BACKEND_TEST_ENV),
                when={"pathExists": "backend/scripts/ai_eval.py"},
            ),
            "rag-readiness": _check(
                "RAG/memory evaluation readiness report", "RAG Memory",
                ["{suite_python}", "{scripts}/rag_eval_readiness.py", "--root", "{root}", "--json"],
                required=False,
                when={"pathExists": "backend/app"},
            ),
            "backend-rag-tests": _check(
                "RAG / memory / eval backend tests", "RAG Memory",
                [python, "-m", "pytest", "tests/test_rag_service.py", "tests/test_ai_memory.py",
                 "tests/test_ai_eval.py", "tests/test_ai_legacy_guards.py", "-q"],
                cwd="backend", env=dict(BACKEND_TEST_ENV),
            ),
            "backend-security-tests": _check(
                "Backend security/authz tests", "Security",
                [python, "-m", "pytest", "tests/test_authorization.py", "tests/test_health_and_auth.py",
                 "tests/test_rate_limit.py", "tests/test_login_lockout.py",
                 "tests/test_token_lifecycle.py", "tests/test_security_startup.py", "-q"],
                cwd="backend", env=dict(BACKEND_TEST_ENV),
            ),
            "pip-audit": _check(
                "Python dependency audit (network)", "Security",
                [python, "-m", "pip_audit", "-r", "requirements.txt", "--strict", "--desc", "on"],
                cwd="backend", required=False, allowNetwork=True, requiresFlag="network",
            ),
        })
    elif adapter == "django":
        django_manage = "manage.py" if (root / "manage.py").is_file() else "backend/manage.py"
        cwd = "." if django_manage == "manage.py" else "backend"
        checks.update({
            "django-check": _check("Django system check", "Functional", ["{python}", "manage.py", "check"], cwd=cwd),
            "django-migrations": _check("Django missing migrations check", "Reliability", ["{python}", "manage.py", "makemigrations", "--check", "--dry-run"], cwd=cwd),
            "django-tests": _check("Django test suite", "Functional", ["{python}", "manage.py", "test"], cwd=cwd),
            "pip-audit": _check(
                "Python dependency audit (network)", "Security",
                ["{python}", "-m", "pip_audit", "-r", "requirements.txt", "--strict", "--desc", "on"],
                required=False, allowNetwork=True, requiresFlag="network",
            ),
        })
        checks["django-tests"]["required"] = True
        checks["django-tests"]["dimension"] = "Functional"
    elif adapter in ("express", "next", "vue", "generic"):
        root_pkg = root / "package.json"
        backend_pkg = backend / "package.json"
        if backend_pkg.is_file():
            backend_scripts = _read_json(backend_pkg).get("scripts") if isinstance(_read_json(backend_pkg).get("scripts"), dict) else {}
            if "test" in backend_scripts:
                checks["node-backend-test"] = _check("Node backend test suite", "Functional", ["npm", "test"], cwd="backend")
            if "lint" in backend_scripts:
                checks["node-backend-lint"] = _check("Node backend lint", "Functional", ["npm", "run", "lint"], cwd="backend", required=False)
        elif root_pkg.is_file() and adapter in ("express",):
            root_scripts = _read_json(root_pkg).get("scripts") if isinstance(_read_json(root_pkg).get("scripts"), dict) else {}
            if "test" in root_scripts:
                checks["node-backend-test"] = _check("Node backend test suite", "Functional", ["npm", "test"])
            if "lint" in root_scripts:
                checks["node-backend-lint"] = _check("Node backend lint", "Functional", ["npm", "run", "lint"], required=False)
        elif root_pkg.is_file() and adapter in ("next", "vue"):
            root_scripts = _read_json(root_pkg).get("scripts") if isinstance(_read_json(root_pkg).get("scripts"), dict) else {}
            if "build" in root_scripts:
                checks["frontend-build"] = _check("Application production build", "UX", ["npm", "run", "build"])
            if "test" in root_scripts:
                checks["frontend-unit"] = _check("Application unit tests", "UX", ["npm", "test"], required=False, env={"CI": "true"})

    checks.update(_frontend_checks(root, adapter))
    if adapter not in ("express",):
        checks.setdefault(
            "compose-config",
            _check(
                "Docker Compose config validation", "Reliability",
                ["docker", "compose", "config", "-q"], required=False,
                when={"commandExists": "docker"},
            ),
        )
    # Include a deterministic list of profiles with sensible required dimensions.
    profiles = {
        "quick": {
            "checks": [cid for cid in ("stack-check", "secret-scan", "backend-syntax", "backend-pytest", "django-check", "node-backend-test", "frontend-typecheck") if cid in checks],
            "requiredDimensions": ["Functional", "Security"] + (["UX"] if any(k.startswith("frontend") and checks[k].get("dimension") == "UX" for k in checks) else []),
        },
        "full": {
            "checks": [cid for cid in (
                "stack-check", "secret-scan", "backend-syntax", "backend-pytest", "backend-coverage",
                "alembic-offline-sql", "backend-ai-eval", "rag-readiness", "django-check", "django-migrations",
                "django-tests", "node-backend-test", "node-backend-lint", "frontend-typecheck",
                "frontend-build", "frontend-bundle-budget", "frontend-unit", "compose-config",
            ) if cid in checks],
            "requiredDimensions": ["Functional", "Security", "Reliability", "UX", "RAG Memory", "Performance"],
        },
        "security": {
            "checks": [cid for cid in (
                "stack-check", "secret-scan", "backend-security-tests", "pip-audit",
                "frontend-typecheck", "frontend-build", "npm-audit",
            ) if cid in checks],
            "requiredDimensions": ["Security"],
        },
        "e2e": {
            "checks": [cid for cid in (
                "stack-check", "secret-scan", "backend-pytest", "django-tests", "frontend-typecheck",
                "frontend-e2e-list", "frontend-e2e-login",
            ) if cid in checks],
            "requiredDimensions": ["UX"],
        },
        "rag": {
            "checks": [cid for cid in (
                "stack-check", "secret-scan", "backend-rag-tests", "backend-ai-eval", "rag-readiness",
            ) if cid in checks],
            "requiredDimensions": ["RAG Memory"],
        },
    }
    if "npm-audit" not in checks and (root / "frontend" / "node_modules").is_dir():
        checks["npm-audit"] = _check(
            "npm production dependency audit (network)", "Security",
            ["npm", "audit", "--omit=dev", "--audit-level=high"],
            cwd="frontend", required=False, allowNetwork=True, requiresFlag="network",
            when={"pathExists": "frontend/node_modules"},
        )
    # Ensure every check referenced by a profile exists and every profile only
    # references checks that are defined.
    for name, spec in profiles.items():
        spec["checks"] = [cid for cid in spec["checks"] if cid in checks]
    return {
        "version": 1,
        "adapter": adapter,
        "project": root.name,
        "runtime": {
            "pythonCandidates": _python_candidates(root, adapter),
            "env": {
                "passThrough": [
                    "E2E_EMAIL", "E2E_PASSWORD", "E2E_VISITOR_EMAIL",
                    "E2E_VISITOR_PASSWORD", "E2E_BASE_URL",
                ],
                "set": {},
            },
        },
        "checks": checks,
        "profiles": profiles,
    }


def validate_profile(profile: dict[str, Any], root: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(profile, dict):
        return ["profile root must be an object"], []
    if profile.get("version") != 1:
        errors.append("version must be 1")
    adapter = profile.get("adapter")
    if adapter not in ADAPTERS:
        warnings.append(f"adapter {adapter!r} is not one of {ADAPTERS}; generic commands will be used")
    checks = profile.get("checks")
    if not isinstance(checks, dict) or not checks:
        errors.append("checks must be a non-empty object mapping check-id -> definition")
        checks = {}
    profiles = profile.get("profiles")
    if not isinstance(profiles, dict):
        errors.append("profiles must be an object")
        profiles = {}
    for cid, definition in checks.items():
        if not isinstance(definition, dict):
            errors.append(f"check {cid!r} must be an object")
            continue
        if not isinstance(definition.get("title"), str) or not definition.get("title"):
            errors.append(f"check {cid!r} needs a non-empty title")
        dimension = definition.get("dimension")
        if dimension not in DIMENSIONS:
            errors.append(f"check {cid!r} has invalid dimension {dimension!r}")
        command = definition.get("command")
        if command is None and "skipReason" not in definition:
            # A null command is acceptable only for explicitly skipped checks.
            warnings.append(f"check {cid!r} has no command; it will be skipped")
        elif command is not None and (not isinstance(command, list) or not command or not all(isinstance(part, str) for part in command)):
            errors.append(f"check {cid!r} command must be a non-empty string array")
        cwd = definition.get("cwd", ".")
        if not isinstance(cwd, str):
            errors.append(f"check {cid!r} cwd must be a string")
        when = definition.get("when")
        if when is not None and not isinstance(when, dict):
            errors.append(f"check {cid!r} when must be an object")
        if isinstance(when, dict):
            allowed = {"pathExists", "pathExistsAll", "pathExistsAny", "commandExists", "nodeMajorIn"}
            for key in when:
                if key not in allowed:
                    errors.append(f"check {cid!r} has unsupported when condition {key!r}")
    required_profiles = {"quick", "full", "security", "rag"}
    missing_profiles = sorted(required_profiles - set(profiles))
    if missing_profiles:
        errors.append(f"profiles missing required entries: {', '.join(missing_profiles)}")
    for pname, spec in profiles.items():
        if pname not in PROFILES:
            warnings.append(f"unknown profile {pname!r}; qa_gate only accepts {PROFILES}")
        if not isinstance(spec, dict):
            errors.append(f"profile {pname!r} must be an object")
            continue
        selected = spec.get("checks", [])
        if not isinstance(selected, list):
            errors.append(f"profile {pname!r} checks must be a list")
            selected = []
        for cid in selected:
            if cid not in checks:
                errors.append(f"profile {pname!r} references unknown check {cid!r}")
        dims = spec.get("requiredDimensions", [])
        if not isinstance(dims, list) or any(d not in DIMENSIONS for d in dims):
            errors.append(f"profile {pname!r} requiredDimensions must be a subset of {DIMENSIONS}")
    runtime = profile.get("runtime") or {}
    if not isinstance(runtime, dict):
        errors.append("runtime must be an object")
    else:
        candidates = runtime.get("pythonCandidates", [])
        if candidates is not None and (not isinstance(candidates, list) or not all(isinstance(x, str) for x in candidates)):
            errors.append("runtime.pythonCandidates must be a list of strings")
        env = runtime.get("env")
        if env is not None and not isinstance(env, dict):
            errors.append("runtime.env must be an object")
    # Non-fatal environment checks.
    for cid, definition in checks.items():
        if not isinstance(definition, dict):
            continue
        cwd = definition.get("cwd", ".")
        if isinstance(cwd, str) and not (root / cwd).is_dir():
            warnings.append(f"check {cid!r} cwd does not exist yet: {cwd}")
        when = definition.get("when")
        if isinstance(when, dict):
            paths: list[str] = []
            if isinstance(when.get("pathExists"), str):
                paths.append(when["pathExists"])
            if isinstance(when.get("pathExistsAll"), list):
                paths.extend(str(p) for p in when["pathExistsAll"])
            if isinstance(when.get("pathExistsAny"), list):
                if not any((root / str(p)).exists() for p in when["pathExistsAny"]):
                    warnings.append(f"check {cid!r} condition pathExistsAny has no matching path")
                paths = []
            for p in paths:
                if not (root / p).exists():
                    warnings.append(f"check {cid!r} waits for path: {p}")
    return errors, warnings


def _resolve_token(token: str, mapping: dict[str, str]) -> str:
    result = token
    for key, value in mapping.items():
        result = result.replace("{" + key + "}", value)
    return result


def resolve_runtime(profile: dict[str, Any], root: Path) -> dict[str, str]:
    runtime = profile.get("runtime") if isinstance(profile.get("runtime"), dict) else {}
    candidates = runtime.get("pythonCandidates") if isinstance(runtime.get("pythonCandidates"), list) else []
    if not candidates:
        candidates = ["python3", "python"]
    python = sys.executable
    for candidate in candidates:
        candidate_text = str(candidate)
        candidate_path = Path(candidate_text)
        if not candidate_path.is_absolute():
            candidate_path = root / candidate_text
        if candidate_path.is_file():
            python = str(candidate_path)
            break
        found = shutil.which(candidate_text)
        if found:
            python = found
            break
    return {
        "python": python,
        "suite_python": sys.executable,
        "scripts": str(SCRIPT_DIR),
        "root": str(root),
    }


def env_for_check(profile: dict[str, Any], check_env: dict[str, Any] | None) -> dict[str, str]:
    """Minimal inherited environment plus profile pass-through and check overrides."""
    runtime = profile.get("runtime") if isinstance(profile.get("runtime"), dict) else {}
    env_cfg = runtime.get("env") if isinstance(runtime.get("env"), dict) else {}
    pass_through = env_cfg.get("passThrough") if isinstance(env_cfg.get("passThrough"), list) else []
    allowed = set(ALLOWED_ENV_KEYS) | {str(k) for k in pass_through}
    env = {k: v for k, v in os.environ.items() if k in allowed}
    for key, value in (env_cfg.get("set") or {}).items():
        if value is not None:
            env[str(key)] = str(value)
    for key, value in (check_env or {}).items():
        if value is not None:
            env[str(key)] = str(value)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    return env


def _node_major() -> int | None:
    exe = shutil.which("node")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "-v"], capture_output=True, text=True, timeout=10, check=False).stdout.strip()
        match = re.match(r"v?(\d+)", out)
        return int(match.group(1)) if match else None
    except Exception:
        return None


def _condition_skip(condition: dict[str, Any], root: Path, check_id: str) -> str | None:
    if not isinstance(condition, dict):
        return None
    if isinstance(condition.get("pathExists"), str) and not (root / condition["pathExists"]).exists():
        return f"missing path: {condition['pathExists']}"
    if isinstance(condition.get("pathExistsAll"), list):
        missing = [str(p) for p in condition["pathExistsAll"] if not (root / str(p)).exists()]
        if missing:
            return f"missing path(s): {', '.join(missing)}"
    if isinstance(condition.get("pathExistsAny"), list):
        if not any((root / str(p)).exists() for p in condition["pathExistsAny"]):
            return f"none of the paths exist: {', '.join(str(p) for p in condition['pathExistsAny'])}"
    if isinstance(condition.get("commandExists"), str) and not shutil.which(condition["commandExists"]):
        return f"{condition['commandExists']} CLI not found"
    if isinstance(condition.get("nodeMajorIn"), list):
        major = _node_major()
        allowed = [int(v) for v in condition["nodeMajorIn"] if isinstance(v, int)]
        if major not in allowed:
            if check_id == "frontend-unit":
                return f"Node {major} detected; CRA 5/Jest 27 requires Node 18-20 (see references/frontend-react.md)"
            return f"Node {major} detected; requires Node {', '.join(str(v) for v in allowed)}"
    return None


def build_profile_checks(
    root: Path,
    profile_data: dict[str, Any],
    profile_name: str,
    include_network: bool,
    include_e2e: bool,
) -> list[dict[str, Any]]:
    profiles = profile_data.get("profiles") if isinstance(profile_data.get("profiles"), dict) else {}
    spec = profiles.get(profile_name)
    if not isinstance(spec, dict):
        raise ValueError(f"profile {profile_name!r} is not defined in .qa-suite.yml")
    checks_defs = profile_data.get("checks") if isinstance(profile_data.get("checks"), dict) else {}
    mapping = resolve_runtime(profile_data, root)
    output: list[dict[str, Any]] = []
    for entry in spec.get("checks", []):
        if isinstance(entry, str):
            cid, override = entry, {}
        elif isinstance(entry, dict) and isinstance(entry.get("id"), str):
            cid, override = entry["id"], {k: v for k, v in entry.items() if k != "id"}
        else:
            continue
        definition = checks_defs.get(cid)
        if not isinstance(definition, dict):
            continue
        merged = {**definition, **override}
        command = merged.get("command")
        resolved_command = None
        if isinstance(command, list):
            resolved_command = [_resolve_token(str(part), mapping) for part in command]
        cwd = str(merged.get("cwd", "."))
        cwd_path = (root / cwd).resolve()
        env = env_for_check(profile_data, merged.get("env") if isinstance(merged.get("env"), dict) else {})
        skip_reason = None
        requires = merged.get("requiresFlag")
        if requires == "network" and not include_network:
            skip_reason = "network check disabled; pass --include-network to enable"
        elif requires == "e2e" and not include_e2e:
            skip_reason = "E2E disabled; pass --include-e2e with a running stack and browsers"
        if skip_reason is None:
            skip_reason = _condition_skip(merged.get("when") or {}, root, cid)
        if skip_reason is None and resolved_command is None:
            # A null command is an explicit skip entry (kept for report visibility).
            skip_reason = "check is marked skipped in the project profile"
        if skip_reason is None and not cwd_path.is_dir():
            skip_reason = f"cwd missing: {cwd_path}"
        output.append({
            "id": cid,
            "title": str(merged.get("title", cid)),
            "dimension": str(merged.get("dimension", "Functional")),
            "command": resolved_command,
            "cwd": str(cwd_path),
            "required": bool(merged.get("required", True)),
            "env": env,
            "status": "skipped" if skip_reason else "planned",
            "skipReason": skip_reason,
            "allowNetwork": bool(merged.get("allowNetwork", requires == "network")),
            "timeoutSeconds": merged.get("timeoutSeconds"),
        })
    return output


def profile_fingerprint(profile_data: dict[str, Any]) -> str:
    """Stable short fingerprint for report metadata (not a cryptographic signature)."""
    return json.dumps(profile_data, sort_keys=True, separators=(",", ":"))


def init_profile(root: Path, force: bool = False) -> tuple[Path, dict[str, Any], bool]:
    root = root.resolve()
    existing = root / PROFILE_FILENAMES[0]
    if existing.exists() and not force:
        return existing, default_profile(root), False
    profile = default_profile(root)
    path = root / PROFILE_FILENAMES[0]
    path.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8", newline="\n")
    return path, profile, True


def doctor(root: Path, explicit: str | Path | None = None) -> tuple[Path | None, dict[str, Any] | None, list[str], list[str]]:
    path, data, load_error = find_profile(root, explicit)
    if load_error:
        return path, None, [load_error], []
    if path is None or data is None:
        return None, None, ["no .qa-suite.yml or .qa-suite.json found; run qa_gate.py --init to create one"], []
    errors, warnings = validate_profile(data, root)
    return path, data, errors, warnings
