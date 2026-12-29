#!/usr/bin/env python3
"""Generate a deterministic QA test matrix + checklist from a feature spec.

Reads an optional markdown/JSON spec; writes only under <root>/artifacts/qa/.
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

DIMENSIONS = {
    "functional": ["happy_path", "validation", "auth_rbac", "state_transition", "idempotency"],
    "security": ["authn_authz", "tenant_isolation", "injection", "ssrf", "cors_csrf", "rate_limit", "secrets", "prompt_injection"],
    "reliability": ["timeout_retry", "circuit_breaker", "db_transaction", "graceful_shutdown", "observability", "fallback"],
    "ux": ["loading", "empty", "error", "forbidden_readonly", "accessibility", "keyboard", "responsive"],
    "rag_memory": ["retrieval_acl", "grounding_citations", "multi_turn_memory", "tenant_isolation", "pii_secrets", "refusal", "latency_tokens"],
    "performance": ["api_p95_p99", "db_index_n_plus_1", "bundle_size", "core_web_vitals", "rag_latency", "pagination"],
}

TEMPLATES = {
    "functional": ("{feature}: happy path with valid auth/schema", "valid role calls endpoint and receives documented response", 1),
    "security": ("{feature}: cross-project/unauthorized access denied", "403/404 and no record leakage; audit/log safe", 0),
    "reliability": ("{feature}: upstream failure/timeout behaviour", "bounded retry/timeout, explicit error or labelled fallback", 1),
    "ux": ("{feature}: loading/empty/error/forbidden states", "shared AsyncState renders correct actionable state", 2),
    "rag_memory": ("{feature}: retrieval grounded + tenant-scoped", "citations match allowed project records only; no hallucinated ids", 0),
    "performance": ("{feature}: latency/bundle budget measured", "p95 within budget or documented exception with evidence", 2),
}


def load_spec(path: Path | None) -> tuple[str, list[str], list[dict]]:
    if path is None or not path.is_file():
        return "", [], []
    text = path.read_text(encoding="utf-8", errors="ignore")
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(text)
            if isinstance(data, dict) and isinstance(data.get("features"), list):
                features = [f if isinstance(f, dict) else {"title": str(f)} for f in data["features"]]
                return text, [f.get("title", f"feature-{i+1}") for i, f in enumerate(features)], features
        except Exception:
            pass
    features = []
    for line in text.splitlines():
        m = re.match(r"^\s*#{1,4}\s+(.+?)\s*$", line)
        if m and not re.search(r"(overview|purpose|scope|definition of done|execution protocol)", m.group(1), re.I):
            features.append(m.group(1).strip())
    if not features:
        for line in text.splitlines():
            m = re.match(r"^\s*[-*]\s+(.+?)\s*$", line)
            if m and 4 <= len(m.group(1).strip()) <= 120:
                features.append(m.group(1).strip())
    return text, features[:20], []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate test matrix/checklist from a feature spec")
    parser.add_argument("--root", default=".", help="repository root")
    parser.add_argument("--spec", help="feature spec markdown/json")
    parser.add_argument("--out", help="output directory (default <root>/artifacts/qa)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    spec_path = Path(args.spec).resolve() if args.spec else None
    text, features, _ = load_spec(spec_path)
    if not features:
        features = ["unspecified feature"]
    out = Path(args.out).resolve() if args.out else root / "artifacts" / "qa"
    out.mkdir(parents=True, exist_ok=True)

    cases: list[dict] = []
    seq = 1
    for feature in features:
        for dimension, types in DIMENSIONS.items():
            title_tpl, expected_tpl, priority = TEMPLATES[dimension]
            for kind in types[:3]:
                cases.append({
                    "id": f"QA-{seq:03d}",
                    "feature": feature,
                    "dimension": dimension,
                    "type": kind,
                    "priority": "P0" if priority == 0 else ("P1" if priority == 1 else "P2"),
                    "title": title_tpl.format(feature=feature),
                    "preconditions": ["test environment", "seeded project-scoped data"],
                    "steps": [
                        "identify actor/role and target project",
                        f"exercise '{kind}' behaviour for {feature}",
                        "assert status, payload schema, side effects and absence of cross-project data",
                    ],
                    "expected": expected_tpl,
                    "status": "planned",
                })
                seq += 1

    matrix = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "stack": ["FastAPI", "PostgreSQL", "React (CRA detected)", "Playwright"],
        "spec": str(spec_path) if spec_path else None,
        "specExcerpt": text[:500],
        "dimensions": DIMENSIONS,
        "features": features,
        "cases": cases,
    }
    matrix_path = out / "test-matrix.json"
    matrix_path.write_text(json.dumps(matrix, indent=2), encoding="utf-8")

    lines = [
        "# QA Test Checklist", "",
        f"Generated: {matrix['generatedAt']}", f"Spec: {matrix['spec'] or '(none)'}",
        f"Features: {len(features)} · Cases: {len(cases)}", "",
        "| ID | Feature | Dimension | Type | Priority | Status |", "|---|---|---|---|---|---|",
    ]
    for c in cases:
        lines.append(f"| {c['id']} | {c['feature']} | {c['dimension']} | {c['type']} | {c['priority']} | {c['status']} |")
    checklist_path = out / "test-checklist.md"
    checklist_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    payload = {"ok": True, "features": len(features), "cases": len(cases),
               "testMatrix": str(matrix_path), "testChecklist": str(checklist_path)}
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"Wrote {matrix_path}")
        print(f"Wrote {checklist_path}")
        print(f"features={len(features)} cases={len(cases)} (all status=planned; run gates for evidence)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
