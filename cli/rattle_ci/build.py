# Copyright 2026 Rattle CI/CD Kit Authors
# SPDX-License-Identifier: Apache-2.0

"""Build, lint, verify, and test stages (S1–S4) for `rattle-ci`."""

from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import time
from typing import Any, Sequence

from . import EXIT_ENV_ERROR, EXIT_GATE_FAILED, EXIT_OK
from .config import RattleCIConfig

IGNORED_DIRS = frozenset(
    {".git", ".rattle-ci", "build", "target", ".venv", "venv", "__pycache__"}
)

STDLIB_CRATES = ("core", "os", "access", "heap", "global", "alloc", "std")

# Matches Rattle's render.rt format (`error: <msg>\n --> <path>:<line>:<col>`).
ERROR_BLOCK_RE = re.compile(
    r"^error:\s*(?P<message>.+?)\r?\n\s*-->\s*(?P<path>[^:\r\n]+):(?P<line>\d+):(?P<column>\d+)",
    re.MULTILINE,
)


def parse_rattle_diagnostics(log_text: str) -> list[dict[str, Any]]:
    """Extract structured error diagnostics (`file`, `line`, `column`, `message`) from logs."""
    diagnostics: list[dict[str, Any]] = []
    for match in ERROR_BLOCK_RE.finditer(log_text):
        diagnostics.append(
            {
                "file": match.group("path").strip(),
                "line": int(match.group("line")),
                "column": int(match.group("column")),
                "message": match.group("message").strip(),
            }
        )
    return diagnostics


def parse_bep_summary(bep_path: pathlib.Path) -> dict[str, Any]:
    """Summarize Bazel Build Event Protocol (BEP) JSON-lines file."""
    summary: dict[str, Any] = {
        "bep_present": bep_path.is_file(),
        "targets_succeeded": 0,
        "targets_failed": 0,
        "tests_passed": 0,
        "tests_failed": 0,
        "exit_code": None,
        "outputs": [],
    }
    if not bep_path.is_file():
        return summary

    outputs: list[str] = []
    for line in bep_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue

        event_id = event.get("id", {})
        if "targetCompleted" in event_id and "completed" in event:
            if event["completed"].get("success"):
                summary["targets_succeeded"] += 1
            else:
                summary["targets_failed"] += 1
        elif "testSummary" in event:
            status = event["testSummary"].get("overallStatus", "")
            if status == "PASSED":
                summary["tests_passed"] += 1
            elif status:
                summary["tests_failed"] += 1
        elif "finished" in event:
            ec = event["finished"].get("exitCode", {})
            summary["exit_code"] = ec.get("code")
        elif "namedSetOfFiles" in event:
            for file_obj in event["namedSetOfFiles"].get("files", []):
                uri = file_obj.get("uri", "")
                if uri.startswith("file://"):
                    outputs.append(uri.removeprefix("file://"))

    summary["outputs"] = outputs
    return summary


def state_paths(workspace: pathlib.Path, cfg: RattleCIConfig) -> dict[str, pathlib.Path]:
    """Create and return standard `.rattle-ci` artifact paths."""
    root = workspace / cfg.project.state_dir
    stages = root / "stages"
    logs = root / "logs"
    stages.mkdir(parents=True, exist_ok=True)
    logs.mkdir(parents=True, exist_ok=True)
    return {"root": root, "stages": stages, "logs": logs}


def write_stage_result(
    paths: dict[str, pathlib.Path], stage: str, payload: dict[str, Any]
) -> None:
    """Persist stage outcome JSON for `rattle-ci report`."""
    (paths["stages"] / f"{stage}.json").write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8"
    )


def discover_source_files(
    workspace: pathlib.Path, paths: Sequence[str] = ()
) -> tuple[list[pathlib.Path], list[pathlib.Path]]:
    """Return `(rt_files, antt_files)` under `workspace` (excluding `.core.antt` & build dirs)."""
    roots = [workspace / p for p in paths] if paths else [workspace]
    rt_files: list[pathlib.Path] = []
    antt_files: list[pathlib.Path] = []

    for base in roots:
        if not base.exists():
            continue
        if base.is_file():
            if base.suffix == ".rt":
                rt_files.append(base)
            elif base.suffix == ".antt" and not base.name.endswith(".core.antt"):
                antt_files.append(base)
            continue

        for root, dirs, files in os.walk(base):
            dirs[:] = sorted(
                d for d in dirs if d not in IGNORED_DIRS and not d.startswith("bazel-")
            )
            root_path = pathlib.Path(root)
            for fname in sorted(files):
                fpath = root_path / fname
                if fname.endswith(".rt"):
                    rt_files.append(fpath)
                elif fname.endswith(".antt") and not fname.endswith(".core.antt"):
                    antt_files.append(fpath)

    return rt_files, antt_files


