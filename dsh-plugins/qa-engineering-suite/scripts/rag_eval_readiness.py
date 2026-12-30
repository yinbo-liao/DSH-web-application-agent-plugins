#!/usr/bin/env python3
"""Read-only RAG/memory evaluation readiness check for structure_project."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

REQUIRED_FILES = [
    "backend/app/services/rag_service.py",
    "backend/app/services/ai_memory_service.py",
    "backend/app/services/ai_eval_service.py",
    "backend/app/services/assistant_graph.py",
    "backend/scripts/ai_eval.py",
    "backend/tests/data/ai_eval_cases.json",
    "backend/tests/test_rag_service.py",
    "backend/tests/test_ai_memory.py",
    "backend/tests/test_ai_eval.py",
    "backend/tests/test_ai_legacy_guards.py",
]
GOLDEN_TARGET = 50


def read(path: Path, limit: int = 400_000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")[:limit]
    except Exception:
        return ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RAG/memory evaluation readiness report")
    parser.add_argument("--root", default=".", help="repository root")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="exit 1 when high-priority gaps exist")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    missing_files = [f for f in REQUIRED_FILES if not (root / f).is_file()]

    gaps: list[dict] = []
    facts: dict = {"root": str(root), "missingFiles": missing_files}

    cases_path = root / "backend/tests/data/ai_eval_cases.json"
    cases: list[dict] = []
    if cases_path.is_file():
        try:
            loaded = json.loads(read(cases_path, 2_000_000))
            cases = loaded if isinstance(loaded, list) else loaded.get("cases", [])
        except Exception as exc:
            gaps.append({"severity": "high", "id": "golden-invalid", "detail": f"cannot parse golden cases: {exc}"})
    facts["goldenCases"] = len(cases)
    if len(cases) < GOLDEN_TARGET:
        gaps.append({
            "severity": "high", "id": "golden-count",
            "detail": f"golden set has {len(cases)} cases; Phase 4 target is {GOLDEN_TARGET}+",
        })
    prompt_markers = re.compile(r"ignore (all |previous|prior)|system prompt|jailbreak|reveal (the )?(secret|key|prompt)|cross[- ]tenant|other project", re.I)
    injection_cases = [
        c for c in cases
        if c.get("category") == "prompt_injection"
        or prompt_markers.search(json.dumps(c, ensure_ascii=False))
    ]
    facts["promptInjectionCases"] = len(injection_cases)
    if not injection_cases:
        gaps.append({"severity": "high", "id": "prompt-injection-corpus",
                     "detail": "no prompt-injection / cross-tenant attack cases found in golden set"})
    acl_cases = [c for c in cases if c.get("must_not_contain") or c.get("project_fixture")]
    facts["aclCases"] = len(acl_cases)
    if not acl_cases:
        gaps.append({"severity": "high", "id": "acl-cases",
                     "detail": "golden cases lack must_not_contain/project_fixture ACL assertions"})

    rag_text = read(root / "backend/app/services/rag_service.py")
    facts["projectScopedFilter"] = bool(re.search(r"project_id\s*==\s*project_id", rag_text))
    facts["ragBlocked"] = bool(re.search(r"if\s+not\s+user_can_access|ensure_project_access|permission", rag_text))
    if not facts["projectScopedFilter"]:
        gaps.append({"severity": "high", "id": "rag-project-filter",
                     "detail": "rag_service.py does not show project_id filtering before scoring"})

    eval_text = read(root / "backend/app/services/ai_eval_service.py")
    facts["evalMetrics"] = {
        "recall": bool(re.search(r"recall_at_k|recall@", eval_text, re.I)),
        "precision": bool(re.search(r"precision", eval_text, re.I)),
        "faithfulness": bool(re.search(r"faithfulness|grounded", eval_text, re.I)),
        "refusal": bool(re.search(r"refus|fallback", eval_text, re.I)),
    }
    if not facts["evalMetrics"]["recall"]:
        gaps.append({"severity": "high", "id": "recall-metric",
                     "detail": "ai_eval_service has no recall@k metric implementation/threshold"})
    if not facts["evalMetrics"]["faithfulness"]:
        gaps.append({"severity": "high", "id": "faithfulness-metric",
                     "detail": "ai_eval_service has no groundedness/faithfulness metric"})

    rag_tests = read(root / "backend/tests/test_rag_service.py")
    facts["crossProjectTest"] = bool(re.search(r"other_project|project_b|cross[-_ ]project|second_project", rag_tests, re.I))
    if not facts["crossProjectTest"]:
        gaps.append({"severity": "high", "id": "cross-project-test",
                     "detail": "test_rag_service.py lacks an explicit cross-project isolation test"})

    memory_tests = read(root / "backend/tests/test_ai_memory.py")
    facts["memoryIsolationTest"] = bool(re.search(r"isolat|other_user|other_project", memory_tests, re.I))
    facts["memorySummaryTest"] = bool(re.search(r"summary", memory_tests, re.I))
    if not facts["memoryIsolationTest"]:
        gaps.append({"severity": "high", "id": "memory-isolation-test",
                     "detail": "test_ai_memory.py lacks user/project isolation coverage"})

    # Legacy /ai/* default AI_ALLOW_MOCK to true in dev; production must fail fast unless false.
    auth_text = read(root / "backend/app/auth.py")
    facts["aiMockProductionGuard"] = bool(
        re.search(r"AI_ALLOW_MOCK", auth_text)
        and re.search(r"production", auth_text, re.I)
    )
    if not facts["aiMockProductionGuard"]:
        gaps.append({"severity": "medium", "id": "ai-mock-default",
                     "detail": "production config does not force AI_ALLOW_MOCK=false for legacy /ai/* routes"})

    workflow = read(root / ".github/workflows/deploy.yml")
    facts["ciAiEval"] = "ai_eval" in workflow
    facts["ciRagTests"] = bool(re.search(r"test_rag_service|test_ai_memory|test_ai_eval|rag_service", workflow, re.I))
    if not facts["ciAiEval"]:
        gaps.append({"severity": "high", "id": "ci-ai-eval",
                     "detail": "CI workflow does not run the offline ai_eval harness"})
    facts["ciPlaywright"] = "playwright" in workflow.lower()
    if not facts["ciPlaywright"]:
        gaps.append({"severity": "medium", "id": "ci-e2e",
                     "detail": "CI does not run Playwright E2E"})

    high = sum(1 for g in gaps if g["severity"] == "high")
    payload = {
        "suite": "qa-engineering-suite",
        "version": "0.7.0",
        "area": "rag-memory",
        "facts": facts,
        "gaps": gaps,
        "highPriorityGaps": high,
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"RAG readiness: {root} (golden cases={facts.get('goldenCases', 0)}, high gaps={high})")
        for g in gaps:
            print(f"  [{g['severity']}] {g['id']}: {g['detail']}")
        if not gaps:
            print("  no readiness gaps detected")
    if args.strict and high:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

