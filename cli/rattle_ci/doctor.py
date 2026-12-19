# Copyright 2026 Rattle CI/CD Kit Authors
# SPDX-License-Identifier: Apache-2.0

"""Preflight diagnostics (`rattle-ci doctor`) for Rattle CI/CD runners and containers."""

from __future__ import annotations

import dataclasses
import json
import os
import pathlib
import platform
import shutil
import sys
from typing import Any

from . import EXIT_GATE_FAILED, EXIT_OK

DEFAULT_MIN_RAM_GIB = 14.5  # Nominal 16 GiB host minus kernel reserve
DEFAULT_MIN_DISK_GB = 10.0

X86_64_V3_REQUIRED_FLAGS = frozenset(
    {"avx", "avx2", "bmi1", "bmi2", "fma", "movbe", "popcnt", "sse4_2"}
)


@dataclasses.dataclass(frozen=True)
class CheckResult:
    """Outcome of a single preflight check."""

    name: str
    passed: bool
    detail: str
    required: bool = True

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


def parse_cpu_flags(cpuinfo_text: str) -> set[str]:
    """Extract the union of CPU flag tokens from `/proc/cpuinfo` text."""
    flags: set[str] = set()
    for line in cpuinfo_text.splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip() in {"flags", "Features"}:
            flags.update(value.strip().split())
    return flags


