# Copyright 2026 Rattle CI/CD Kit Authors
# SPDX-License-Identifier: Apache-2.0

"""Unit tests for `rattle-ci doctor`."""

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
from rattle_ci.__main__ import main  # noqa: E402
from rattle_ci.doctor import (  # noqa: E402
    format_report,
    parse_cpu_flags,
    parse_meminfo_gib,
    run_doctor,
)

SAMPLE_CPUINFO_OK = """\
processor\t: 0
vendor_id\t: GenuineIntel
flags\t\t: fpu vme de pse sse4_2 popcnt avx avx2 bmi1 bmi2 fma movbe abm
"""

SAMPLE_CPUINFO_NO_AVX2 = """\
processor\t: 0
flags\t\t: fpu sse4_2 avx
"""

SAMPLE_MEMINFO_16G = """\
MemTotal:       16384000 kB
MemFree:         8000000 kB
"""

SAMPLE_MEMINFO_8G = """\
MemTotal:        8192000 kB
"""


class DoctorParsingTests(unittest.TestCase):
    def test_parse_cpu_flags(self) -> None:
        flags = parse_cpu_flags(SAMPLE_CPUINFO_OK)
        self.assertIn("avx2", flags)
        self.assertIn("bmi2", flags)

    def test_parse_meminfo_gib(self) -> None:
        gib = parse_meminfo_gib(SAMPLE_MEMINFO_16G)
        self.assertIsNotNone(gib)
        assert gib is not None
        self.assertAlmostEqual(gib, 15.625, places=3)


class DoctorRunnerTests(unittest.TestCase):
    def _create_fake_toolchain(
        self, root: pathlib.Path, *, rattle_sha: str = "abc123"
    ) -> tuple[pathlib.Path, pathlib.Path, pathlib.Path]:
        rattle_home = root / "rattle"
        x86_model = root / "x86-model"
        metadata = root / "metadata.json"

        (rattle_home / "build" / "checked").mkdir(parents=True)
        (rattle_home / "antt" / "lib").mkdir(parents=True)
        (rattle_home / "MODULE.bazel").write_text("module(name='rattle')\n", encoding="utf-8")
        (rattle_home / "build" / "rattle").write_text("bin", encoding="utf-8")
        (rattle_home / "build" / "checked" / "abc.tar").write_text("tar", encoding="utf-8")

        (x86_model / "x86" / "antt").mkdir(parents=True)
        (x86_model / "x86-user" / "antt").mkdir(parents=True)

        metadata.write_text(
            json.dumps(
                {
                    "kit_version": "0.1.0",
                    "rattle_sha": rattle_sha,
                    "rattle_bin_sha256": "deadbeef",
                }
            ),
            encoding="utf-8",
        )
        return rattle_home, x86_model, metadata

    def test_doctor_passes_when_environment_and_toolchain_valid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            cpuinfo = root / "cpuinfo"
            meminfo = root / "meminfo"
            cpuinfo.write_text(SAMPLE_CPUINFO_OK, encoding="utf-8")
            meminfo.write_text(SAMPLE_MEMINFO_16G, encoding="utf-8")
            rattle_home, x86_model, metadata = self._create_fake_toolchain(root)

            fake_usage = mock.Mock(free=50_000_000_000)
            with (
                mock.patch("platform.system", return_value="Linux"),
                mock.patch("platform.machine", return_value="x86_64"),
                mock.patch("shutil.disk_usage", return_value=fake_usage),
                mock.patch("shutil.which", side_effect=lambda name: f"/usr/local/bin/{name}"),
            ):
                code, results = run_doctor(
                    cpuinfo_path=cpuinfo,
                    meminfo_path=meminfo,
                    rattle_home=rattle_home,
                    x86_model_dir=x86_model,
                    metadata_path=metadata,
                    expected_rattle_sha="abc123",
                    work_dir=root,
                )

            self.assertEqual(code, EXIT_OK)
            rendered = json.loads(format_report(results, as_json=True))
            self.assertTrue(rendered["passed"])

    def test_doctor_fails_without_avx2_or_low_ram(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            cpuinfo = root / "cpuinfo"
            meminfo = root / "meminfo"
            cpuinfo.write_text(SAMPLE_CPUINFO_NO_AVX2, encoding="utf-8")
            meminfo.write_text(SAMPLE_MEMINFO_8G, encoding="utf-8")

            fake_usage = mock.Mock(free=50_000_000_000)
            with (
                mock.patch("platform.system", return_value="Linux"),
                mock.patch("platform.machine", return_value="x86_64"),
                mock.patch("shutil.disk_usage", return_value=fake_usage),
            ):
                code, results = run_doctor(
                    skip_toolchain=True,
                    cpuinfo_path=cpuinfo,
                    meminfo_path=meminfo,
                    work_dir=root,
                )

            self.assertEqual(code, EXIT_GATE_FAILED)
            by_name = {r.name: r for r in results}
            self.assertFalse(by_name["cpu_avx2"].passed)
            self.assertFalse(by_name["memory_gib"].passed)

    def test_doctor_fails_on_rattle_sha_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            cpuinfo = root / "cpuinfo"
            meminfo = root / "meminfo"
            cpuinfo.write_text(SAMPLE_CPUINFO_OK, encoding="utf-8")
            meminfo.write_text(SAMPLE_MEMINFO_16G, encoding="utf-8")
            rattle_home, x86_model, metadata = self._create_fake_toolchain(
                root, rattle_sha="oldsha"
            )

            fake_usage = mock.Mock(free=50_000_000_000)
            with (
                mock.patch("platform.system", return_value="Linux"),
                mock.patch("platform.machine", return_value="x86_64"),
                mock.patch("shutil.disk_usage", return_value=fake_usage),
                mock.patch("shutil.which", side_effect=lambda name: f"/usr/local/bin/{name}"),
            ):
                code, results = run_doctor(
                    cpuinfo_path=cpuinfo,
                    meminfo_path=meminfo,
                    rattle_home=rattle_home,
                    x86_model_dir=x86_model,
                    metadata_path=metadata,
                    expected_rattle_sha="newsha",
                    work_dir=root,
                )

            self.assertEqual(code, EXIT_GATE_FAILED)
            by_name = {r.name: r for r in results}
            self.assertFalse(by_name["metadata"].passed)

    def test_cli_returns_env_error_on_unknown_subcommand(self) -> None:
        with mock.patch("sys.stderr"):
            code = main(["nonexistent-subcommand"])
        self.assertEqual(code, EXIT_ENV_ERROR)


if __name__ == "__main__":
    unittest.main()
