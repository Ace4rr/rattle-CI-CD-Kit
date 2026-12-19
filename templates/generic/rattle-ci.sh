#!/usr/bin/env bash
# Copyright 2026 Rattle CI/CD Kit Authors
# SPDX-License-Identifier: Apache-2.0

# Platform-independent wrapper running rattle-ci stages inside the pinned
# rattle-toolchain container. Suitable for local Linux/WSL2 or any CI runner.
#
# Usage:
#   ./rattle-ci.sh all                 # runs S0..S6 (S2 is non-blocking)
#   ./rattle-ci.sh verify              # runs a single stage
#   RATTLE_IMAGE=ghcr.io/ace4rr/rattle-toolchain@sha256:... ./rattle-ci.sh all

set -euo pipefail

IMAGE="${RATTLE_IMAGE:-ghcr.io/ace4rr/rattle-toolchain:latest}"
CONFIG="${RATTLE_CONFIG:-.rattle-ci.toml}"
STAGE="${1:-all}"
shift || true

run_in_container() {
  local net_flag=()
  if [ "${1:-}" = "--no-net" ]; then
    net_flag=(--network none)
    shift
  fi
  docker run --rm "${net_flag[@]}" \
    -v "${PWD}:/workspace" \
    -w /workspace \
    "${IMAGE}" \
    rattle-ci -c "${CONFIG}" "$@"
}

run_stage() {
  case "$1" in
    doctor)
      docker run --rm --network none -v "${PWD}:/workspace" -w /workspace \
        "${IMAGE}" rattle-ci doctor --json
      ;;
    lint) run_in_container lint "$@" ;;
    build-unproved) run_in_container build --unproved "$@" ;;
    verify) run_in_container verify "$@" ;;
    test) run_in_container --no-net test "$@" ;;
    audit) run_in_container audit "$@" ;;
    report) run_in_container report --no-github-summary "$@" ;;
    release-check) run_in_container release-check "$@" ;;
    *)
      echo "Unknown stage: $1" >&2
      echo "Valid stages: all, doctor, lint, build-unproved, verify, test, audit, report, release-check" >&2
      exit 2
      ;;
  esac
}

if [ "${STAGE}" != "all" ]; then
  run_stage "${STAGE}" "$@"
  exit 0
fi

gate_rc=0
run_stage doctor
run_stage lint
run_stage build-unproved || echo "Warning: unproved fast build failed (non-gate)" >&2
run_stage verify || gate_rc=$?
if [ "${gate_rc}" -eq 0 ]; then
  run_stage test || gate_rc=$?
  run_stage audit || gate_rc=$?
fi
run_stage report || true
exit "${gate_rc}"
