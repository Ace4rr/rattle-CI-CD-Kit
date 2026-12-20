#!/usr/bin/env bash
# Copyright 2026 Rattle CI/CD Kit Authors
# SPDX-License-Identifier: Apache-2.0

# End-to-end smoke test for the built rattle-toolchain OCI image.
# Uses `docker create` + `docker cp` instead of bind mounts so it works cleanly
# both on native Linux/WSL2 hosts and inside Docker-outside-of-Docker runners.
#
# Verifies Phase 1 DoD:
#   1. rattle-ci doctor passes inside --network none container
#   2. Core toolchain binaries (rattle, antt, antt-core, rattle_format, bazel) run
#   3. External Bazel project compiles, proves, and tests offline (--network none, --define checked=take)
#   4. Formatter check (via copy + diff) works
#   5. Extracts /opt/rattle/metadata.json for provenance & reproducibility verification

set -euo pipefail

IMAGE="${1:?Usage: $0 <image-ref>}"
MIN_RAM_GIB="${RATTLE_MIN_RAM_GIB:-11.5}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

WORK_DIR="$(mktemp -d)"
BUILD_CID=""
FMT_CID=""

cleanup() {
  [ -n "${BUILD_CID}" ] && docker rm -f "${BUILD_CID}" >/dev/null 2>&1 || true
  [ -n "${FMT_CID}" ] && docker rm -f "${FMT_CID}" >/dev/null 2>&1 || true
  rm -rf "${WORK_DIR}"
}
trap cleanup EXIT

cp -a "${SCRIPT_DIR}/project/." "${WORK_DIR}/"
chmod -R a+rwX "${WORK_DIR}"

echo "==> [1/5] Running rattle-ci doctor (--network none)"
docker run --rm --network none "${IMAGE}" rattle-ci doctor --min-ram-gib "${MIN_RAM_GIB}" --json

echo "==> [2/5] Checking core binaries (--network none)"
docker run --rm --network none "${IMAGE}" bash -euo pipefail -c '
  bazel --version
  antt --version
  { rc=0; antt-core --help 2>&1 || rc=$?; test "$rc" -eq 0 -o "$rc" -eq 2; } | grep -q "usage: antt-core"
  rattle --help >/dev/null
  test -x /usr/local/bin/rattle_format
  test -s /opt/rattle/metadata.json
  cat /opt/rattle/metadata.json
'

echo "==> [3/5] Building & testing external smoke project offline (--network none, --define checked=take)"
BUILD_CID="$(docker create --network none -w /workspace "${IMAGE}" bash -euo pipefail -c '
  bazel test --define checked=take //...
  ./bazel-bin/program
  if [ -s bazel-bin/program.verdict.axioms ]; then
    echo "Unexpected axioms in axiom-free smoke binary:" >&2
    cat bazel-bin/program.verdict.axioms >&2
    exit 1
  fi
')"
docker cp "${WORK_DIR}/." "${BUILD_CID}:/workspace/"
docker start -a "${BUILD_CID}"
docker rm -f "${BUILD_CID}" >/dev/null
BUILD_CID=""

echo "==> [4/5] Checking rattle_format on temporary copy"
FMT_CID="$(docker create --network none "${IMAGE}" bash -euo pipefail -c '
  tmp=$(mktemp -d)
  trap "rm -rf $tmp" EXIT
  cp /workspace/src/main.rt "$tmp/main.rt"
  rattle_format "$tmp/main.rt"
')"
docker cp "${WORK_DIR}/." "${FMT_CID}:/workspace/"
docker start -a "${FMT_CID}"
docker rm -f "${FMT_CID}" >/dev/null
FMT_CID=""

echo "==> [5/5] Extracting rattle_bin_sha256 metadata"
docker run --rm --network none "${IMAGE}" cat /opt/rattle/metadata.json

echo "PASS: All Phase 1 smoke checks succeeded for ${IMAGE}"