def _run_subprocess(
    cmd: list[str], *, cwd: pathlib.Path, log_path: pathlib.Path | None = None
) -> tuple[int, str, float]:
    start = time.monotonic()
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    elapsed = round(time.monotonic() - start, 3)
    output = proc.stdout or ""
    if log_path is not None:
        log_path.write_text(output, encoding="utf-8")
    return proc.returncode, output, elapsed


def _check_rattle_format(
    workspace: pathlib.Path, rt_files: list[pathlib.Path], *, fix: bool
) -> tuple[int, list[str], str]:
    if not rt_files:
        return EXIT_OK, [], ""

    fmt_bin = shutil.which("rattle_format")
    if fmt_bin is None:
        return EXIT_ENV_ERROR, [], "rattle_format not found in PATH"

    if fix:
        rc, out, _ = _run_subprocess(
            [fmt_bin, *(str(p) for p in rt_files)], cwd=workspace
        )
        return (EXIT_OK if rc == 0 else EXIT_GATE_FAILED), [], out

    dirty: list[str] = []
    outputs: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = pathlib.Path(tmp)
        copied: list[tuple[pathlib.Path, pathlib.Path]] = []
        for orig in rt_files:
            rel = orig.relative_to(workspace)
            dest = tmp_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(orig, dest)
            copied.append((orig, dest))

        rc, out, _ = _run_subprocess(
            [fmt_bin, *(str(dest) for _, dest in copied)], cwd=tmp_root
        )
        if out:
            outputs.append(out)
        if rc != 0:
            return EXIT_GATE_FAILED, [], "\n".join(outputs)

        for orig, dest in copied:
            if orig.read_bytes() != dest.read_bytes():
                dirty.append(str(orig.relative_to(workspace).as_posix()))

    code = EXIT_GATE_FAILED if dirty else EXIT_OK
    return code, dirty, "\n".join(outputs)


def _check_antt_format(
    workspace: pathlib.Path, antt_files: list[pathlib.Path], *, fix: bool
) -> tuple[int, list[str], str]:
    if not antt_files:
        return EXIT_OK, [], ""

    antt_bin = shutil.which("antt")
    if antt_bin is None:
        return EXIT_ENV_ERROR, [], "antt not found in PATH"

    cmd = [antt_bin, "fmt"]
    if not fix:
        cmd.append("--check")
    cmd.extend(str(p) for p in antt_files)

    rc, out, _ = _run_subprocess(cmd, cwd=workspace)
    if rc == 0:
        return EXIT_OK, [], out

    dirty = [
        line.strip()
        for line in out.splitlines()
        if line.strip() and not line.startswith("antt:")
    ]
    return (EXIT_ENV_ERROR if rc == 2 else EXIT_GATE_FAILED), dirty, out


def run_lint(
    workspace: pathlib.Path, cfg: RattleCIConfig, *, fix: bool = False
) -> int:
    """Run S1 format check (`rattle_format` via copy+diff and `antt fmt --check`)."""
    paths = state_paths(workspace, cfg)
    start = time.monotonic()
    rt_files, antt_files = discover_source_files(workspace, cfg.project.lint_paths)

    rt_code, rt_dirty, rt_out = _check_rattle_format(workspace, rt_files, fix=fix)
    antt_code, antt_dirty, antt_out = _check_antt_format(workspace, antt_files, fix=fix)

    combined_log = "\n".join(part for part in (rt_out, antt_out) if part).strip()
    (paths["logs"] / "lint.log").write_text(
        combined_log + ("\n" if combined_log else ""), encoding="utf-8"
    )

    elapsed = round(time.monotonic() - start, 3)
    dirty_files = sorted(set(rt_dirty + antt_dirty))
    if EXIT_ENV_ERROR in (rt_code, antt_code):
        final_code = EXIT_ENV_ERROR
    elif rt_code != EXIT_OK or antt_code != EXIT_OK or dirty_files:
        final_code = EXIT_GATE_FAILED
    else:
        final_code = EXIT_OK

    write_stage_result(
        paths,
        "lint",
        {
            "stage": "lint",
            "passed": final_code == EXIT_OK,
            "exit_code": final_code,
            "duration_s": elapsed,
            "rt_files": len(rt_files),
            "antt_files": len(antt_files),
            "dirty_files": dirty_files,
            "fix_applied": fix,
        },
    )
    if combined_log:
        print(combined_log)
    if dirty_files:
        print("Unformatted files:")
        for rel in dirty_files:
            print(f"  - {rel}")
    return final_code


