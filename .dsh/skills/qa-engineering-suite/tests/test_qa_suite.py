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

import qa_evidence  # noqa: E402
import qa_gate  # noqa: E402
import qa_profile  # noqa: E402
import qa_task_verify  # noqa: E402
import render_report  # noqa: E402
import assemble_evidence  # noqa: E402
import subprocess  # noqa: E402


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


def init_git_repo(root: Path) -> None:
    for args in (
        ["git", "init", "-q"],
        ["git", "config", "user.email", "qa-test@example.test"],
        ["git", "config", "user.name", "QA Test"],
    ):
        subprocess.run(args, cwd=str(root), capture_output=True, text=True, check=True)
    backend = root / "backend"
    backend.mkdir(exist_ok=True)
    (backend / ".gitkeep").write_text("", encoding="utf-8")
    profile = qa_profile.default_profile(root)
    profile["runtime"]["pythonCandidates"] = [sys.executable]
    (root / ".qa-suite.yml").write_text(json.dumps(profile, indent=2), encoding="utf-8", newline="\n")
    (root / "README.md").write_text("temp\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=str(root), capture_output=True, text=True, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=str(root), capture_output=True, text=True, check=True)


class HeaderTemplateTests(unittest.TestCase):
    def test_check_headers_policy(self) -> None:
        candidates = [
            SCRIPTS_DIR.parent / "templates" / "scripts" / "check_http_headers.py",
            SCRIPTS_DIR.parents[1] / "dsh-qa-engineering-suite" / "templates" / "scripts" / "check_http_headers.py",
        ]
        module_path = next((path for path in candidates if path.is_file()), None)
        if module_path is None:
            self.skipTest("check_http_headers template not present in this distribution")
        import importlib.util
        spec = importlib.util.spec_from_file_location("check_http_headers", module_path)
        module = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(module)
        good = {
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; frame-ancestors 'none'",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "strict-origin-when-cross-origin",
            "Permissions-Policy": "geolocation=()",
        }
        self.assertEqual(module.check_headers(good, list(module.DEFAULT_REQUIRED)), [])
        bad = dict(good)
        bad["Content-Security-Policy"] = "default-src 'self'; script-src 'self' 'unsafe-eval'"
        bad["X-Content-Type-Options"] = "sniff"
        del bad["Permissions-Policy"]
        failures = module.check_headers(bad, list(module.DEFAULT_REQUIRED))
        self.assertTrue(any("unsafe-eval" in item for item in failures))
        self.assertTrue(any("permissions-policy" in item.lower() for item in failures))
        self.assertTrue(any("nosniff" in item for item in failures))


class TaskVerifierTests(unittest.TestCase):
    def _write_task(self, root: Path, checks: str, scope: str = "- made.txt") -> Path:
        path = root / ".teamrelay" / "tasks" / "T-900.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "# T-900 — Sample task\n\n"
            "## Objective\nSample task.\n\n"
            "## Acceptance criteria\n- made.txt exists with ok\n\n"
            "## Required verification\n" + checks + "\n\n"
            "## Write scope\n" + scope + "\n",
            encoding="utf-8",
        )
        return path

    def test_task_verify_dry_run_and_pass_with_scope(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_git_repo(root)
            self._write_task(
                root,
                '- cd backend; python -c "from pathlib import Path; Path(\'../made.txt\').write_text(\'ok\')"\n'
                "- git status --porcelain",
            )
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = qa_task_verify.main(["--root", str(root), "--task", "T-900", "--json"])
            self.assertEqual(code, 0)
            planned = json.loads(out.getvalue())
            self.assertEqual(planned["verdict"], "PLANNED")
            self.assertEqual(planned["taskId"], "T-900")
            self.assertFalse((root / "made.txt").exists())
            self.assertEqual(planned["checks"][0]["status"], "planned")
            self.assertIn("acceptance criteria sign-off", planned["coordinatorReviewRequired"])

            evidence_dir = root / "evidence-out"
            report_file = root / "relay-report.json"
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = qa_task_verify.main([
                    "--root", str(root), "--task", "T-900", "--run", "--json",
                    "--evidence-dir", str(evidence_dir),
                    "--report-file", str(report_file),
                ])
            self.assertEqual(code, 0, out.getvalue())
            report = json.loads(out.getvalue())
            self.assertEqual(report["verdict"], "PASS")
            self.assertEqual(report["scopeViolations"], [])
            self.assertIn("made.txt", report["changedFiles"])
            self.assertTrue((root / "made.txt").exists())
            self.assertTrue((evidence_dir / "task-report.json").is_file())
            self.assertTrue((evidence_dir / "task-report.md").is_file())
            for check in report["checks"]:
                self.assertEqual(check["status"], "passed")
                self.assertTrue(Path(check["evidencePath"]).is_file())
                self.assertEqual(len(check["evidenceSha256"]), 64)
            relay = json.loads(report_file.read_text(encoding="utf-8"))
            self.assertEqual(relay["taskId"], "T-900")
            self.assertEqual(relay["checks"][0]["exitCode"], 0)
            self.assertIn("changedFiles", relay)

    def test_task_verify_write_scope_violation_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_git_repo(root)
            self._write_task(
                root,
                '- cd backend; python -c "from pathlib import Path; Path(\'../outside.txt\').write_text(\'x\')"',
                scope="- made.txt",
            )
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = qa_task_verify.main([
                    "--root", str(root), "--task", "T-900", "--run", "--json",
                    "--evidence-dir", str(root / "evidence-out"),
                ])
            self.assertEqual(code, 1, out.getvalue())
            report = json.loads(out.getvalue())
            self.assertEqual(report["verdict"], "FAIL")
            self.assertIn("outside.txt", report["scopeViolations"])
            self.assertTrue((root / "outside.txt").exists())

    def test_task_inputs_parsing_and_manual_check_conditional(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            init_git_repo(root)
            inputs = root / "task-inputs"
            inputs.mkdir()
            (inputs / "SEC-910-spec.md").write_text("Harden a header\n", encoding="utf-8")
            (inputs / "SEC-910-acceptance.txt").write_text("Header is present\n", encoding="utf-8")
            (inputs / "SEC-910-checks.txt").write_text("echo hi | cat\n", encoding="utf-8")
            (inputs / "SEC-910-scope.txt").write_text("docs/\n", encoding="utf-8")
            subprocess.run(["git", "add", "task-inputs"], cwd=str(root), capture_output=True, text=True, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "inputs"], cwd=str(root), capture_output=True, text=True, check=True)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = qa_task_verify.main(["--root", str(root), "--task", "SEC-910", "--json"])
            self.assertEqual(code, 0)
            planned = json.loads(out.getvalue())
            self.assertEqual(planned["taskId"], "SEC-910")
            self.assertEqual(planned["acceptanceCriteria"][0]["text"], "Header is present")
            self.assertEqual(planned["checks"][0]["status"], "skipped")
            self.assertIn("unsupported shell syntax", planned["checks"][0]["skipReason"])
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = qa_task_verify.main([
                    "--root", str(root), "--task", "SEC-910", "--run", "--json",
                    "--evidence-dir", str(root / "evidence-out"),
                ])
            self.assertEqual(code, 2, out.getvalue())
            self.assertEqual(json.loads(out.getvalue())["verdict"], "CONDITIONAL")

    def test_task_command_parser_handles_cd_quotes_and_rejects_pipes(self) -> None:
        runtime = {"python": sys.executable}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "backend").mkdir()
            parsed, error = qa_task_verify.parse_check_command(
                'cd backend; python -c "print(1)" && echo nope', root, runtime,
            )
            self.assertIsNone(parsed)
            self.assertIn("multiple commands", error or "")
            parsed, error = qa_task_verify.parse_check_command("echo hi | cat", root, runtime)
            self.assertIsNone(parsed)
            self.assertIn("unsupported shell syntax", error or "")
            parsed, error = qa_task_verify.parse_check_command(
                'git grep -n "a\\|b"', root, runtime,
            )
            self.assertIsNone(error)
            self.assertEqual(parsed["command"], ["git", "grep", "-n", "a\\|b"])
            self.assertEqual(Path(parsed["cwd"]), root.resolve())


