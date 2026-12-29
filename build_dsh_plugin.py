#!/usr/bin/env python3
"""Build the qa-engineering-suite DSH skill bundle and portable zip.

The bundle source lives in ./dsh-plugins/qa-engineering-suite. This script:
  1. validates the skill bundle (SKILL.md frontmatter, required files),
  2. makes scripts/*.sh executable,
  3. writes ./qa-engineering-suite.zip with entries under qa-engineering-suite/,
  4. optionally installs the skill into <workspace>/.dsh/skills/.

Default output paths match the earlier snippet:
  OUT_DIR  = <repo>/dsh-plugins/qa-engineering-suite
  ZIP_PATH = <repo>/qa-engineering-suite.zip
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import stat
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT_DIR = HERE / "dsh-plugins" / "qa-engineering-suite"
ZIP_PATH = HERE / "qa-engineering-suite.zip"

REQUIRED = [
    "SKILL.md",
    "plugin.manifest.json",
    "README.md",
    "references/backend-fastapi.md",
    "references/postgresql.md",
    "references/frontend-react.md",
    "references/security-reliability.md",
    "references/rag-memory-evaluation.md",
    "references/ux-performance-budget.md",
    "references/api-test-standard.md",
    "references/ui-e2e-standard.md",
    "references/security-evidence.md",
    "scripts/qa_gate.py",
    "scripts/check_stack.py",
    "scripts/scan_secrets.py",
    "scripts/rag_eval_readiness.py",
    "scripts/generate_test_matrix.py",
    "scripts/seed_postgres_rules.py",
    "scripts/render_report.py",
    "scripts/qa_gate.sh",
    "scripts/qa_gate.ps1",
]
KEBAB = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def validate(out_dir: Path) -> list[str]:
    errors: list[str] = []
    for rel in REQUIRED:
        if not (out_dir / rel).is_file():
            errors.append(f"missing required file: {rel}")
    skill = out_dir / "SKILL.md"
    if skill.is_file():
        text = skill.read_text(encoding="utf-8")
        m = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.S)
        if not m:
            errors.append("SKILL.md is missing YAML frontmatter")
        else:
            front = m.group(1)
            name = re.search(r"^name:\s*[\"']?([^\"'\n]+)", front, re.M)
            desc = re.search(r"^description:\s*[\"']?([^\"'\n]+)", front, re.M)
            if not name or not KEBAB.match(name.group(1).strip()):
                errors.append("SKILL.md frontmatter name must be kebab-case")
            if not desc or len(desc.group(1).strip()) < 8:
                errors.append("SKILL.md frontmatter description is required")
    return errors


def build(out_dir: Path = OUT_DIR, zip_path: Path = ZIP_PATH) -> int:
    errors = validate(out_dir)
    if errors:
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
        return 1

    # Make shell scripts executable (honours the original snippet requirement).
    scripts_dir = out_dir / "scripts"
    if scripts_dir.is_dir():
        for sh in scripts_dir.glob("*.sh"):
            sh.chmod(sh.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    # Build zip deterministically: arcname is relative to OUT_DIR.parent, so entries are
    # qa-engineering-suite/... and the archive unpacks into a single directory.
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(out_dir):
            dirs.sort()
            for file in sorted(files):
                fp = Path(root) / file
                arcname = fp.relative_to(out_dir.parent)
                info = zipfile.ZipInfo.from_file(fp, str(arcname))
                # Preserve a POSIX executable bit for shell scripts even when built on Windows.
                mode = 0o100755 if fp.suffix.lower() == ".sh" else 0o100644
                info.external_attr = mode << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                with open(fp, "rb") as src:
                    zf.writestr(info, src.read())

    print(f"Built plugin at: {out_dir}")
    print(f"Packaged zip: {zip_path}")
    return 0


def install(workspace: Path, out_dir: Path = OUT_DIR) -> int:
    workspace = workspace.resolve()
    target = workspace / ".dsh" / "skills" / out_dir.name
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(out_dir, target)
    print(f"Installed DSH skill at: {target}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build qa-engineering-suite DSH skill bundle")
    parser.add_argument("--out", type=Path, default=OUT_DIR, help="bundle directory")
    parser.add_argument("--zip", type=Path, default=ZIP_PATH, help="output zip path")
    parser.add_argument("--install", type=Path, help="install into <workspace>/.dsh/skills/")
    parser.add_argument("--check-only", action="store_true", help="validate only")
    args = parser.parse_args(argv)

    errors = validate(args.out)
    if errors:
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
        return 1
    if args.check_only:
        print(f"Validated: {args.out}")
        return 0
    rc = build(args.out, args.zip)
    if rc == 0 and args.install:
        rc = install(args.install, args.out)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
