"""Self-tests for the QA Engineering Suite scripts (stdlib unittest, no network)."""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import qa_gate  # noqa: E402
import qa_profile  # noqa: E402
import render_report  # noqa: E402


def make_fastapi_project(root: Path, with_profile: bool = False) -> None:
    (root / "backend" / "app").mkdir(parents=True)
    (root / "backend" / "tests").mkdir(parents=True)
    (root / "backend" / "app" / "main.py").write_text("from fastapi import FastAPI\n", encoding="utf-8")
    (root / "backend" / "tests" / "test_ok.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    (root / "backend" / "requirements.txt").write_text("fastapi>=0.104\npytest>=8\n", encoding="utf-8")
    (root / "frontend").mkdir()
    (root / "frontend" / "package.json").write_text(
        json.dumps({"dependencies": {"react": "^18", "react-dom": "^18"}}), encoding="utf-8"
    )
    if with_profile:
        profile = qa_profile.default_profile(root)
        (root / ".qa-suite.yml").write_text(json.dumps(profile, indent=2), encoding="utf-8")


class RedactionTests(unittest.TestCase):
    def test_redacts_key_shaped_and_literal_secrets(self) -> None:
        fake_key = "sk-" + "abcdefghijklmnopqrstuvwx"
        text = (
            f"key {fake_key}\n"
            "jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnop\n"
            "Authorization: Bearer abcdefghijklmnopqrstuvwxyz\n"
            "password=hunter2token\n"
            "literal-secret-value\n"
        )
        redacted = qa_profile.redact_text(text, ["literal-secret-value"])
        self.assertNotIn(fake_key, redacted)
        self.assertNotIn("eyJhbGciOiJIUzI1NiJ9", redacted)
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz", redacted)
        self.assertNotIn("hunter2token", redacted)
        self.assertNotIn("literal-secret-value", redacted)
        self.assertIn("password=[REDACTED]", redacted)


class AdapterDetectionTests(unittest.TestCase):
    def test_detects_fastapi_react_django_next_and_generic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_fastapi_project(root)
            self.assertEqual(qa_profile.detect_adapter(root), "fastapi-react")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "manage.py").write_text("# django entrypoint\n", encoding="utf-8")
            self.assertEqual(qa_profile.detect_adapter(root), "django")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "package.json").write_text(json.dumps({"dependencies": {"next": "^14"}}), encoding="utf-8")
            self.assertEqual(qa_profile.detect_adapter(root), "next")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "README.md").write_text("generic", encoding="utf-8")
            self.assertEqual(qa_profile.detect_adapter(root), "generic")

    def test_default_profile_is_valid_and_targets_expected_checks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_fastapi_project(root)
            profile = qa_profile.default_profile(root)
            self.assertEqual(profile["adapter"], "fastapi-react")
            self.assertIn("backend-pytest", profile["checks"])
            self.assertIn("frontend-typecheck", profile["checks"])
            errors, _warnings = qa_profile.validate_profile(profile, root)
            self.assertEqual(errors, [])
            self.assertIn("quick", profile["profiles"])
            self.assertIn("Functional", profile["profiles"]["quick"]["requiredDimensions"])


