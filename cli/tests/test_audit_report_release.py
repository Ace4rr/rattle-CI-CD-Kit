# Copyright 2026 Rattle CI/CD Kit Authors
# SPDX-License-Identifier: Apache-2.0

"""Unit tests for `rattle_ci.audit`, `rattle_ci.report`, and `rattle_ci.release`."""

from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

CLI_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(CLI_ROOT) not in sys.path:
    sys.path.insert(0, str(CLI_ROOT))

from rattle_ci import EXIT_GATE_FAILED, EXIT_OK  # noqa: E402
from rattle_ci.audit import (  # noqa: E402
    axiom_matches_allowlist,
    parse_verdict_axioms,
    run_audit,
)
from rattle_ci.config import RattleCIConfig, load_config  # noqa: E402
from rattle_ci.release import run_release_check  # noqa: E402
from rattle_ci.report import build_sarif, run_report  # noqa: E402

FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"


class AuditTests(unittest.TestCase):
    def test_parse_verdict_axioms_fixture(self) -> None:
        text = (FIXTURES / "sample.verdict.axioms").read_text(encoding="utf-8")
        entries = parse_verdict_axioms(text, target="app/program.verdict.axioms")
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0].kind, "foreign")
        self.assertEqual(entries[0].name, "app::ffi::read_random")
        self.assertEqual(entries[0].symbol, "c_read_random")
        self.assertEqual(entries[1].kind, "logic")
        self.assertEqual(entries[1].name, "Prim.Axiom.lem")

    def test_allowlist_matching(self) -> None:
        self.assertTrue(axiom_matches_allowlist("Prim.Axiom.lem", ("lem",)))
        self.assertTrue(axiom_matches_allowlist("app::ffi::read_random", ("app::ffi::*",)))
        self.assertFalse(axiom_matches_allowlist("Prim.Axiom.ac", ("Prim.Axiom.lem",)))

    def test_audit_baseline_update_and_new_axiom_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = pathlib.Path(tmp)
            cfg_file = ws / ".rattle-ci.toml"
            cfg_file.write_text(
                '[audit]\naxioms_baseline = "rattle/axioms.baseline"\nallowed_axioms = ["Prim.Axiom.lem", "app::ffi::*"]\n',
                encoding="utf-8",
            )
            cfg = load_config(cfg_file)
            ax_file = ws / "bazel-bin" / "app" / "program.verdict.axioms"
            ax_file.parent.mkdir(parents=True)
            sample = (FIXTURES / "sample.verdict.axioms").read_text(encoding="utf-8")
            ax_file.write_text(sample, encoding="utf-8")

            # First update baseline -> PASS
            self.assertEqual(run_audit(ws, cfg, update_baseline=True), EXIT_OK)
            # Audit matching baseline -> PASS
            self.assertEqual(run_audit(ws, cfg), EXIT_OK)

            # Introduce an unapproved axiom -> FAIL
            ax_file.write_text(sample + "\naxiom Prim.Axiom.ac : Type\n", encoding="utf-8")
            self.assertEqual(run_audit(ws, cfg), EXIT_GATE_FAILED)

    def test_audit_blocks_unproved_artifact(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = pathlib.Path(tmp)
            (ws / ".rattle-ci").mkdir()
            (ws / ".rattle-ci" / "unproved.marker").write_text("UNPROVED\n", encoding="utf-8")
            self.assertEqual(run_audit(ws, RattleCIConfig()), EXIT_GATE_FAILED)

    def test_audit_detects_review_paths_and_blocks_without_approval(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = pathlib.Path(tmp)
            with (
                mock.patch(
                    "rattle_ci.audit.detect_changed_files",
                    return_value=(["crate/specs/Lib.antt", "crate/proofs/Lib.antt"], None),
                ),
            ):
                code = run_audit(
                    ws,
                    RattleCIConfig(),
                    base_ref="origin/main",
                    enforce_review=True,
                    review_approved=False,
                )
            self.assertEqual(code, EXIT_GATE_FAILED)
            stage = json.loads((ws / ".rattle-ci" / "stages" / "audit.json").read_text())
            self.assertEqual(stage["review_required_files"], ["crate/specs/Lib.antt"])


class ReportTests(unittest.TestCase):
    def test_report_generates_markdown_json_and_sarif(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = pathlib.Path(tmp)
            stages_dir = ws / ".rattle-ci" / "stages"
            stages_dir.mkdir(parents=True)
            (stages_dir / "verify.json").write_text(
                json.dumps(
                    {
                        "stage": "verify",
                        "passed": False,
                        "exit_code": 1,
                        "duration_s": 12.5,
                        "bep": {"bep_present": True, "targets_succeeded": 1, "targets_failed": 1},
                        "diagnostics": [
                            {
                                "file": "src/main.rt",
                                "line": 10,
                                "column": 5,
                                "message": "proof obligation failed",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            (stages_dir / "lint.json").write_text(
                json.dumps(
                    {
                        "stage": "lint",
                        "passed": False,
                        "exit_code": 1,
                        "duration_s": 0.4,
                        "rt_files": 2,
                        "antt_files": 1,
                        "dirty_files": ["src/main.rt"],
                    }
                ),
                encoding="utf-8",
            )
            code, outputs = run_report(ws, RattleCIConfig(), write_github_summary=False)
            self.assertEqual(code, EXIT_OK)
            md = outputs["markdown"].read_text(encoding="utf-8")
            self.assertIn("Quality Gate FAILED", md)
            self.assertIn("src/main.rt:10:5", md)

            sarif = json.loads(outputs["sarif"].read_text(encoding="utf-8"))
            self.assertEqual(sarif["version"], "2.1.0")
            self.assertEqual(len(sarif["runs"][0]["results"]), 2)

    def test_build_sarif_handles_empty_stages(self) -> None:
        sarif = build_sarif({})
        self.assertEqual(sarif["runs"][0]["results"], [])


class ReleaseCheckTests(unittest.TestCase):
    def test_release_check_passes_with_clean_cache_recheck_and_smoke(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = pathlib.Path(tmp)
            (ws / "specs").mkdir()
            (ws / "specs" / "Main.antt").write_text("-- spec\n", encoding="utf-8")
            cfg_file = ws / ".rattle-ci.toml"
            cfg_file.write_text(
                """\
[release]
critical_theorems = ["Main.contract"]
antt_dirs = ["specs"]
smoke = ["echo ok"]
""",
                encoding="utf-8",
            )
            cfg = load_config(cfg_file)
            calls: list[list[str]] = []

            def fake_subproc(cmd: list[str], cwd=None, env=None, **kwargs):
                calls.append(cmd)
                if "antt" in cmd[0] and "check" in cmd:
                    cache_dir = pathlib.Path(env["ANTT_CACHE_DIR"])
                    (cache_dir / "Main.oantt").write_text("oantt", encoding="utf-8")
                stdout = "passed\n" if "antt-core" in cmd[0] else "ok\n"
                return mock.Mock(returncode=0, stdout=stdout)

            with (
                mock.patch("shutil.which", side_effect=lambda name: f"/usr/local/bin/{name}"),
                mock.patch("subprocess.run", side_effect=fake_subproc),
                mock.patch("rattle_ci.release.run_verify", return_value=EXIT_OK) as m_ver,
                mock.patch("rattle_ci.release.run_test", return_value=EXIT_OK) as m_test,
                mock.patch("rattle_ci.release.run_audit", return_value=EXIT_OK),
            ):
                code = run_release_check(ws, cfg)

            self.assertEqual(code, EXIT_OK)
            self.assertEqual(m_ver.call_args.kwargs["checked_mode"], "off")
            self.assertTrue(m_ver.call_args.kwargs["no_cache"])
            self.assertEqual(m_test.call_args.kwargs["checked_mode"], "off")
            self.assertTrue(any("clean" in c and "--expunge" in c for c in calls))
            self.assertTrue(any("--show" in c and "Main.contract" in c for c in calls))
            self.assertTrue(any("echo ok" in c for c in calls))

    def test_release_check_fails_when_unproved_marker_exists(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = pathlib.Path(tmp)
            (ws / ".rattle-ci").mkdir()
            (ws / ".rattle-ci" / "unproved.marker").write_text("UNPROVED\n", encoding="utf-8")
            with mock.patch("shutil.which", return_value="/usr/local/bin/bazel"):
                self.assertEqual(run_release_check(ws, RattleCIConfig()), EXIT_GATE_FAILED)


if __name__ == "__main__":
    unittest.main()