def _common_bazel_flags(
    cfg: RattleCIConfig,
    *,
    bep_path: pathlib.Path,
    checked_mode: str | None = None,
    read_only_cache: bool = False,
    no_cache: bool = False,
) -> list[str]:
    flags = [f"--build_event_json_file={bep_path}"]
    mode = checked_mode if checked_mode is not None else cfg.project.checked_mode
    flags.append(f"--define=checked={mode}")

    if no_cache:
        flags.extend(["--noremote_accept_cached", "--noremote_upload_local_results"])
        return flags

    if cfg.cache.remote:
        flags.append(f"--remote_cache={cfg.cache.remote}")
        if read_only_cache:
            flags.append("--remote_upload_local_results=false")
    if cfg.cache.disk:
        flags.append(f"--disk_cache={cfg.cache.disk}")
    return flags


def run_build_unproved(workspace: pathlib.Path, cfg: RattleCIConfig) -> int:
    """Run S2 fast unproved build (non-gate feedback; writes UNPROVED marker)."""
    paths = state_paths(workspace, cfg)
    marker = paths["root"] / "unproved.marker"
    marker.write_text("UNPROVED BUILD - NOT FOR RELEASE\n", encoding="utf-8")

    bazel_bin = shutil.which("bazel")
    if bazel_bin is None:
        return EXIT_ENV_ERROR

    log_path = paths["logs"] / "build-unproved.log"
    bep_path = paths["root"] / "bep-unproved.json"

    if cfg.project.entry:
        rattle_bin = shutil.which("rattle")
        if rattle_bin is None:
            return EXIT_ENV_ERROR
        lib_targets = [f"@rattle//library/{c}:all" for c in STDLIB_CRATES]
        rc_lib, out_lib, t_lib = _run_subprocess(
            [bazel_bin, "build", "--output_groups=code", *lib_targets],
            cwd=workspace,
        )
        if rc_lib != 0:
            log_path.write_text(out_lib, encoding="utf-8")
            write_stage_result(
                paths,
                "build_unproved",
                {
                    "stage": "build_unproved",
                    "passed": False,
                    "unproved": True,
                    "exit_code": EXIT_GATE_FAILED,
                    "duration_s": t_lib,
                    "diagnostics": parse_rattle_diagnostics(out_lib),
                },
            )
            print(out_lib)
            return EXIT_GATE_FAILED

        crate_spec = cfg.project.entry
        crate_name = crate_spec.split("=", 1)[0].strip()
        out_dir = paths["root"] / "unproved"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_bin = out_dir / f"{crate_name}.unproved"
        rti_args = [
            f"{c}=bazel-bin/external/rattle+/library/{c}/{c}.rti"
            if (workspace / f"bazel-bin/external/rattle+/library/{c}/{c}.rti").exists()
            else f"{c}=bazel-bin/library/{c}/{c}.rti"
            for c in STDLIB_CRATES
        ]
        cmd = [
            rattle_bin,
            "build",
            "--unproved",
            "--crate-name",
            crate_name,
            "--output",
            str(out_bin),
            "--library-crates",
            ",".join(STDLIB_CRATES),
            *rti_args,
            crate_spec,
        ]
        rc, out_bin_log, t_bin = _run_subprocess(cmd, cwd=workspace)
        combined = out_lib + "\n" + out_bin_log
        log_path.write_text(combined, encoding="utf-8")
        elapsed = round(t_lib + t_bin, 3)
        diags = parse_rattle_diagnostics(combined)
        code = EXIT_OK if rc == 0 else EXIT_GATE_FAILED
        write_stage_result(
            paths,
            "build_unproved",
            {
                "stage": "build_unproved",
                "passed": code == EXIT_OK,
                "unproved": True,
                "exit_code": code,
                "duration_s": elapsed,
                "diagnostics": diags,
                "artifact": str(out_bin.relative_to(workspace).as_posix()),
            },
        )
        print(combined)
        return code

    targets = list(cfg.project.unproved_targets or cfg.project.targets)
    cmd = [
        bazel_bin,
        "build",
        "--output_groups=code",
        f"--build_event_json_file={bep_path}",
        *targets,
    ]
    rc, output, elapsed = _run_subprocess(cmd, cwd=workspace, log_path=log_path)
    code = EXIT_OK if rc == 0 else EXIT_GATE_FAILED
    write_stage_result(
        paths,
        "build_unproved",
        {
            "stage": "build_unproved",
            "passed": code == EXIT_OK,
            "unproved": True,
            "exit_code": code,
            "duration_s": elapsed,
            "bep": parse_bep_summary(bep_path),
            "diagnostics": parse_rattle_diagnostics(output),
        },
    )
    print(output)
    return code


