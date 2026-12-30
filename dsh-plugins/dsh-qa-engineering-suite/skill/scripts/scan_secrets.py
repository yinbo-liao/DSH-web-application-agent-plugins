#!/usr/bin/env python3
"""Read-only secret scan with redacted output (no raw secrets printed)."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

EXCLUDE_DIRS = {
    ".git", "node_modules", "venv", ".venv", "env", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", "build", "dist", "coverage", "playwright-report",
    "test-results", ".qa-evidence", ".next", ".dsh",
}
SKIP_EXT = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".gz", ".tar",
    ".whl", ".exe", ".dll", ".so", ".dylib", ".sqlite", ".db", ".woff", ".woff2",
    ".ttf", ".eot", ".mp4", ".mp3", ".pyc", ".map",
}
PATTERNS = [
    ("deepseek-key", re.compile(r"sk-[A-Za-z0-9_-]{20,}")),
    ("aws-access-key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("github-token", re.compile(r"(?:ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})")),
    ("private-key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("openai-anthropic-token", re.compile(r"(?:OPENAI_API_KEY|ANTHROPIC_AUTH_TOKEN)\s*[=:]\s*[\"']?sk-[A-Za-z0-9_-]{10,}")),
]
PLACEHOLDER = re.compile(r"(example|changeme|change-me|your[-_]|placeholder|dummy|redacted|<[^>]+>)", re.I)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Secret scan with redacted output")
    parser.add_argument("--root", default=".", help="repository root")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--no-fail", action="store_true", help="always exit 0 (report only)")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    findings: list[dict] = []
    scanned = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in EXCLUDE_DIRS and not d.startswith(".venv")]
        for name in filenames:
            path = Path(dirpath) / name
            rel = str(path.relative_to(root))
            if path.suffix.lower() in SKIP_EXT:
                continue
            if name.startswith(".env") and name not in (".env.example", ".env.sample", ".env.template"):
                findings.append({"path": rel, "line": 0, "rule": "env-file",
                                 "detail": "environment file present (content not read/printed)"})
                continue
            try:
                if path.stat().st_size > 2_000_000:
                    continue
                raw = path.read_bytes()
                if b"\x00" in raw[:2048]:
                    continue
                text = raw.decode("utf-8", errors="ignore")
            except Exception:
                continue
            scanned += 1
            for lineno, line in enumerate(text.splitlines(), 1):
                for rule, pattern in PATTERNS:
                    for m in pattern.finditer(line):
                        value = m.group(0)
                        if PLACEHOLDER.search(line):
                            continue
                        findings.append({
                            "path": rel, "line": lineno, "rule": rule,
                            "detail": f"matched {len(value)}-char token [REDACTED]",
                        })
    ok = not findings
    payload = {"suite": "qa-engineering-suite", "version": "0.7.0", "root": str(root), "scannedFiles": scanned,
               "findings": findings, "ok": ok}
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"Secret scan: {root} - scanned {scanned} text files, findings={len(findings)}")
        for f in findings:
            print(f"  {f['path']}:{f['line']}  [{f['rule']}] {f['detail']}")
        print("clean" if ok else "findings present - remove secrets from the repository and rotate them")
    if args.no_fail:
        return 0
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

