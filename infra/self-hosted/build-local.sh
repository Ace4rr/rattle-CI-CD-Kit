#!/usr/bin/env bash
# Copyright 2026 Rattle CI/CD Kit Authors
# SPDX-License-Identifier: Apache-2.0

# Builds rattle-toolchain locally from versions.lock, runs offline smoke tests,
# and optionally pushes to GHCR. Designed for Linux/WSL2 hosts (16 GiB+ RAM, AVX2).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
cd "${REPO_ROOT}"

PUSH=false
OWNER="${GITHUB_REPOSITORY_OWNER:-ace4rr}"
RECHECK_BACKEND="${RECHECK_BACKEND:-false}"
BOOTSTRAP_SLOTS="${BOOTSTRAP_SLOTS:-0}"

while [ $# -gt 0 ]; do
  case "$1" in
    --push)
      PUSH=true
      shift
      ;;
    --owner)
      OWNER="${2:?Missing value for --owner}"
      shift 2
      ;;
    --recheck-backend)
      RECHECK_BACKEND=true
      shift
      ;;
    -h|--help)
      echo "Usage: $0 [--push] [--owner <github-owner>] [--recheck-backend]"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
  esac
done

source "${REPO_ROOT}/versions.lock"

OWNER_LOWER="${OWNER,,}"
IMAGE_REPO="ghcr.io/${OWNER_LOWER}/rattle-toolchain"
IMAGE_TAG="${RATTLE_SHA:0:12}-${KIT_VERSION}"
FULL_TAG="${IMAGE_REPO}:${IMAGE_TAG}"

echo "==> [1/4] Preflight check on host"
PYTHONPATH="${REPO_ROOT}/cli" python3 -m rattle_ci doctor \
  --skip-toolchain --min-ram-gib 11.5 --min-disk-gb 80

echo "==> [2/4] Building ${FULL_TAG} (auto memory/concurrency tuning from host MemTotal)"
DOCKER_BUILDKIT=1 BUILDKIT_PROGRESS=plain docker build \
  --platform linux/amd64 \
  -f "${REPO_ROOT}/docker/toolchain.Dockerfile" \
  --build-arg "BASE_IMAGE=${BASE_IMAGE}" \
  --build-arg "KIT_VERSION=${KIT_VERSION}" \
  --build-arg "RATTLE_REPO=${RATTLE_REPO}" \
  --build-arg "RATTLE_SHA=${RATTLE_SHA}" \
  --build-arg "RUST_TOOLCHAIN=${RUST_TOOLCHAIN}" \
  --build-arg "RUSTUP_VERSION=${RUSTUP_VERSION}" \
  --build-arg "RUSTUP_SHA256=${RUSTUP_SHA256}" \
  --build-arg "BAZEL_VERSION=${BAZEL_VERSION}" \
  --build-arg "BAZELISK_VERSION=${BAZELISK_VERSION}" \
  --build-arg "BAZELISK_SHA256=${BAZELISK_SHA256}" \
  --build-arg "RECHECK_BACKEND=${RECHECK_BACKEND}" \
  --build-arg "BOOTSTRAP_SLOTS=${BOOTSTRAP_SLOTS}" \
  -t "${FULL_TAG}" \
  -t "${IMAGE_REPO}:latest" \
  "${REPO_ROOT}"

echo "==> [3/4] Running offline smoke tests"
bash "${REPO_ROOT}/docker/smoke/verify-image.sh" "${FULL_TAG}"

if [ "${PUSH}" = "true" ]; then
  echo "==> [4/4] Pushing ${FULL_TAG} and resolving immutable digest"
  docker push "${FULL_TAG}"
  docker push "${IMAGE_REPO}:latest"
  REPO_DIGEST="$(docker inspect --format='{{index .RepoDigests 0}}' "${FULL_TAG}")"
  echo "Published: ${REPO_DIGEST}"
else
  echo "==> [4/4] Skipping push (pass --push after 'docker login ghcr.io' to publish)"
fi
