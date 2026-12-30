#!/usr/bin/env python3
"""Render a safe HTML/JSON quality-gate report from gate evidence or a custom results JSON."""
from __future__ import annotations

import argparse
import html
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from qa_evidence import artifact_checks, build_merged_evidence, freshness_warnings  # noqa: E402

DIMENSIONS = ["Functional", "Security", "Reliability", "UX", "RAG Memory", "Performance"]
CHECK_DIMENSION = [
    ("secret-scan", "Security"), ("pip-audit", "Security"), ("npm-audit", "Security"),
    ("backend-security-tests", "Security"), ("frontend-e2e", "UX"), ("frontend-e2e-list", "UX"),
    ("frontend-e2e-login", "UX"), ("frontend-typecheck", "UX"), ("frontend-build", "UX"),
    ("frontend-bundle-budget", "UX"),
    ("frontend-unit", "UX"), ("backend-syntax", "Functional"), ("backend-pytest", "Functional"),
    ("backend-coverage", "Functional"), ("alembic-offline-sql", "Reliability"),
    ("compose-config", "Reliability"), ("backend-rag-tests", "RAG Memory"),
    ("backend-ai-eval", "RAG Memory"), ("rag-readiness", "RAG Memory"),
    ("perf-smoke", "Performance"), ("load-smoke", "Performance"),
    ("postgres-explain", "Performance"),
]


def dimension_for(check_id: str) -> str:
    for prefix, dim in CHECK_DIMENSION:
        if check_id.startswith(prefix):
            return dim
    if "rag" in check_id or check_id.startswith("backend-ai"):
        return "RAG Memory"
    return "Functional"


