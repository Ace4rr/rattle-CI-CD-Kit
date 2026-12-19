# Copyright 2026 Rattle CI/CD Kit Authors
# SPDX-License-Identifier: Apache-2.0

"""Release verification gate (`rattle-ci release-check`, S7)."""

from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import tempfile
import time
from typing import Any

from . import EXIT_ENV_ERROR, EXIT_GATE_FAILED, EXIT_OK
from .audit import find_unproved_artifacts, run_audit
from .build import run_test, run_verify, state_paths, write_stage_result
from .config import RattleCIConfig


def _clean_bazel(workspace: pathlib.Path, bazel_bin: str) -> tuple[bool, str]:
    proc = subprocess.run(
        [bazel_bin, "clean", "--expunge"],
        cwd=str(workspace),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return proc.returncode == 0, proc.stdout or ""


def _collect_oantt_folders(workspace: pathlib.Path) -> list[pathlib.Path]:
    bazel_bin = workspace / "bazel-bin"
    if not bazel_bin.exists():
        return []
    folders: set[pathlib.Path] = set()
    for root, _, files in os.walk(bazel_bin, followlinks=True):
        if any(f.endswith(".oantt") for f in files):
            folders.add(pathlib.Path(root))
    return sorted(folders)


def _recheck_critical_theorems(
    workspace: pathlib.Path,
    cfg: RattleCIConfig,
    fresh_cache: pathlib.Path,
) -> tuple[bool, list[dict[str, Any]], str]:
    theorems = list(cfg.release.critical_theorems)
    if not theorems:
        return True, [], ""

    antt_bin = shutil.which("antt")
    antt_core_bin = shutil.which("antt-core")
    if not antt_bin or not antt_core_bin:
        return False, [], "antt or antt-core binary not found in PATH"

    env = dict(os.environ)
    env["ANTT_CACHE_DIR"] = str(fresh_cache)

    logs: list[str] = []
    # Populate the fresh empty ANTT_CACHE_DIR once (no prior cache exists).
    for rel_dir in cfg.release.antt_dirs:
        target_dir = workspace / rel_dir
        if not target_dir.exists():
            return False, [], f"release.antt_dirs entry missing: {rel_dir}"
        cmd = [antt_bin, "check"]
        if cfg.audit.allowed_axioms:
            cmd.extend(["--allow-axioms", ",".join(cfg.audit.allowed_axioms)])
        cmd.append(str(target_dir))
        proc = subprocess.run(
            cmd,
            cwd=str(workspace),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        logs.append(proc.stdout or "")
        if proc.returncode != 0:
            return False, [], "\n".join(logs)

    inputs: list[str] = []
    if any(fresh_cache.glob("*.oantt")):
        inputs.append(str(fresh_cache))
    for folder in _collect_oantt_folders(workspace):
        inputs.append(str(folder))

    if not inputs:
        return (
            False,
            [],
            "no .oantt inputs found in ANTT_CACHE_DIR or bazel-bin for antt-core recheck",
        )

    results: list[dict[str, Any]] = []
    for theorem in theorems:
        cmd = [antt_core_bin, "--show", theorem]
        if cfg.audit.allowed_axioms:
            cmd.extend(["--allow-axioms", ",".join(cfg.audit.allowed_axioms)])
        cmd.extend(inputs)

        proc = subprocess.run(
            cmd,
            cwd=str(workspace),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        out = proc.stdout or ""
        logs.append(f"=== antt-core --show {theorem} ===\n{out}")
        passed = proc.returncode == 0 and "passed" in out.splitlines()[-3:]
        results.append(
            {"theorem": theorem, "passed": passed, "exit_code": proc.returncode}
        )
        if not passed:
            return False, results, "\n".join(logs)

    return True, results, "\n".join(logs)


def _run_smoke_commands(
    workspace: pathlib.Path, commands: tuple[str, ...]
) -> tuple[bool, list[dict[str, Any]]]:
    results: list[dict[str, Any]] = []
    for command in commands:
        proc = subprocess.run(
            ["bash", "-euo", "pipefail", "-c", command],
            cwd=str(workspace),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        ok = proc.returncode == 0
        results.append(
            {
                "command": command,
                "passed": ok,
                "exit_code": proc.returncode,
                "output": (proc.stdout or "")[-2000:],
            }
        )
        if not ok:
            return False, results
    return True, results


def run_release_check(workspace: pathlib.Path, cfg: RattleCIConfig) -> int:
    """Execute S7 clean release verification without any remote/prechecked caches."""
    bazel_bin = shutil.which("bazel")
    if bazel_bin is None:
        return EXIT_ENV_ERROR

    paths = state_paths(workspace, cfg)
    start = time.monotonic()

    unproved = find_unproved_artifacts(workspace, cfg)
    if unproved:
        print(f"rattle-ci release-check: forbidden unproved artifacts present: {unproved}")
        return EXIT_GATE_FAILED

    clean_ok, clean_out = _clean_bazel(workspace, bazel_bin)
    if not clean_ok:
        print(clean_out)
        return EXIT_ENV_ERROR

    with tempfile.TemporaryDirectory(prefix="rattle-release-antt-") as fresh_antt:
        prev_cache = os.environ.get("ANTT_CACHE_DIR")
        os.environ["ANTT_CACHE_DIR"] = fresh_antt
        try:
            verify_code = run_verify(
                workspace,
                cfg,
                checked_mode="off",
                read_only_cache=True,
                no_cache=True,
            )
            if verify_code != EXIT_OK:
                write_stage_result(
                    paths,
                    "release_check",
                    {
                        "stage": "release_check",
                        "passed": False,
                        "exit_code": verify_code,
                        "duration_s": round(time.monotonic() - start, 3),
                        "failed_step": "verify",
                    },
                )
                return verify_code

            test_code = run_test(
                workspace,
                cfg,
                checked_mode="off",
                read_only_cache=True,
                no_cache=True,
            )
            if test_code != EXIT_OK:
                write_stage_result(
                    paths,
                    "release_check",
                    {
                        "stage": "release_check",
                        "passed": False,
                        "exit_code": test_code,
                        "duration_s": round(time.monotonic() - start, 3),
                        "failed_step": "test",
                    },
                )
                return test_code

            audit_code = run_audit(workspace, cfg)
            if audit_code != EXIT_OK:
                write_stage_result(
                    paths,
                    "release_check",
                    {
                        "stage": "release_check",
                        "passed": False,
                        "exit_code": audit_code,
                        "duration_s": round(time.monotonic() - start, 3),
                        "failed_step": "audit",
                    },
                )
                return audit_code

            recheck_ok, theorems_checked, recheck_log = _recheck_critical_theorems(
                workspace, cfg, pathlib.Path(fresh_antt)
            )
            (paths["logs"] / "antt-core-recheck.log").write_text(
                recheck_log, encoding="utf-8"
            )
            if not recheck_ok:
                print(recheck_log)
                write_stage_result(
                    paths,
                    "release_check",
                    {
                        "stage": "release_check",
                        "passed": False,
                        "exit_code": EXIT_GATE_FAILED,
                        "duration_s": round(time.monotonic() - start, 3),
                        "failed_step": "antt-core",
                        "theorems_checked": theorems_checked,
                    },
                )
                return EXIT_GATE_FAILED

            smoke_ok, smoke_results = _run_smoke_commands(workspace, cfg.release.smoke)
            exit_code = EXIT_OK if smoke_ok else EXIT_GATE_FAILED
            write_stage_result(
                paths,
                "release_check",
                {
                    "stage": "release_check",
                    "passed": smoke_ok,
                    "exit_code": exit_code,
                    "duration_s": round(time.monotonic() - start, 3),
                    "theorems_checked": theorems_checked,
                    "smoke_results": smoke_results,
                    "clean_cache_used": True,
                },
            )
            if not smoke_ok:
                print("rattle-ci release-check: smoke command failed")
            return exit_code
        finally:
            if prev_cache is None:
                os.environ.pop("ANTT_CACHE_DIR", None)
            else:
                os.environ["ANTT_CACHE_DIR"] = prev_cache


def handle_release_check(args: Any, cfg: RattleCIConfig) -> int:
    return run_release_check(pathlib.Path.cwd(), cfg)
