# Copyright 2026 Rattle CI/CD Kit Authors
# SPDX-License-Identifier: Apache-2.0

"""Command-line entrypoint for `rattle-ci`."""

from __future__ import annotations

import argparse
import sys
from typing import Sequence

from . import EXIT_ENV_ERROR, EXIT_INTERNAL_ERROR, __version__
from .audit import handle_audit
from .build import handle_build, handle_lint, handle_test, handle_verify
from .config import DEFAULT_CONFIG_PATH, ConfigError, load_config
from .doctor import DEFAULT_MIN_DISK_GB, DEFAULT_MIN_RAM_GIB, handle_doctor
from .release import handle_release_check
from .report import handle_report


def build_parser() -> argparse.ArgumentParser:
    """Construct top-level CLI parser with all S0–S7 subcommands."""
    parser = argparse.ArgumentParser(
        prog="rattle-ci",
        description="Platform-independent CI/CD quality gate for Rattle",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "-c",
        "--config",
        default=DEFAULT_CONFIG_PATH,
        help=f"Path to config file (default: {DEFAULT_CONFIG_PATH})",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    doctor = subparsers.add_parser(
        "doctor",
        help="S0: Run preflight checks (OS, x86-64, AVX2, RAM, disk, toolchain layout)",
    )
    doctor.add_argument("--json", action="store_true", help="Emit JSON output")
    doctor.add_argument(
        "--min-ram-gib",
        type=float,
        default=DEFAULT_MIN_RAM_GIB,
        help=f"Minimum visible RAM in GiB (default: {DEFAULT_MIN_RAM_GIB})",
    )
    doctor.add_argument(
        "--min-disk-gb",
        type=float,
        default=DEFAULT_MIN_DISK_GB,
        help=f"Minimum free disk space in GB (default: {DEFAULT_MIN_DISK_GB})",
    )
    doctor.add_argument(
        "--skip-toolchain",
        action="store_true",
        help="Check host OS/CPU/RAM/disk only (skip container toolchain checks)",
    )
    doctor.add_argument(
        "--expected-rattle-sha",
        default=None,
        help="Verify /opt/rattle/metadata.json matches expected Rattle commit SHA",
    )
    doctor.set_defaults(handler=handle_doctor, needs_config=False)

    lint = subparsers.add_parser(
        "lint",
        help="S1: Check formatting of .rt (rattle_format) and .antt (antt fmt --check)",
    )
    lint.add_argument("--fix", action="store_true", help="Apply formatting in place")
    lint.set_defaults(handler=handle_lint, needs_config=True)

    build = subparsers.add_parser(
        "build",
        help="S2: Fast feedback build (`--unproved`, non-gate)",
    )
    build.add_argument(
        "--unproved",
        action="store_true",
        help="Compile without proof checking (marks output UNPROVED)",
    )
    build.set_defaults(handler=handle_build, needs_config=True)

    for cmd_name, help_text, handler in (
        ("verify", "S3: Compile and verify proofs via Bazel", handle_verify),
        ("test", "S4: Run sandboxed Bazel tests", handle_test),
    ):
        sub = subparsers.add_parser(cmd_name, help=help_text)
        sub.add_argument(
            "--checked-mode",
            choices=("take", "off"),
            default=None,
            help="Override [project].checked_mode for Bazel --define checked=...",
        )
        sub.add_argument(
            "--read-only-cache",
            action="store_true",
            help="Disable uploading local results to remote Bazel cache",
        )
        sub.add_argument(
            "--no-cache",
            action="store_true",
            help="Bypass remote and disk Bazel caches completely",
        )
        sub.set_defaults(handler=handler, needs_config=True)

    audit = subparsers.add_parser(
        "audit",
        help="S5: Audit *.verdict.axioms against baseline, review paths, and unproved artifacts",
    )
    audit.add_argument(
        "--update-baseline",
        action="store_true",
        help="Write current *.verdict.axioms to [audit].axioms_baseline",
    )
    audit.add_argument(
        "--base-ref",
        default=None,
        help="Git base ref/SHA for checking modified specs/lemmas",
    )
    audit.add_argument(
        "--enforce-review",
        action="store_true",
        help="Fail if protected review_paths changed without RATTLE_CODEOWNERS_APPROVED=1",
    )
    audit.add_argument(
        "--allow-unproved-artifacts",
        action="store_true",
        help="Do not fail when .unproved markers are present in workspace",
    )
    audit.set_defaults(handler=handle_audit, needs_config=True)

    report = subparsers.add_parser(
        "report",
        help="S6: Generate Markdown summary, report.json, and SARIF 2.1.0",
    )
    report.add_argument(
        "--no-github-summary",
        action="store_true",
        help="Do not append summary to GITHUB_STEP_SUMMARY",
    )
    report.set_defaults(handler=handle_report, needs_config=True)

    release = subparsers.add_parser(
        "release-check",
        help="S7: Clean build without caches, audit, antt-core theorem recheck, and smoke run",
    )
    release.set_defaults(handler=handle_release_check, needs_config=True)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments, load config if needed, and execute subcommand."""
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else EXIT_ENV_ERROR
        return 0 if code == 0 else EXIT_ENV_ERROR

    try:
        if getattr(args, "needs_config", False):
            cfg = load_config(args.config)
            return int(args.handler(args, cfg))
        return int(args.handler(args))
    except ConfigError as exc:
        print(f"rattle-ci config error: {exc}", file=sys.stderr)
        return EXIT_ENV_ERROR
    except KeyboardInterrupt:
        return EXIT_ENV_ERROR
    except Exception as exc:  # pragma: no cover - defensive top-level guard
        print(f"rattle-ci internal error: {exc}", file=sys.stderr)
        return EXIT_INTERNAL_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