class ProfileLifecycleTests(unittest.TestCase):
    def test_init_doctor_force_and_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_fastapi_project(root)
            path, profile, wrote = qa_profile.init_profile(root)
            self.assertTrue(wrote)
            self.assertEqual(path.name, ".qa-suite.yml")
            self.assertEqual(profile["version"], 1)
            path2, _profile2, wrote2 = qa_profile.init_profile(root)
            self.assertFalse(wrote2)
            self.assertEqual(path2, path)
            _p3, _profile3, wrote3 = qa_profile.init_profile(root, force=True)
            self.assertTrue(wrote3)

            doctor_path, data, errors, warnings = qa_profile.doctor(root)
            self.assertEqual(doctor_path, path)
            self.assertEqual(errors, [])
            self.assertEqual(data["adapter"], "fastapi-react")
            self.assertIsInstance(warnings, list)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_fastapi_project(root)
            (root / ".qa-suite.yml").write_text("{not valid json", encoding="utf-8")
            _path, data, errors, _warnings = qa_profile.doctor(root)
            self.assertIsNone(data)
            self.assertTrue(errors)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_fastapi_project(root)
            bad = qa_profile.default_profile(root)
            bad["profiles"]["quick"]["checks"].append("does-not-exist")
            bad["version"] = 2
            errors, _warnings = qa_profile.validate_profile(bad, root)
            self.assertTrue(any("version" in error for error in errors))
            self.assertTrue(any("does-not-exist" in error for error in errors))

    def test_gate_init_doctor_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_fastapi_project(root)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = qa_gate.main(["--root", str(root), "--init", "--json"])
            self.assertEqual(code, 0)
            payload = json.loads(out.getvalue())
            self.assertTrue(payload["wrote"])
            self.assertEqual(payload["adapter"], "fastapi-react")
            self.assertTrue((root / ".qa-suite.yml").is_file())

            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = qa_gate.main(["--root", str(root), "--doctor", "--json"])
            self.assertEqual(code, 0)
            self.assertTrue(json.loads(out.getvalue())["ok"])


class CheckEnvironmentTests(unittest.TestCase):
    def test_minimal_environment_does_not_inherit_secrets(self) -> None:
        old_secret = os.environ.get("AWS_SECRET_ACCESS_KEY")
        old_passthrough = os.environ.get("MY_E2E_FLAG")
        os.environ["AWS_SECRET_ACCESS_KEY"] = "super-secret-should-not-leak"
        os.environ["MY_E2E_FLAG"] = "allowed-value"
        try:
            profile = {
                "version": 1,
                "adapter": "generic",
                "runtime": {"env": {"passThrough": ["MY_E2E_FLAG"], "set": {"PROFILE_SET": "yes"}}},
                "checks": {
                    "echo": {
                        "title": "echo",
                        "dimension": "Functional",
                        "command": ["{suite_python}", "-c", "print('ok')"],
                        "env": {"CHECK_SET": "1"},
                    }
                },
                "profiles": {
                    "quick": {"checks": ["echo"], "requiredDimensions": ["Functional"]},
                    "full": {"checks": ["echo"], "requiredDimensions": ["Functional"]},
                    "security": {"checks": ["echo"], "requiredDimensions": ["Security"]},
                    "rag": {"checks": ["echo"], "requiredDimensions": ["RAG Memory"]},
                },
            }
            env = qa_profile.env_for_check(profile, {"CHECK_SET": "1"})
            self.assertNotIn("AWS_SECRET_ACCESS_KEY", env)
            self.assertEqual(env["MY_E2E_FLAG"], "allowed-value")
            self.assertEqual(env["PROFILE_SET"], "yes")
            self.assertEqual(env["CHECK_SET"], "1")
            self.assertIn("PATH", env)
        finally:
            if old_secret is None:
                os.environ.pop("AWS_SECRET_ACCESS_KEY", None)
            else:
                os.environ["AWS_SECRET_ACCESS_KEY"] = old_secret
            if old_passthrough is None:
                os.environ.pop("MY_E2E_FLAG", None)
            else:
                os.environ["MY_E2E_FLAG"] = old_passthrough

    def test_flag_and_condition_skips_and_placeholder_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "present.txt").write_text("ok", encoding="utf-8")
            profile = {
                "version": 1,
                "adapter": "generic",
                "checks": {
                    "placeholders": {
                        "title": "placeholders",
                        "dimension": "Functional",
                        "command": ["{suite_python}", "{scripts}/check_stack.py", "--root", "{root}", "--json"],
                        "cwd": ".",
                    },
                    "missing-path": {
                        "title": "missing",
                        "dimension": "Functional",
                        "command": ["{python}", "-V"],
                        "when": {"pathExists": "missing.txt"},
                    },
                    "missing-cmd": {
                        "title": "missing cmd",
                        "dimension": "UX",
                        "command": ["definitely-not-a-real-cli-xyz"],
                        "when": {"commandExists": "definitely-not-a-real-cli-xyz"},
                    },
                    "node-range": {
                        "title": "node",
                        "dimension": "UX",
                        "command": ["node", "-v"],
                        "when": {"nodeMajorIn": [0]},
                    },
                    "network": {
                        "title": "network",
                        "dimension": "Security",
                        "command": ["{python}", "-V"],
                        "requiresFlag": "network",
                        "allowNetwork": True,
                    },
                    "e2e": {
                        "title": "e2e",
                        "dimension": "UX",
                        "command": ["{python}", "-V"],
                        "requiresFlag": "e2e",
                    },
                },
                "profiles": {
                    "full": {"checks": ["placeholders", "missing-path", "missing-cmd", "node-range", "network", "e2e"], "requiredDimensions": ["Functional"]},
                    "quick": {"checks": ["placeholders"], "requiredDimensions": ["Functional"]},
                    "security": {"checks": ["network"], "requiredDimensions": ["Security"]},
                    "rag": {"checks": ["placeholders"], "requiredDimensions": ["RAG Memory"]},
                },
            }
            checks = {item["id"]: item for item in qa_profile.build_profile_checks(root, profile, "full", False, False)}
            self.assertEqual(checks["placeholders"]["status"], "planned")
            self.assertEqual(checks["placeholders"]["command"][0], sys.executable)
            self.assertIn(str(SCRIPTS_DIR), checks["placeholders"]["command"][1])
            self.assertEqual(checks["placeholders"]["command"][3], str(root))
            self.assertEqual(checks["missing-path"]["status"], "skipped")
            self.assertIn("missing.txt", checks["missing-path"]["skipReason"])
            self.assertEqual(checks["missing-cmd"]["status"], "skipped")
            self.assertIn("not found", checks["missing-cmd"]["skipReason"])
            self.assertEqual(checks["node-range"]["status"], "skipped")
            self.assertIn("requires Node", checks["node-range"]["skipReason"])
            self.assertEqual(checks["network"]["status"], "skipped")
            self.assertIn("include-network", checks["network"]["skipReason"])
            self.assertEqual(checks["e2e"]["status"], "skipped")
            self.assertIn("include-e2e", checks["e2e"]["skipReason"])
            enabled = {item["id"]: item for item in qa_profile.build_profile_checks(root, profile, "full", True, True)}
            self.assertEqual(enabled["network"]["status"], "planned")
            self.assertEqual(enabled["e2e"]["status"], "planned")