def parse_meminfo_gib(meminfo_text: str) -> float | None:
    """Parse `MemTotal` in GiB (1024^3 bytes) from `/proc/meminfo` text."""
    for line in meminfo_text.splitlines():
        if line.startswith("MemTotal:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                kib = int(parts[1])
                return kib / (1024.0 * 1024.0)
    return None


def _check_os_and_arch() -> list[CheckResult]:
    system = platform.system()
    machine = platform.machine().lower()
    return [
        CheckResult(
            name="os",
            passed=(system == "Linux"),
            detail=f"detected {system} (Rattle targets x86-64 Linux)",
        ),
        CheckResult(
            name="arch",
            passed=(machine in {"x86_64", "amd64"}),
            detail=f"detected {machine or 'unknown'} (requires x86_64)",
        ),
    ]


def _check_cpu(cpuinfo_path: pathlib.Path) -> list[CheckResult]:
    if not cpuinfo_path.exists():
        return [
            CheckResult(
                name="cpu_avx2",
                passed=False,
                detail=f"{cpuinfo_path} not found",
            )
        ]

    flags = parse_cpu_flags(cpuinfo_path.read_text(encoding="utf-8", errors="replace"))
    has_avx2 = "avx2" in flags
    missing_v3 = sorted(X86_64_V3_REQUIRED_FLAGS - flags)
    if "abm" not in flags and "lzcnt" not in flags:
        missing_v3.append("lzcnt/abm")

    return [
        CheckResult(
            name="cpu_avx2",
            passed=has_avx2,
            detail="avx2 present" if has_avx2 else "avx2 flag missing in /proc/cpuinfo",
        ),
        CheckResult(
            name="cpu_x86_64_v3",
            passed=(len(missing_v3) == 0),
            detail="all x86-64-v3 flags present"
            if not missing_v3
            else f"missing flags: {', '.join(missing_v3)}",
            required=False,
        ),
    ]


def _check_memory(meminfo_path: pathlib.Path, min_ram_gib: float) -> CheckResult:
    if not meminfo_path.exists():
        return CheckResult(
            name="memory_gib",
            passed=False,
            detail=f"{meminfo_path} not found",
        )
    ram_gib = parse_meminfo_gib(meminfo_path.read_text(encoding="utf-8", errors="replace"))
    if ram_gib is None:
        return CheckResult(
            name="memory_gib",
            passed=False,
            detail="unable to parse MemTotal from /proc/meminfo",
        )
    return CheckResult(
        name="memory_gib",
        passed=(ram_gib >= min_ram_gib),
        detail=f"{ram_gib:.2f} GiB visible (threshold >= {min_ram_gib:.2f} GiB)",
    )


def _check_disk(target_dir: pathlib.Path, min_disk_gb: float) -> CheckResult:
    probe = target_dir if target_dir.exists() else pathlib.Path("/")
    usage = shutil.disk_usage(probe)
    free_gb = usage.free / 1_000_000_000.0
    return CheckResult(
        name="disk_gb",
        passed=(free_gb >= min_disk_gb),
        detail=f"{free_gb:.2f} GB free at {probe} (threshold >= {min_disk_gb:.2f} GB)",
    )


def _check_toolchain(
    rattle_home: pathlib.Path,
    x86_model_dir: pathlib.Path,
    metadata_path: pathlib.Path,
    expected_rattle_sha: str | None,
) -> list[CheckResult]:
    results: list[CheckResult] = []
    required_bins = ("bazel", "gcc", "ld.bfd", "rattle", "antt", "antt-core")
    for binary in required_bins:
        resolved = shutil.which(binary)
        results.append(
            CheckResult(
                name=f"bin_{binary}",
                passed=(resolved is not None),
                detail=resolved or f"{binary} not found in PATH",
            )
        )

    fmt_bin = shutil.which("rattle_format")
    results.append(
        CheckResult(
            name="bin_rattle_format",
            passed=(fmt_bin is not None),
            detail=fmt_bin or "rattle_format not found in PATH",
            required=False,
        )
    )

    module_bazel = rattle_home / "MODULE.bazel"
    antt_lib = rattle_home / "antt" / "lib"
    checked_dir = rattle_home / "build" / "checked"
    checked_tars = list(checked_dir.glob("*.tar")) if checked_dir.is_dir() else []
    layout_ok = (
        module_bazel.is_file()
        and (rattle_home / "build" / "rattle").is_file()
        and antt_lib.is_dir()
        and (x86_model_dir / "x86" / "antt").is_dir()
        and (x86_model_dir / "x86-user" / "antt").is_dir()
    )
    results.append(
        CheckResult(
            name="toolchain_layout",
            passed=layout_ok,
            detail=(
                f"rattle_home={rattle_home}, x86_model={x86_model_dir}, "
                f"checked_tars={len(checked_tars)}"
            ),
        )
    )

    results.append(
        CheckResult(
            name="checked_cache",
            passed=(len(checked_tars) > 0),
            detail=f"{len(checked_tars)} prechecked .tar archives in {checked_dir}",
            required=False,
        )
    )

    if metadata_path.is_file():
        try:
            meta = json.loads(metadata_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            results.append(
                CheckResult(
                    name="metadata",
                    passed=False,
                    detail=f"invalid JSON in {metadata_path}: {exc}",
                )
            )
            return results

        sha = meta.get("rattle_sha", "")
        sha_ok = not expected_rattle_sha or sha == expected_rattle_sha
        results.append(
            CheckResult(
                name="metadata",
                passed=sha_ok,
                detail=f"kit={meta.get('kit_version')} rattle_sha={sha} bin_sha256={meta.get('rattle_bin_sha256')}",
            )
        )
    else:
        results.append(
            CheckResult(
                name="metadata",
                passed=False,
                detail=f"{metadata_path} not found",
                required=False,
            )
        )

    return results


def run_doctor(
    *,
    min_ram_gib: float = DEFAULT_MIN_RAM_GIB,
    min_disk_gb: float = DEFAULT_MIN_DISK_GB,
    skip_toolchain: bool = False,
    expected_rattle_sha: str | None = None,
    work_dir: pathlib.Path | None = None,
    cpuinfo_path: pathlib.Path = pathlib.Path("/proc/cpuinfo"),
    meminfo_path: pathlib.Path = pathlib.Path("/proc/meminfo"),
    rattle_home: pathlib.Path | None = None,
    x86_model_dir: pathlib.Path | None = None,
    metadata_path: pathlib.Path | None = None,
) -> tuple[int, list[CheckResult]]:
    """Run all preflight checks and return `(exit_code, results)`."""
    checks: list[CheckResult] = []
    checks.extend(_check_os_and_arch())
    checks.extend(_check_cpu(cpuinfo_path))
    checks.append(_check_memory(meminfo_path, min_ram_gib))
    checks.append(_check_disk(work_dir or pathlib.Path.cwd(), min_disk_gb))

    if not skip_toolchain:
        resolved_rattle_home = rattle_home or pathlib.Path(
            os.environ.get("RATTLE_HOME", "/opt/rattle/rattle")
        )
        resolved_x86_model = x86_model_dir or pathlib.Path(
            os.environ.get("X86_MODEL", "/opt/rattle/x86-model")
        )
        resolved_metadata = metadata_path or pathlib.Path(
            os.environ.get("RATTLE_METADATA", "/opt/rattle/metadata.json")
        )
        checks.extend(
            _check_toolchain(
                resolved_rattle_home,
                resolved_x86_model,
                resolved_metadata,
                expected_rattle_sha,
            )
        )

    failed_required = [c for c in checks if c.required and not c.passed]
    exit_code = EXIT_GATE_FAILED if failed_required else EXIT_OK
    return exit_code, checks


def format_report(results: list[CheckResult], *, as_json: bool) -> str:
    """Format doctor results as human-readable text or JSON."""
    passed = all(r.passed for r in results if r.required)
    if as_json:
        return json.dumps(
            {"passed": passed, "checks": [r.to_dict() for r in results]},
            indent=2,
        )

    lines = []
    for item in results:
        status = "PASS" if item.passed else ("FAIL" if item.required else "WARN")
        lines.append(f"[{status}] {item.name}: {item.detail}")
    lines.append(f"Overall: {'PASS' if passed else 'FAIL'}")
    return "\n".join(lines)


def handle_doctor(args: Any) -> int:
    """CLI entrypoint for `rattle-ci doctor`."""
    code, results = run_doctor(
        min_ram_gib=args.min_ram_gib,
        min_disk_gb=args.min_disk_gb,
        skip_toolchain=args.skip_toolchain,
        expected_rattle_sha=args.expected_rattle_sha,
    )
    print(format_report(results, as_json=args.json))
    try:
        stages_dir = pathlib.Path.cwd() / ".rattle-ci" / "stages"
        stages_dir.mkdir(parents=True, exist_ok=True)
        (stages_dir / "doctor.json").write_text(
            json.dumps(
                {
                    "stage": "doctor",
                    "passed": code == EXIT_OK,
                    "exit_code": code,
                    "checks": [r.to_dict() for r in results],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    except OSError:
        pass
    if code != EXIT_OK:
        print("rattle-ci doctor: preflight gate failed", file=sys.stderr)
    return code