class EvidenceAssemblyTests(unittest.TestCase):
    def _gate_report(self, root: Path, include_perf: bool = False) -> Path:
        evidence_dir = root / ".qa-evidence" / "run"
        evidence_dir.mkdir(parents=True, exist_ok=True)
        checks = [
            {"id": "backend-pytest", "status": "passed", "required": True, "dimension": "Functional", "exitCode": 0},
            {"id": "secret-scan", "status": "passed", "required": True, "dimension": "Security", "exitCode": 0},
            {"id": "frontend-typecheck", "status": "passed", "required": True, "dimension": "UX", "exitCode": 0},
            {"id": "alembic-offline-sql", "status": "passed", "required": True, "dimension": "Reliability", "exitCode": 0},
            {"id": "backend-ai-eval", "status": "passed", "required": True, "dimension": "RAG Memory", "exitCode": 0},
        ]
        report = {
            "schemaVersion": "qa-evidence-v1",
            "suite": "qa-engineering-suite",
            "version": qa_profile.SUITE_VERSION,
            "profile": "full",
            "overall": "pass",
            "dryRun": False,
            "commit": "abc1234",
            "gitDirty": False,
            "requiredDimensions": ["Functional", "Security", "Reliability", "UX", "RAG Memory", "Performance"],
            "checks": checks,
        }
        gate_path = evidence_dir / "report.json"
        gate_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        artifacts = root / "artifacts" / "qa"
        artifacts.mkdir(parents=True, exist_ok=True)
        if include_perf:
            for name in ("perf-report.json", "load-test-report.json", "postgres-explain-report.json"):
                (artifacts / name).write_text(json.dumps({"passed": True}), encoding="utf-8")
        return gate_path

    def test_artifact_checks_include_hash_and_invalid_artifact_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._gate_report(root, include_perf=True)
            checks, sources = qa_evidence.artifact_checks(root)
            self.assertEqual([c["id"] for c in checks], ["perf-smoke", "load-smoke", "postgres-explain"])
            self.assertTrue(all(c["status"] == "passed" for c in checks))
            self.assertTrue(all(len(s["sha256"]) == 64 for s in sources))
            (root / "artifacts" / "qa" / "perf-report.json").write_text("{broken", encoding="utf-8")
            checks, _sources = qa_evidence.artifact_checks(root)
            perf = next(c for c in checks if c["id"] == "perf-smoke")
            self.assertEqual(perf["status"], "failed")
            self.assertIn("invalid supplemental artifact", perf["detail"])

    def test_assemble_and_render_write_merged_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gate_path = self._gate_report(root, include_perf=True)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = assemble_evidence.main([
                    "--root", str(root), "--gate-report", str(gate_path), "--json",
                ])
            self.assertEqual(code, 0, out.getvalue())
            payload = json.loads(out.getvalue())
            merged = json.loads(Path(payload["out"]).read_text(encoding="utf-8"))
            self.assertEqual(merged["schemaVersion"], "qa-evidence-v1")
            self.assertEqual(len(merged["checks"]), 8)
            self.assertEqual(len(merged["supplementalSources"]), 3)
            self.assertEqual(merged["freshnessWarnings"], [])

            out_dir = root / "report-out"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = render_report.main([
                    "--root", str(root), "--gate-report", str(gate_path),
                    "--out-dir", str(out_dir), "--json",
                ])
            self.assertEqual(code, 0)
            report_payload = json.loads(buf.getvalue())
            self.assertEqual(report_payload["verdict"], "PASS")
            self.assertTrue(Path(report_payload["mergedEvidence"]).is_file())
            merged_from_render = json.loads(Path(report_payload["mergedEvidence"]).read_text(encoding="utf-8"))
            self.assertEqual(len(merged_from_render["checks"]), 8)
            self.assertIn("supplementalSources", merged_from_render)

    def test_stale_supplemental_artifacts_warn_and_can_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gate_path = self._gate_report(root, include_perf=True)
            report = json.loads(gate_path.read_text(encoding="utf-8"))
            report["startedAt"] = "2099-01-01T00:00:00+00:00"
            gate_path.write_text(json.dumps(report), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = assemble_evidence.main([
                    "--root", str(root), "--gate-report", str(gate_path), "--json", "--require-fresh",
                ])
            self.assertEqual(code, 1)
            payload = json.loads(out.getvalue())
            self.assertEqual(len(payload["freshnessWarnings"]), 3)
            merged = json.loads(Path(payload["out"]).read_text(encoding="utf-8"))
            self.assertTrue(all(source.get("stale") for source in merged["supplementalSources"]))
            self.assertTrue(any(check.get("stale") for check in merged["checks"] if check.get("supplemental")))

    def test_gate_task_id_is_recorded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_profile_for_gate(root)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = qa_gate.main([
                    "--root", str(root), "--profile", "quick", "--task-id", "T-900", "--json",
                ])
            self.assertEqual(code, 0)
            report = json.loads(out.getvalue())
            self.assertEqual(report["taskId"], "T-900")
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = qa_gate.main([
                    "--root", str(root), "--profile", "quick", "--task-id", "bad task id", "--json",
                ])
            self.assertEqual(code, 2)

    @staticmethod
    def _write_profile_for_gate(root: Path) -> None:
        profile = {
            "version": 1,
            "adapter": "generic",
            "checks": {
                "noop": {
                    "title": "noop",
                    "dimension": "Functional",
                    "command": ["{suite_python}", "-c", "print('ok')"],
                }
            },
            "profiles": {
                "quick": {"checks": ["noop"], "requiredDimensions": ["Functional"]},
                "full": {"checks": ["noop"], "requiredDimensions": ["Functional"]},
                "security": {"checks": ["noop"], "requiredDimensions": ["Functional"]},
                "e2e": {"checks": ["noop"], "requiredDimensions": ["Functional"]},
                "rag": {"checks": ["noop"], "requiredDimensions": ["Functional"]},
            },
        }
        (root / ".qa-suite.yml").write_text(json.dumps(profile, indent=2), encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
