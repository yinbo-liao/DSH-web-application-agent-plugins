#!/usr/bin/env python3
"""Assemble a self-contained qa-evidence-v1 file from a gate report + artifacts.

The raw gate report only contains executed gate checks. Performance results live
in separate artifact JSON files; this script merges them with source hashes and
timestamps so the Cordis `qa_evidence_read` / `qa_report_render` tools compute
the same required-dimension verdict as `render_report.py`.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from qa_evidence import (  # noqa: E402
    artifact_checks,
    build_merged_evidence,
    latest_gate_report,
    write_json,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Merge supplemental QA artifact reports into qa-evidence-v1")
    parser.add_argument("--root", default=".", help="repository root")
    parser.add_argument("--gate-report", help="qa_gate report.json (defaults to latest .qa-evidence/*/report.json)")
    parser.add_argument("--artifacts-dir", help="artifact directory (default <root>/artifacts/qa)")
    parser.add_argument(
        "--out", help="output path (default <root>/artifacts/qa/merged-evidence.json)",
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--require-fresh", action="store_true", help="exit 1 when supplemental artifacts predate the gate run")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    gate_path = Path(args.gate_report).resolve() if args.gate_report else latest_gate_report(root)
    if gate_path is None or not gate_path.is_file():
        print("No gate report found (run qa_gate.py --run first or pass --gate-report).", file=sys.stderr)
        return 2
    report = json.loads(gate_path.read_text(encoding="utf-8"))
    artifacts_dir = Path(args.artifacts_dir).resolve() if args.artifacts_dir else root / "artifacts" / "qa"
    extra_checks, sources = artifact_checks(root, artifacts_dir)
    all_checks = list(report.get("checks") or []) + extra_checks
    merged = build_merged_evidence(report, all_checks, sources, gate_path)
    out_path = Path(args.out).resolve() if args.out else root / "artifacts" / "qa" / "merged-evidence.json"
    write_json(out_path, merged)
    payload = {
        "ok": True,
        "out": str(out_path),
        "gateReport": str(gate_path),
        "checks": len(all_checks),
        "supplementalChecks": [item["id"] for item in extra_checks],
        "supplementalSources": merged.get("supplementalSources", sources),
        "requiredDimensions": merged.get("requiredDimensions", []),
        "freshnessWarnings": merged.get("freshnessWarnings", []),
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"Merged evidence: {out_path}")
        print(f"  checks={len(all_checks)} supplemental={', '.join(payload['supplementalChecks']) or 'none'}")
        print(f"  requiredDimensions={', '.join(payload['requiredDimensions']) or 'none'}")
        for warning in payload["freshnessWarnings"]:
            print(f"  warning: {warning}")
    if args.require_fresh and payload["freshnessWarnings"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