def latest_gate_report(root: Path) -> Path | None:
    evidence = root / ".qa-evidence"
    if not evidence.is_dir():
        return None
    reports = sorted(evidence.glob("*/report.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    return reports[0] if reports else None


def git_commit(root: Path) -> str:
    try:
        return subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5, check=False,
        ).stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def apply_required_dimensions(
    dims: dict[str, dict], required_dimensions: list[str], verdict: str,
) -> tuple[str, list[str]]:
    """Downgrade a PASS/CONDITIONAL verdict when a required dimension is not passed.

    A missing required dimension is never treated as pass: a failing required
    dimension forces FAIL, while any other missing/blocked/skipped required
    dimension caps the verdict at CONDITIONAL.
    """
    not_passed: list[str] = []
    for dim in required_dimensions:
        status = (dims.get(dim) or {}).get("status", "not_run")
        if status == "fail":
            verdict = "FAIL"
            not_passed.append(dim)
        elif status != "pass":
            not_passed.append(dim)
            if verdict == "PASS":
                verdict = "CONDITIONAL"
    return verdict, not_passed


def build_data(
    root: Path, gate_report: Path | None, input_path: Path | None, verdict: str | None,
    require_dimensions: list[str] | None = None,
) -> dict:
    findings: list[dict] = []
    checks: list[dict] = []
    dims = {d: {"status": "not_run", "notes": "no evidence supplied"} for d in DIMENSIONS}
    auto_verdict = "CONDITIONAL"
    required_dimensions: list[str] = []
    gate_meta: dict = {"info": "no gate evidence found; all dimensions not_run"}

    if input_path and input_path.is_file():
        data = json.loads(input_path.read_text(encoding="utf-8"))
        for d, v in (data.get("dimensions") or {}).items():
            dims[d] = {"status": v.get("status", "not_run"), "notes": v.get("notes", "")} if isinstance(v, dict) else {"status": str(v), "notes": ""}
        findings = list(data.get("findings") or [])
        checks = list(data.get("checks") or [])
        auto_verdict = data.get("verdict", auto_verdict)
        required_dimensions = [str(d) for d in (data.get("requiredDimensions") or []) if str(d) in DIMENSIONS]
        gate_meta = {
            "input": str(input_path),
            "requiredDimensions": required_dimensions,
        }
    elif gate_report and gate_report.is_file():
        report = json.loads(gate_report.read_text(encoding="utf-8"))
        checks = list(report.get("checks") or [])
        artifact_extra, artifact_sources = artifact_checks(root)
        checks.extend(artifact_extra)
        stale_warnings, _stale = freshness_warnings(report, artifact_sources)
        grouped: dict[str, list[dict]] = {d: [] for d in DIMENSIONS}
        for c in checks:
            dim = str(c.get("dimension") or "")
            if dim not in DIMENSIONS:
                dim = dimension_for(str(c.get("id", "")))
            grouped[dim].append(c)
        for dim, items in grouped.items():
            if not items:
                continue
            statuses = [str(i.get("status")) for i in items]
            if "failed" in statuses:
                st = "fail"
            elif any(i.get("required") and s in ("skipped", "planned") for i, s in zip(items, statuses)):
                st = "blocked"
            elif all(s == "skipped" for s in statuses):
                st = "not_run"
            else:
                st = "pass"
            notes = "; ".join(f"{i.get('id')}={i.get('status')}" for i in items)
            dims[dim] = {"status": st, "notes": notes}
        auto_verdict = {"pass": "PASS", "blocked": "CONDITIONAL", "fail": "FAIL"}.get(report.get("overall"), "CONDITIONAL")
        if any(item["status"] == "fail" for item in dims.values()):
            auto_verdict = "FAIL"
        required_dimensions = [
            str(d) for d in (report.get("requiredDimensions") or []) if str(d) in DIMENSIONS
        ]
        gate_meta = {
            "schemaVersion": report.get("schemaVersion"),
            "suite": report.get("suite"),
            "version": report.get("version"),
            "profile": report.get("profile"),
            "profileSource": report.get("profileSource"),
            "root": report.get("root"),
            "overall": report.get("overall"),
            "dryRun": report.get("dryRun"),
            "finishedAt": report.get("finishedAt"),
            "commit": report.get("commit"),
            "gitDirty": report.get("gitDirty"),
            "requiredDimensions": required_dimensions,
            "supplementalSources": artifact_sources,
            "freshnessWarnings": stale_warnings,
            "reportPath": str(gate_report),
        }

    if require_dimensions:
        required_dimensions = [d for d in require_dimensions if d in DIMENSIONS]
        gate_meta["requiredDimensions"] = required_dimensions
        if isinstance(gate_meta.get("input"), str):
            pass
        else:
            gate_meta.setdefault("requiredDimensionsSource", "cli")

    high_findings = [f for f in findings if str(f.get("severity", "")).lower() in ("critical", "high") and not f.get("accepted")]
    if high_findings:
        auto_verdict = "FAIL"
    if required_dimensions:
        auto_verdict, not_passed = apply_required_dimensions(dims, required_dimensions, auto_verdict)
        gate_meta["requiredDimensionsNotPassed"] = not_passed
    else:
        gate_meta.setdefault("requiredDimensionsNotPassed", [])
    final_verdict = (verdict or auto_verdict).upper()
    return {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "schemaVersion": "qa-quality-report-v1",
        "commit": git_commit(root),
        "root": str(root),
        "verdict": final_verdict,
        "requiredDimensions": required_dimensions,
        "dimensions": dims,
        "checks": checks,
        "findings": findings,
        "gate": gate_meta if (gate_report or input_path) else {"info": "no gate evidence found"},
    }


def render_html(data: dict) -> str:
    esc = html.escape
    badge_class = {"PASS": "pass", "CONDITIONAL": "cond", "FAIL": "fail"}.get(data["verdict"], "cond")
    dim_rows = "\n".join(
        f"<tr><td>{esc(d)}</td><td><span class='badge {esc(v['status'])}'>{esc(v['status'])}</span></td><td>{esc(v['notes'])}</td></tr>"
        for d, v in data["dimensions"].items()
    )
    check_rows = "\n".join(
        f"<tr><td>{esc(str(c.get('id', '')))}</td><td>{esc(str(c.get('status', '')))}</td>"
        f"<td>{esc(str(c.get('exitCode', '')))}</td><td>{esc(str(c.get('evidencePath') or c.get('skipReason') or ''))}</td></tr>"
        for c in data.get("checks", [])
    ) or "<tr><td colspan='4'>no executed checks in this report</td></tr>"
    finding_rows = "\n".join(
        f"<tr><td>{esc(str(f.get('severity', '')))}</td><td>{esc(str(f.get('id', f.get('title', ''))))}</td>"
        f"<td>{esc(str(f.get('detail', f.get('evidence', ''))))}</td></tr>"
        for f in data.get("findings", [])
    ) or "<tr><td colspan='3'>no findings recorded</td></tr>"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>QA Quality Gate Report</title>
<style>
body{{font-family:system-ui,Segoe UI,sans-serif;margin:2rem;line-height:1.5;color:#111}}
.badge{{padding:.15rem .55rem;border-radius:6px;font-weight:700;text-transform:uppercase;font-size:.8rem}}
.pass{{background:#dcfce7;color:#166534}}.fail{{background:#fee2e2;color:#991b1b}}.cond,.blocked{{background:#fef3c7;color:#92400e}}
.not_run{{background:#e5e7eb;color:#374151}}
table{{border-collapse:collapse;width:100%;margin-bottom:1.25rem}}td,th{{border:1px solid #ddd;padding:.45rem;text-align:left;vertical-align:top}}
code{{background:#f3f4f6;padding:.05rem .25rem;border-radius:4px}}
</style></head><body>
<h1>QA Quality Gate Report</h1>
<p>Generated: {esc(data['generatedAt'])} · Commit: <code>{esc(data['commit'])}</code> · Root: <code>{esc(data['root'])}</code></p>
<p>Verdict: <span class="badge {badge_class}">{esc(data['verdict'])}</span></p>
<p>Required dimensions: <code>{esc(', '.join(data.get('requiredDimensions', [])) or 'none')}</code>
{f" · not passed: <code>{esc(', '.join(data.get('gate', {}).get('requiredDimensionsNotPassed', [])))}</code>" if data.get('gate', {}).get('requiredDimensionsNotPassed') else ''}</p>
<h2>Dimensions</h2>
<table><tr><th>Dimension</th><th>Status</th><th>Notes</th></tr>{dim_rows}</table>
<h2>Executed checks</h2>
<table><tr><th>Check</th><th>Status</th><th>Exit</th><th>Evidence / reason</th></tr>{check_rows}</table>
<h2>Findings</h2>
<table><tr><th>Severity</th><th>ID</th><th>Detail</th></tr>{finding_rows}</table>
<h2>Gate metadata</h2><pre>{esc(json.dumps(data.get('gate', {}), indent=2))}</pre>
<p><em>Evidence is produced locally; missing measurements are <code>not_run</code>, never pass. The coordinator/CI verifies independently.</em></p>
</body></html>
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render QA quality-gate HTML report")
    parser.add_argument("--root", default=".", help="repository root")
    parser.add_argument("--gate-report", help="qa_gate report.json path (auto-detect latest if omitted)")
    parser.add_argument("--input", help="custom results JSON (verdict/dimensions/findings/checks)")
    parser.add_argument("--out-dir", help="artifact dir (default <root>/artifacts/qa)")
    parser.add_argument("--verdict", choices=["PASS", "CONDITIONAL", "FAIL"], help="override verdict")
    parser.add_argument(
        "--require-dimensions",
        help="comma-separated required dimensions (overrides profile requiredDimensions)",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    out_dir = Path(args.out_dir).resolve() if args.out_dir else root / "artifacts" / "qa"
    out_dir.mkdir(parents=True, exist_ok=True)
    gate_report = Path(args.gate_report).resolve() if args.gate_report else latest_gate_report(root)
    input_path = Path(args.input).resolve() if args.input else None
    require_dimensions = None
    if args.require_dimensions:
        require_dimensions = [part.strip() for part in args.require_dimensions.split(",") if part.strip()]
        invalid = [d for d in require_dimensions if d not in DIMENSIONS]
        if invalid:
            print(f"Unknown dimensions: {', '.join(invalid)} (expected {', '.join(DIMENSIONS)})", file=sys.stderr)
            return 2
    data = build_data(root, gate_report, input_path, args.verdict, require_dimensions)
    json_path = out_dir / "quality-gate-report.json"
    html_path = out_dir / "quality-gate-report.html"
    json_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    html_path.write_text(render_html(data), encoding="utf-8")
    merged_path = None
    if gate_report and gate_report.is_file() and not input_path:
        try:
            report_payload = json.loads(gate_report.read_text(encoding="utf-8"))
            extra, sources = artifact_checks(root)
            merged = build_merged_evidence(
                report_payload,
                list(report_payload.get("checks") or []) + extra,
                sources,
                gate_report,
            )
            merged_file = out_dir / "merged-evidence.json"
            merged_file.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8", newline="\n")
            merged_path = str(merged_file)
        except Exception:
            merged_path = None
    payload = {
        "ok": True, "verdict": data["verdict"], "json": str(json_path), "html": str(html_path),
        **({"mergedEvidence": merged_path} if merged_path else {}),
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"Verdict: {data['verdict']}")
        print(f"Wrote {json_path}")
        print(f"Wrote {html_path}")
        if merged_path:
            print(f"Wrote {merged_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
