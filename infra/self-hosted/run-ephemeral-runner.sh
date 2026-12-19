#!/usr/bin/env bash
# Copyright 2026 Rattle CI/CD Kit Authors
# SPDX-License-Identifier: Apache-2.0

# Starts a single-use ephemeral GitHub Actions self-hosted runner (`rattle-builder`)
# via GitHub's Just-In-Time (JIT) runner API on any Linux/WSL2 host with Docker.
#
# Prerequisites:
#   - gh CLI authenticated with admin access to the repository
#   - Docker daemon running and accessible to current user
#   - curl, tar, sha256sum

set -euo pipefail

REPO="${1:-Ace4rr/rattle-CI-CD-Kit}"
RUNNER_VERSION="${RUNNER_VERSION:-2.339.1}"
RUNNER_SHA256="${RUNNER_SHA256:-54f810059f43463d2caf9d57fec2fc04fab8f57fd207c6d77be57ff7f07ba11f}"
RUNNER_DIR="${RUNNER_DIR:-${HOME}/.cache/rattle-actions-runner}"
RUNNER_NAME="rattle-builder-$(hostname)-$(date -u +%Y%m%d-%H%M%S)"

for cmd in gh docker curl tar sha256sum python3; do
  if ! command -v "${cmd}" >/dev/null 2>&1; then
    echo "error: required command not found: ${cmd}" >&2
    exit 2
  fi
done

if ! docker info >/dev/null 2>&1; then
  echo "error: Docker daemon is not reachable for current user" >&2
  exit 2
fi

if [ ! -x "${RUNNER_DIR}/run.sh" ]; then
  echo "==> Downloading actions-runner v${RUNNER_VERSION} into ${RUNNER_DIR}..."
  mkdir -p "${RUNNER_DIR}"
  tmp_tar="$(mktemp)"
  trap 'rm -f "${tmp_tar}"' EXIT
  curl -fsSL -o "${tmp_tar}" \
    "https://github.com/actions/runner/releases/download/v${RUNNER_VERSION}/actions-runner-linux-x64-${RUNNER_VERSION}.tar.gz"
  echo "${RUNNER_SHA256}  ${tmp_tar}" | sha256sum --check --strict -
  tar xzf "${tmp_tar}" -C "${RUNNER_DIR}"
  rm -f "${tmp_tar}"
  if command -v sudo >/dev/null 2>&1 && [ -x "${RUNNER_DIR}/bin/installdependencies.sh" ]; then
    sudo "${RUNNER_DIR}/bin/installdependencies.sh" || true
  fi
fi

echo "==> Requesting ephemeral JIT config for ${REPO} (${RUNNER_NAME})..."
JIT_CONFIG="$(
  gh api \
    --method POST \
    -H "Accept: application/vnd.github+json" \
    "/repos/${REPO}/actions/runners/generate-jitconfig" \
    -f name="${RUNNER_NAME}" \
    -F runner_group_id=1 \
    -f 'labels[]=self-hosted' \
    -f 'labels[]=linux' \
    -f 'labels[]=x64' \
    -f 'labels[]=rattle-builder' \
    --jq '.encoded_jit_config'
)"

if [ -z "${JIT_CONFIG}" ]; then
  echo "error: empty encoded_jit_config returned by GitHub API" >&2
  exit 1
fi

echo "==> Runner ready. Trigger workflow in another terminal if not queued yet:"
echo "    gh workflow run toolchain-image.yml -R ${REPO}"
echo "==> Waiting for 1 job, then exiting cleanly..."
cd "${RUNNER_DIR}"
exec ./run.sh --jitconfig "${JIT_CONFIG}"
