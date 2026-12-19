# Copyright 2026 Rattle CI/CD Kit Authors
# SPDX-License-Identifier: Apache-2.0

"""Command-line entrypoint for `rattle-ci`."""

from __future__ import annotations

import argparse
import sys
from typing import Sequence

from . import EXIT_ENV_ERROR, EXIT_INTERNAL_ERROR, __version__
from .doctor import DEFAULT_MIN_DISK_GB, DEFAULT_MIN_RAM_GIB, handle_doctor


def build_parser() -> argparse.ArgumentParser:
    """Construct top-level CLI parser."""
    parser = argparse.ArgumentParser(
        prog="rattle-ci",
        description="Platform-independent CI/CD quality gate for Rattle",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    doctor = subparsers.add_parser(
        "doctor",
        help="Run preflight checks (OS, x86-64, AVX2, RAM, disk, toolchain layout)",
    )
    doctor.add_argument(
        "--json",
        action="store_true",
        help="Emit JSON output instead of human-readable text",
    )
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
    doctor.set_defaults(handler=handle_doctor)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments and execute the selected subcommand."""
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else EXIT_ENV_ERROR
        return 0 if code == 0 else EXIT_ENV_ERROR

    try:
        return int(args.handler(args))
    except KeyboardInterrupt:
        return EXIT_ENV_ERROR
    except Exception as exc:  # pragma: no cover - defensive top-level guard
        print(f"rattle-ci internal error: {exc}", file=sys.stderr)
        return EXIT_INTERNAL_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
