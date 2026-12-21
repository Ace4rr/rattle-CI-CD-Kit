# syntax=docker/dockerfile:1.7
# Copyright 2026 Rattle CI/CD Kit Authors
# SPDX-License-Identifier: Apache-2.0

FROM --platform=linux/amd64 ubuntu:24.04@sha256:b70dd3c4c01054b2d52f59986b17a9b070612a0a8eee1bc8a8dde885bd120e18

ARG RUNNER_VERSION=2.339.1
ARG RUNNER_SHA256=54f810059f43463d2caf9d57fec2fc04fab8f57fd207c6d77be57ff7f07ba11f

ENV DEBIAN_FRONTEND=noninteractive \
    TZ=UTC

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates \
      curl \
      docker.io \
      docker-buildx \
      gettext-base \
      git \
      jq \
      python3 \
      sudo \
      tar \
      unzip \
      xz-utils \
      zstd \
    && rm -rf /var/lib/apt/lists/* \
    && docker buildx version

RUN useradd -m -s /bin/bash -G docker runner \
    && mkdir -p /opt/actions-runner \
    && cd /opt/actions-runner \
    && curl -fsSL -o actions-runner.tar.gz \
         "https://github.com/actions/runner/releases/download/v${RUNNER_VERSION}/actions-runner-linux-x64-${RUNNER_VERSION}.tar.gz" \
    && echo "${RUNNER_SHA256}  actions-runner.tar.gz" | sha256sum --check --strict - \
    && tar xzf actions-runner.tar.gz \
    && rm -f actions-runner.tar.gz \
    && ./bin/installdependencies.sh \
    && chown -R runner:runner /opt/actions-runner

RUN cat <<'EOF' > /usr/local/bin/entrypoint.sh
#!/usr/bin/env bash
set -euo pipefail

if [ -z "${JIT_CONFIG:-}" ]; then
  echo "error: JIT_CONFIG env var is required" >&2
  exit 2
fi

if [ -S /var/run/docker.sock ]; then
  sock_gid=$(stat -c '%g' /var/run/docker.sock)
  if ! getent group "${sock_gid}" >/dev/null 2>&1; then
    groupmod -g "${sock_gid}" docker || groupadd -g "${sock_gid}" dockersock
  fi
  sock_group=$(getent group "${sock_gid}" | cut -d: -f1)
  usermod -aG "${sock_group}" runner
fi

exec sudo -u runner -H bash -euo pipefail -c 'cd /opt/actions-runner && exec ./run.sh --jitconfig "$1"' _ "${JIT_CONFIG}"
EOF
RUN chmod 0755 /usr/local/bin/entrypoint.sh

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
