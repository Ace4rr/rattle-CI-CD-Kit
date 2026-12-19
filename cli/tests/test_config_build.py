# Copyright 2026 Rattle CI/CD Kit Authors
# SPDX-License-Identifier: Apache-2.0

"""Unit tests for `rattle_ci.config` and `rattle_ci.build`."""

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

from rattle_ci import EXIT_ENV_ERROR, EXIT_GATE_FAILED, EXIT_OK  # noqa: E402
from rattle_ci.build import (  # noqa: E402
    discover_source_files,
    parse_bep_summary,
    parse_rattle_diagnostics,
    run_lint,
    run_test,
    run_verify,
)
from rattle_ci.config import ConfigError, RattleCIConfig, load_config  # noqa: E402


SAMPLE_RATTLE_ERROR = """\
error: type mismatch: expected `u8`, found `u64`
 --> src/main.rt:14:9
   |
14 |     sum
   |     ^^^
found 1 error
"""


class ConfigTests(unittest.TestCase):
    def test_defaults_when_file_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old_cwd = pathlib.Path.cwd()
            try:
                import os
                os.chdir(tmp)
                cfg = load_config()
            finally:
                os.chdir(old_cwd)
            self.assertEqual(cfg.project.targets, ("//...",))
            with self.assertRaises(ConfigError):
                load_config(pathlib.Path(tmp) / "explicit-missing.toml")

    def test_loads_valid_toml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp) / ".rattle-ci.toml"
            p.write_text(
                """\
[project]
targets = ["//app/..."]
checked_mode = "off"

[audit]
allowed_axioms = ["Prim.Axiom.lem"]

[release]
critical_theorems = ["app.main_contract"]
smoke = ["./bazel-bin/program"]

[cache]
remote = "grpcs://cache.example.internal"
""",
                encoding="utf-8",
            )
            cfg = load_config(p)
            self.assertEqual(cfg.project.targets, ("//app/...",))
            self.assertEqual(cfg.project.checked_mode, "off")
            self.assertEqual(cfg.audit.allowed_axioms, ("Prim.Axiom.lem",))
            self.assertEqual(cfg.release.critical_theorems, ("app.main_contract",))
            self.assertEqual(cfg.cache.remote, "grpcs://cache.example.internal")

    def test_rejects_invalid_checked_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp) / ".rattle-ci.toml"
            p.write_text('[project]\nchecked_mode = "record"\n', encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(p)


class BuildModuleTests(unittest.TestCase):
    def test_parse_rattle_diagnostics(self) -> None:
        diags = parse_rattle_diagnostics(SAMPLE_RATTLE_ERROR)
        self.assertEqual(len(diags), 1)
        self.assertEqual(diags[0]["file"], "src/main.rt")
        self.assertEqual(diags[0]["line"], 14)
        self.assertEqual(diags[0]["column"], 9)
        self.assertIn("type mismatch", diags[0]["message"])

    def test_parse_bep_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bep = pathlib.Path(tmp) / "bep.json"
            events = [
                {"id": {"targetCompleted": {"label": "//:a"}}, "completed": {"success": True}},
                {"id": {"targetCompleted": {"label": "//:b"}}, "completed": {"success": False}},
                {"testSummary": {"overallStatus": "PASSED"}},
                {"namedSetOfFiles": {"files": [{"uri": "file:///tmp/bazel-bin/program"}]}},
                {"finished": {"exitCode": {"code": 1}}},
            ]
            bep.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
            summary = parse_bep_summary(bep)
            self.assertEqual(summary["targets_succeeded"], 1)
            self.assertEqual(summary["targets_failed"], 1)
            self.assertEqual(summary["tests_passed"], 1)
            self.assertEqual(summary["exit_code"], 1)
            self.assertEqual(summary["outputs"], ["/tmp/bazel-bin/program"])

    def test_discover_ignores_core_antt_and_bazel_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = pathlib.Path(tmp)
            (ws / "src").mkdir()
            (ws / "bazel-bin").mkdir()
            (ws / "src" / "main.rt").write_text("fn main() {}\n", encoding="utf-8")
            (ws / "src" / "Spec.antt").write_text("postulate A : Type\n", encoding="utf-8")
            (ws / "src" / "Core.core.antt").write_text("core\n", encoding="utf-8")
            (ws / "bazel-bin" / "ignored.rt").write_text("ignored\n", encoding="utf-8")

            rt, antt = discover_source_files(ws)
            self.assertEqual([p.name for p in rt], ["main.rt"])
            self.assertEqual([p.name for p in antt], ["Spec.antt"])

    def test_lint_detects_unformatted_rt_without_modifying_original(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = pathlib.Path(tmp)
            (ws / "src").mkdir()
            target = ws / "src" / "main.rt"
            original = "fn  main( ) {}\n"
            target.write_text(original, encoding="utf-8")

            def fake_fmt(cmd: list[str], cwd: pathlib.Path, log_path=None):
                # Rewrite the temp copy in-place to simulate `rattle_format`
                pathlib.Path(cmd[1]).write_text("fn main() {}\n", encoding="utf-8")
                return 0, "", 0.01

            with (
                mock.patch("shutil.which", side_effect=lambda name: f"/bin/{name}"),
                mock.patch("rattle_ci.build._run_subprocess", side_effect=fake_fmt),
            ):
                code = run_lint(ws, RattleCIConfig())

            self.assertEqual(code, EXIT_GATE_FAILED)
            self.assertEqual(target.read_text(encoding="utf-8"), original)
            stage = json.loads((ws / ".rattle-ci" / "stages" / "lint.json").read_text())
            self.assertEqual(stage["dirty_files"], ["src/main.rt"])

    def test_verify_and_test_enforce_read_only_cache_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = pathlib.Path(tmp)
            cfg = load_config(self._write_cfg(ws))
            seen_cmds: list[list[str]] = []

            def fake_run(cmd: list[str], cwd: pathlib.Path, log_path=None):
                seen_cmds.append(cmd)
                return 0, "Build completed successfully", 0.1

            with (
                mock.patch("shutil.which", return_value="/usr/local/bin/bazel"),
                mock.patch("rattle_ci.build._run_subprocess", side_effect=fake_run),
            ):
                self.assertEqual(run_verify(ws, cfg, read_only_cache=True), EXIT_OK)
                self.assertEqual(run_test(ws, cfg, no_cache=True), EXIT_OK)

            self.assertIn("--remote_upload_local_results=false", seen_cmds[0])
            self.assertIn("--define=checked=take", seen_cmds[0])
            self.assertIn("--noremote_accept_cached", seen_cmds[1])
            self.assertIn("--sandbox_default_allow_network=false", seen_cmds[1])

    def test_verify_fails_when_bazel_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("shutil.which", return_value=None):
                self.assertEqual(run_verify(pathlib.Path(tmp), RattleCIConfig()), EXIT_ENV_ERROR)

    @staticmethod
    def _write_cfg(ws: pathlib.Path) -> pathlib.Path:
        p = ws / ".rattle-ci.toml"
        p.write_text('[cache]\nremote = "grpcs://cache.internal"\n', encoding="utf-8")
        return p


if __name__ == "__main__":
    unittest.main()