class GateAndReportTests(unittest.TestCase):
    def _write_profile(self, root: Path, checks: dict, required: list[str]) -> None:
        profile = {
            "version": 1,
            "adapter": "generic",
            "runtime": {"pythonCandidates": [sys.executable]},
            "checks": checks,
            "profiles": {
                "quick": {"checks": list(checks), "requiredDimensions": required},
                "full": {"checks": list(checks), "requiredDimensions": required},
                "security": {"checks": list(checks), "requiredDimensions": required},
                "rag": {"checks": list(checks), "requiredDimensions": required},
            },
        }
        (root / ".qa-suite.yml").write_text(json.dumps(profile, indent=2), encoding="utf-8")

    def test_dry_run_does_not_execute_or_write_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker = root / "ran.txt"
            self._write_profile(root, {
                "functional": {
                    "title": "functional",
                    "dimension": "Functional",
                    "command": ["{suite_python}", "-c", f"open(r'{marker}', 'w').write('x')"],
                }
            }, ["Functional"])
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = qa_gate.main(["--root", str(root), "--profile", "quick"])
            self.assertEqual(code, 0)
            self.assertIn("overall=planned", out.getvalue())
            self.assertFalse(marker.exists())
            self.assertFalse((root / ".qa-evidence").exists())

    def test_gate_run_redacts_hashes_and_reports_schema(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_key = "sk-" + "abcdefghijklmnopqrstuvwx"
            self._write_profile(root, {
                "functional": {
                    "title": "functional",
                    "dimension": "Functional",
                    "command": [
                        "{suite_python}", "-c",
                        "print('" + fake_key + "'); print('password=hunter2token'); print('ok')",
                    ],
                }
            }, ["Functional"])
            evidence_dir = root / "evidence"
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = qa_gate.main([
                    "--root", str(root), "--profile", "quick", "--run",
                    "--evidence-dir", str(evidence_dir), "--json",
                ])
            self.assertEqual(code, 0, out.getvalue())
            report = json.loads((evidence_dir / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["schemaVersion"], "qa-evidence-v1")
            self.assertEqual(report["overall"], "pass")
            self.assertEqual(report["requiredDimensions"], ["Functional"])
            check = report["checks"][0]
            self.assertEqual(check["dimension"], "Functional")
            self.assertEqual(check["status"], "passed")
            self.assertEqual(len(check["evidenceSha256"]), 64)
            self.assertTrue(Path(check["evidencePath"]).is_file())
            log_text = Path(check["evidencePath"]).read_text(encoding="utf-8")
            self.assertNotIn(fake_key, log_text)
            self.assertNotIn("hunter2token", log_text)
            self.assertIn("[REDACTED]", log_text)

    def test_required_dimension_policy_conditional_and_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_profile(root, {
                "functional": {
                    "title": "functional",
                    "dimension": "Functional",
                    "command": ["{suite_python}", "-c", "print('ok')"],
                }
            }, ["Functional", "Performance"])
            evidence_dir = root / "evidence"
            with contextlib.redirect_stdout(io.StringIO()):
                code = qa_gate.main([
                    "--root", str(root), "--profile", "quick", "--run",
                    "--evidence-dir", str(evidence_dir), "--json",
                ])
            self.assertEqual(code, 0)
            out_dir = root / "out"
            data = render_report.build_data(root, evidence_dir / "report.json", None, None)
            self.assertEqual(data["verdict"], "CONDITIONAL")
            self.assertEqual(data["requiredDimensions"], ["Functional", "Performance"])
            self.assertIn("Performance", data["gate"]["requiredDimensionsNotPassed"])
            # --require-dimensions override to only Functional => PASS
            data_override = render_report.build_data(root, evidence_dir / "report.json", None, None, ["Functional"])
            self.assertEqual(data_override["verdict"], "PASS")
            # Render CLI writes files
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = render_report.main([
                    "--root", str(root), "--gate-report", str(evidence_dir / "report.json"),
                    "--out-dir", str(out_dir), "--json",
                ])
            self.assertEqual(code, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["verdict"], "CONDITIONAL")
            self.assertTrue((out_dir / "quality-gate-report.html").is_file())

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_profile(root, {
                "functional": {
                    "title": "functional",
                    "dimension": "Functional",
                    "required": True,
                    "command": ["{suite_python}", "-c", "import sys; sys.exit(1)"],
                }
            }, ["Functional"])
            evidence_dir = root / "evidence"
            with contextlib.redirect_stdout(io.StringIO()):
                code = qa_gate.main([
                    "--root", str(root), "--profile", "quick", "--run",
                    "--evidence-dir", str(evidence_dir), "--json",
                ])
            self.assertEqual(code, 1)
            data = render_report.build_data(root, evidence_dir / "report.json", None, None)
            self.assertEqual(data["verdict"], "FAIL")

    def test_custom_input_required_dimensions_and_clean_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            custom = {
                "verdict": "PASS",
                "requiredDimensions": ["Functional", "Performance"],
                "dimensions": {
                    "Functional": {"status": "pass", "notes": "ok"},
                    "Performance": {"status": "not_run", "notes": "not measured"},
                },
                "checks": [],
                "findings": [],
            }
            path = root / "custom.json"
            path.write_text(json.dumps(custom), encoding="utf-8")
            data = render_report.build_data(root, None, path, None)
            self.assertEqual(data["verdict"], "CONDITIONAL")
            self.assertIn("Performance", data["gate"]["requiredDimensionsNotPassed"])

            custom["dimensions"]["Performance"] = {"status": "pass", "notes": "measured"}
            path.write_text(json.dumps(custom), encoding="utf-8")
            data_pass = render_report.build_data(root, None, path, None)
            self.assertEqual(data_pass["verdict"], "PASS")

    def test_doctor_and_invalid_profile_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(qa_gate.main(["--root", str(root), "--doctor"]), 1)
            (root / ".qa-suite.yml").write_text("{broken", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(qa_gate.main(["--root", str(root), "--doctor"]), 1)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(qa_gate.main(["--root", str(root), "--profile", "quick", "--run"]), 2)


if __name__ == "__main__":
    unittest.main()
