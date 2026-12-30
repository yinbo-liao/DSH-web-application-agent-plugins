#!/usr/bin/env python3
"""Evidence helpers: merge supplemental artifact reports into qa-evidence-v1.

Keeps `render_report.py`, `assemble_evidence.py` and the Cordis plugin tools on
the same evidence contract. Supplemental checks carry source path, SHA-256 and
timestamp so a coordinator can verify freshness independently.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ARTIFACT_CHECKS = (
    ("perf-smoke", "perf-report.json", "Performance"),
    ("load-smoke", "load-test-report.json", "Performance"),
    ("postgres-explain", "postgres-explain-report.json", "Performance"),
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def artifact_checks(
    root: Path,
    artifacts_dir: Path | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (checks, sources) for optional perf/load/explain artifact reports.

    A malformed existing artifact becomes a failed check rather than being
    silently ignored, so a corrupted report cannot look like a pass.
    """
    base = artifacts_dir if artifacts_dir is not None else root / "artifacts" / "qa"
    checks: list[dict[str, Any]] = []
    sources: list[dict[str, Any]] = []
    for check_id, report_name, dimension in ARTIFACT_CHECKS:
        report_path = base / report_name
        if not report_path.is_file():
            continue
        try:
            data = json.loads(report_path.read_text(encoding="utf-8"))
            passed = bool(data.get("passed"))
            source_sha = sha256_file(report_path)
            stat = report_path.stat()
            source = {
                "checkId": check_id,
                "path": str(report_path),
                "sha256": source_sha,
                "sizeBytes": stat.st_size,
                "modifiedAt": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
                "finishedAt": data.get("finishedAt") if isinstance(data.get("finishedAt"), str) else None,
                "generatedAt": data.get("generatedAt") if isinstance(data.get("generatedAt"), str) else None,
            }
            sources.append(source)
            checks.append({
                "id": check_id,
                "title": f"Supplemental artifact: {report_name}",
                "dimension": dimension,
                "status": "passed" if passed else "failed",
                "exitCode": 0 if passed else 1,
                "evidencePath": str(report_path),
                "required": False,
                "supplemental": True,
                "sourcePath": str(report_path),
                "sourceSha256": source_sha,
                "sourceModifiedAt": source["modifiedAt"],
            })
        except Exception as exc:
            checks.append({
                "id": check_id,
                "title": f"Supplemental artifact: {report_name}",
                "dimension": dimension,
                "status": "failed",
                "exitCode": 1,
                "evidencePath": str(report_path),
                "required": False,
                "supplemental": True,
                "detail": f"invalid supplemental artifact: {exc}",
            })
    return checks, sources


def freshness_warnings(report: dict[str, Any], sources: list[dict[str, Any]]) -> tuple[list[str], dict[str, bool]]:
    """Flag supplemental artifacts captured before the gate run started."""
    started = report.get("startedAt")
    stale: dict[str, bool] = {}
    warnings: list[str] = []
    if not isinstance(started, str) or not started:
        return warnings, stale
    try:
        started_at = datetime.fromisoformat(started.replace("Z", "+00:00"))
    except ValueError:
        return warnings, stale
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    for source in sources:
        modified = source.get("modifiedAt")
        check_id = source.get("checkId")
        if not isinstance(check_id, str) or not isinstance(modified, str):
            continue
        try:
            modified_at = datetime.fromisoformat(modified.replace("Z", "+00:00"))
        except ValueError:
            continue
        if modified_at.tzinfo is None:
            modified_at = modified_at.replace(tzinfo=timezone.utc)
        if modified_at < started_at:
            stale[check_id] = True
            warnings.append(
                f"stale supplemental artifact: {check_id} captured {modified} before gate started {started}; "
                "rerun the performance artifact for this commit"
            )
    return warnings, stale


def build_merged_evidence(
    report: dict[str, Any],
    checks: list[dict[str, Any]],
    sources: list[dict[str, Any]],
    source_report_path: Path | None = None,
    merged_at: str | None = None,
) -> dict[str, Any]:
    """Create a self-contained qa-evidence-v1 object from a gate report + artifacts."""
    warnings, stale = freshness_warnings(report, sources)
    marked_sources = [
        {**source, **({"stale": True} if stale.get(str(source.get("checkId"))) else {})}
        for source in sources
    ]
    marked_checks = [
        {**check, **({"stale": True} if stale.get(str(check.get("id"))) else {})}
        for check in checks
    ]
    merged: dict[str, Any] = {
        "schemaVersion": "qa-evidence-v1",
        "suite": report.get("suite", "qa-engineering-suite"),
        "version": report.get("version", "unknown"),
        "profile": report.get("profile"),
        "profileSource": report.get("profileSource"),
        "profileFile": report.get("profileFile"),
        "profileSha256": report.get("profileSha256"),
        "requiredDimensions": report.get("requiredDimensions", []),
        "root": report.get("root"),
        "startedAt": report.get("startedAt"),
        "finishedAt": report.get("finishedAt"),
        "dryRun": report.get("dryRun"),
        "networkChecksEnabled": report.get("networkChecksEnabled"),
        "e2eChecksEnabled": report.get("e2eChecksEnabled"),
        "overall": report.get("overall"),
        "commit": report.get("commit"),
        "gitDirty": report.get("gitDirty"),
        "checks": marked_checks,
        "supplementalSources": marked_sources,
        "freshnessWarnings": warnings,
        "mergedAt": merged_at or datetime.now(timezone.utc).isoformat(),
        "sourceReport": str(source_report_path) if source_report_path else None,
        "sourceReportSha256": sha256_file(source_report_path) if source_report_path and source_report_path.is_file() else None,
    }
    if report.get("taskId") is not None:
        merged["taskId"] = report.get("taskId")
    if report.get("evidenceDir") is not None:
        merged["evidenceDir"] = report.get("evidenceDir")
    return merged


def write_json(path: Path, payload: dict[str, Any] | list[Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")


def latest_gate_report(root: Path) -> Path | None:
    evidence = root / ".qa-evidence"
    if not evidence.is_dir():
        return None
    reports = sorted(evidence.glob("*/report.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    return reports[0] if reports else None