def run_verify(
    workspace: pathlib.Path,
    cfg: RattleCIConfig,
    *,
    checked_mode: str | None = None,
    read_only_cache: bool = False,
    no_cache: bool = False,
) -> int:
    """Run S3 formal proof & compilation gate (`bazel build <targets>`)."""
    bazel_bin = shutil.which("bazel")
    if bazel_bin is None:
        return EXIT_ENV_ERROR

    paths = state_paths(workspace, cfg)
    bep_path = paths["root"] / "bep-verify.json"
    log_path = paths["logs"] / "verify.log"
    ro = read_only_cache or (os.environ.get("RATTLE_CACHE_READ_ONLY") == "1")
    flags = _common_bazel_flags(
        cfg,
        bep_path=bep_path,
        checked_mode=checked_mode,
        read_only_cache=ro,
        no_cache=no_cache,
    )
    cmd = [bazel_bin, "build", *flags, *cfg.project.targets]
    rc, output, elapsed = _run_subprocess(cmd, cwd=workspace, log_path=log_path)
    code = EXIT_OK if rc == 0 else EXIT_GATE_FAILED
    write_stage_result(
        paths,
        "verify",
        {
            "stage": "verify",
            "passed": code == EXIT_OK,
            "exit_code": code,
            "duration_s": elapsed,
            "checked_mode": checked_mode or cfg.project.checked_mode,
            "read_only_cache": ro,
            "no_cache": no_cache,
            "bep": parse_bep_summary(bep_path),
            "diagnostics": parse_rattle_diagnostics(output),
        },
    )
    print(output)
    return code


def run_test(
    workspace: pathlib.Path,
    cfg: RattleCIConfig,
    *,
    checked_mode: str | None = None,
    read_only_cache: bool = False,
    no_cache: bool = False,
) -> int:
    """Run S4 sandboxed tests (`bazel test <targets>` with network disabled)."""
    bazel_bin = shutil.which("bazel")
    if bazel_bin is None:
        return EXIT_ENV_ERROR

    paths = state_paths(workspace, cfg)
    bep_path = paths["root"] / "bep-test.json"
    log_path = paths["logs"] / "test.log"
    ro = read_only_cache or (os.environ.get("RATTLE_CACHE_READ_ONLY") == "1")
    flags = _common_bazel_flags(
        cfg,
        bep_path=bep_path,
        checked_mode=checked_mode,
        read_only_cache=ro,
        no_cache=no_cache,
    )
    cmd = [
        bazel_bin,
        "test",
        "--sandbox_default_allow_network=false",
        *flags,
        *cfg.project.targets,
    ]
    rc, output, elapsed = _run_subprocess(cmd, cwd=workspace, log_path=log_path)
    code = EXIT_OK if rc == 0 else EXIT_GATE_FAILED
    write_stage_result(
        paths,
        "test",
        {
            "stage": "test",
            "passed": code == EXIT_OK,
            "exit_code": code,
            "duration_s": elapsed,
            "bep": parse_bep_summary(bep_path),
            "diagnostics": parse_rattle_diagnostics(output),
        },
    )
    print(output)
    return code


def handle_lint(args: Any, cfg: RattleCIConfig) -> int:
    return run_lint(pathlib.Path.cwd(), cfg, fix=args.fix)


def handle_build(args: Any, cfg: RattleCIConfig) -> int:
    if not args.unproved:
        print("rattle-ci build: only `--unproved` is supported (use `verify` for proved builds)")
        return EXIT_ENV_ERROR
    return run_build_unproved(pathlib.Path.cwd(), cfg)


def handle_verify(args: Any, cfg: RattleCIConfig) -> int:
    return run_verify(
        pathlib.Path.cwd(),
        cfg,
        checked_mode=args.checked_mode,
        read_only_cache=args.read_only_cache,
        no_cache=args.no_cache,
    )


def handle_test(args: Any, cfg: RattleCIConfig) -> int:
    return run_test(
        pathlib.Path.cwd(),
        cfg,
        checked_mode=args.checked_mode,
        read_only_cache=args.read_only_cache,
        no_cache=args.no_cache,
    )
