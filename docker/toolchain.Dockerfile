# syntax=docker/dockerfile:1.7
# Copyright 2026 Rattle CI/CD Kit Authors
# SPDX-License-Identifier: Apache-2.0

ARG BASE_IMAGE=ubuntu:24.04@sha256:b70dd3c4c01054b2d52f59986b17a9b070612a0a8eee1bc8a8dde885bd120e18

# ==============================================================================
# Stage 1: builder — clones pinned anthropics/rattle, bootstraps compiler,
# builds antt/antt-core/rattle_format, records checked std/logic proofs, and
# warms the offline Bazel repository cache.
# ==============================================================================
FROM --platform=linux/amd64 ${BASE_IMAGE} AS builder

ARG KIT_VERSION=0.1.0
ARG RATTLE_REPO=https://github.com/anthropics/rattle.git
ARG RATTLE_SHA=3237c1496bb7566637d2bacf51c67d8c984d4e56
ARG RUST_TOOLCHAIN=nightly-2026-08-15
ARG RUSTUP_VERSION=1.29.4
ARG RUSTUP_SHA256=dd881cd289f588cae10e098b675fe77e2dc66cba7246a2ef2381f33a0f363c13
ARG BAZEL_VERSION=9.3.1
ARG BAZELISK_VERSION=v1.31.0
ARG BAZELISK_SHA256=37c6c243a5a0d2cb6a16a74012c108c47ae9eb5c0455251881e66e7f393a4ce1
ARG RECHECK_BACKEND=false

ENV DEBIAN_FRONTEND=noninteractive \
    TZ=UTC \
    LC_ALL=C.UTF-8 \
    LANG=C.UTF-8 \
    RUSTUP_HOME=/opt/rustup \
    CARGO_HOME=/opt/cargo \
    BAZELISK_HOME=/opt/bazelisk-home \
    USE_BAZEL_VERSION=${BAZEL_VERSION} \
    PATH="/opt/cargo/bin:/usr/local/bin:${PATH}"

RUN apt-get update && apt-get install -y --no-install-recommends \
      bash \
      binutils \
      build-essential \
      ca-certificates \
      coreutils \
      curl \
      diffutils \
      findutils \
      gawk \
      gcc \
      git \
      grep \
      gzip \
      libc6-dev \
      make \
      patch \
      pkg-config \
      python3 \
      sed \
      tar \
      unzip \
      xz-utils \
    && rm -rf /var/lib/apt/lists/*

# Install Bazelisk (SHA-256 verified) and pre-warm Bazel binary for offline runtime use
RUN curl -fsSL -o /usr/local/bin/bazel \
      "https://github.com/bazelbuild/bazelisk/releases/download/${BAZELISK_VERSION}/bazelisk-linux-amd64" \
    && echo "${BAZELISK_SHA256}  /usr/local/bin/bazel" | sha256sum --check --strict - \
    && chmod 0755 /usr/local/bin/bazel \
    && mkdir -p "${BAZELISK_HOME}" \
    && bazel --version

# Install rustup (SHA-256 verified) and pinned Rust nightly + musl target
RUN curl -fsSL -o /tmp/rustup-init \
      "https://static.rust-lang.org/rustup/archive/${RUSTUP_VERSION}/x86_64-unknown-linux-gnu/rustup-init" \
    && echo "${RUSTUP_SHA256}  /tmp/rustup-init" | sha256sum --check --strict - \
    && chmod +x /tmp/rustup-init \
    && /tmp/rustup-init -y --no-modify-path --profile minimal \
         --default-toolchain "${RUST_TOOLCHAIN}" \
         --target x86_64-unknown-linux-musl \
    && rm -f /tmp/rustup-init \
    && rustc --version \
    && cargo --version

# Fetch exact pinned commit from anthropics/rattle
WORKDIR /opt/rattle-src
RUN git init . \
    && git remote add origin "${RATTLE_REPO}" \
    && git fetch --depth 1 origin "${RATTLE_SHA}" \
    && git checkout --detach FETCH_HEAD \
    && test "$(git rev-parse HEAD)" = "${RATTLE_SHA}"

# Install concurrency slot limiter for 16 GiB RAM hosts via bootstrap's $RUN_UNDER hook
RUN cat <<'EOF' > /usr/local/bin/rattle-slot-limit
#!/usr/bin/env bash
set -euo pipefail
slots="${BOOTSTRAP_SLOTS:-2}"
mkdir -p /tmp/rattle-slots
while true; do
  for ((i = 0; i < slots; i++)); do
    exec {fd}>"/tmp/rattle-slots/slot-${i}.lock"
    if flock -n "$fd"; then
      rc=0
      "$@" || rc=$?
      flock -u "$fd" || true
      eval "exec ${fd}>&-"
      exit "$rc"
    fi
    eval "exec ${fd}>&-"
  done
  sleep 0.25
done
EOF
RUN chmod 0755 /usr/local/bin/rattle-slot-limit

ARG CARGO_JOBS=0
ARG BOOTSTRAP_SLOTS=0

# Build antt (fast kernel) and antt-core (proved kernel for release rechecks)
RUN mem_kib=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo) \
    && jobs="${CARGO_JOBS}" \
    && if [ "${jobs}" = "0" ]; then \
         if [ "${mem_kib}" -lt 20971520 ]; then jobs=2; else jobs=$(nproc); fi; \
       fi \
    && echo "Building antt with CARGO_BUILD_JOBS=${jobs} (MemTotal=${mem_kib} KiB)" \
    && cd /opt/rattle-src/antt \
    && CARGO_BUILD_JOBS="${jobs}" cargo build --release -p antt -p antt-core \
    && install -m 0755 target/release/antt /usr/local/bin/antt \
    && install -m 0755 target/release/antt-core /usr/local/bin/antt-core

# Bootstrap Rattle compiler (verifies stage4 == stage5 byte-for-byte; auto-throttled on <=24 GiB RAM)
RUN mem_kib=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo) \
    && slots="${BOOTSTRAP_SLOTS}" \
    && cjobs="${CARGO_JOBS}" \
    && if [ "${slots}" = "0" ]; then \
         if [ "${mem_kib}" -lt 12582912 ]; then slots=1; \
         elif [ "${mem_kib}" -lt 25165824 ]; then slots=2; \
         else slots=$(nproc); fi; \
       fi \
    && if [ "${cjobs}" = "0" ]; then \
         if [ "${mem_kib}" -lt 20971520 ]; then cjobs=2; else cjobs=$(nproc); fi; \
       fi \
    && echo "Running bootstrap.sh with BOOTSTRAP_SLOTS=${slots}, CARGO_BUILD_JOBS=${cjobs} (MemTotal=${mem_kib} KiB)" \
    && cd /opt/rattle-src/rattle \
    && BOOTSTRAP_SLOTS="${slots}" CARGO_BUILD_JOBS="${cjobs}" JOBS="${slots}" RUN_UNDER=/usr/local/bin/rattle-slot-limit ./bootstrap.sh \
    && sha256sum build/rattle | awk '{print $1}' > /tmp/rattle_bin.sha256 \
    && cat /tmp/rattle_bin.sha256

# Optional: recheck the compiler backend proofs with AnTT alone (requires ~41 GiB RAM with KERNEL=both)
RUN if [ "${RECHECK_BACKEND}" = "true" ]; then \
      cd /opt/rattle-src/rattle \
      && bazel build --define checked=off //compiler/cli/verified \
      && bootstrap/recheck/listing.sh build/listing \
      && bootstrap/recheck/mir.sh build/listing compiler/cli/verified > build/verified.mir \
      && KERNEL=both MIR="$PWD/build/verified.mir" LISTING="$PWD/build/listing" RUN_UNDER= \
         bootstrap/recheck/recheck.sh verified build/verified $(bootstrap/recheck/caches.sh compiler/cli/verified) \
      && bazel shutdown; \
    fi

# Build rattle_format CLI and populate initial Bazel repo cache from upstream root
RUN mkdir -p /opt/rattle/bazel-repo-cache \
    && cd /opt/rattle-src/rattle \
    && bazel --host_jvm_args=-Xmx2g build \
         --repository_cache=/opt/rattle/bazel-repo-cache \
         //tools/format/cli:rattle_format \
    && install -m 0755 bazel-bin/tools/format/cli/rattle_format /usr/local/bin/rattle_format \
    && bazel shutdown

# Assemble slim /opt/rattle workspace preserving relative layout (rattle/, antt/, x86-model/).
# Preserve rattle/antt/{lib,port} symlinks so antt_src.bzl resolves /opt/rattle/antt,
# and dereference (-L) source symlinks pointing into third_party/ subtrees.
RUN mkdir -p /opt/rattle/rattle/build/checked /opt/rattle/antt /opt/rattle/x86-model \
    && cp -a \
         /opt/rattle-src/rattle/MODULE.bazel \
         /opt/rattle-src/rattle/MODULE.bazel.lock \
         /opt/rattle-src/rattle/BUILD.bazel \
         /opt/rattle-src/rattle/REPO.bazel \
         /opt/rattle-src/rattle/.bazelversion \
         /opt/rattle-src/rattle/.bazelrc \
         /opt/rattle-src/rattle/LICENSE \
         /opt/rattle-src/rattle/NOTICE \
         /opt/rattle-src/rattle/antt \
         /opt/rattle/rattle/ \
    && cp -aL \
         /opt/rattle-src/rattle/bazel \
         /opt/rattle-src/rattle/library \
         /opt/rattle-src/rattle/logic \
         /opt/rattle-src/rattle/compiler \
         /opt/rattle/rattle/ \
    && install -m 0755 /opt/rattle-src/rattle/build/rattle /opt/rattle/rattle/build/rattle \
    && cp -a \
         /opt/rattle-src/antt/Cargo.toml \
         /opt/rattle-src/antt/Cargo.lock \
         /opt/rattle-src/antt/LICENSE \
         /opt/rattle-src/antt/NOTICE.md \
         /opt/rattle/antt/ \
    && cp -aL \
         /opt/rattle-src/antt/crates \
         /opt/rattle-src/antt/kernels \
         /opt/rattle-src/antt/lib \
         /opt/rattle-src/antt/port \
         /opt/rattle/antt/ \
    && mkdir -p /opt/rattle/x86-model/x86 /opt/rattle/x86-model/x86-user \
    && cp -aL /opt/rattle-src/x86-model/x86/antt /opt/rattle/x86-model/x86/antt \
    && cp -aL /opt/rattle-src/x86-model/x86-user/antt /opt/rattle/x86-model/x86-user/antt \
    && test -z "$(find /opt/rattle -xtype l)"

ARG BAZEL_RAM_MB=0

# Record pre-checked proofs for logic & standard library crates (--define checked=record)
# directly inside the slim /opt/rattle/rattle workspace so hashes match runtime 1:1.
# On ~13-16 GiB hosts, raise Bazel's local_resources=memory floor to 14000 MB and cap CPU to 2
# so library/core theorem (which reserves ~10.7 GB in proofs.bzl) can schedule cleanly.
RUN mem_mb=$(awk '/^MemTotal:/ {print int($2/1024)}' /proc/meminfo) \
    && ram_arg="" \
    && if [ "${BAZEL_RAM_MB}" != "0" ]; then \
         ram_arg="--local_resources=memory=${BAZEL_RAM_MB} --local_resources=cpu=2"; \
       elif [ "${mem_mb}" -lt 20480 ]; then \
         sched_mb=$(( mem_mb > 14000 ? mem_mb : 14000 )); \
         ram_arg="--local_resources=memory=${sched_mb} --local_resources=cpu=2"; \
       fi \
    && cd /opt/rattle/rattle \
    && bazel --host_jvm_args=-Xmx2g build \
         ${ram_arg} \
         --repository_cache=/opt/rattle/bazel-repo-cache \
         --define checked=record \
         //bazel:checked_linux_logic \
         //library/core:all \
         //library/os:all \
         //library/access:all \
         //library/heap:all \
         //library/global:all \
         //library/alloc:all \
         //library/std:all \
         //library/arena:all \
         //library/bump:all \
    && find -L bazel-bin -type f -name '*.tar' -path '*.record/*' \
         -exec cp -t /opt/rattle/rattle/build/checked {} + \
    && ls -1 /opt/rattle/rattle/build/checked/*.tar | wc -l > /tmp/checked_count \
    && test "$(cat /tmp/checked_count)" -gt 0 \
    && bazel clean --expunge \
    && bazel shutdown

# Warm repository cache + local BCR mirror for external consumer projects (outside MODULE.bazel + tests)
# and validate that the slim /opt/rattle layout works end-to-end with --define checked=take.
COPY docker/smoke/project /tmp/smoke-project
RUN cd /tmp/smoke-project \
    && bazel test \
         --repository_cache=/opt/rattle/bazel-repo-cache \
         --define checked=take \
         //...

RUN python3 - <<'EOF'
import concurrent.futures, hashlib, json, pathlib, urllib.request

urls = {}
for lock in (
    pathlib.Path("/opt/rattle/rattle/MODULE.bazel.lock"),
    pathlib.Path("/tmp/smoke-project/MODULE.bazel.lock"),
):
    if lock.is_file():
        rfh = json.loads(lock.read_text(encoding="utf-8")).get("registryFileHashes", {})
        for url, sha in rfh.items():
            if url.startswith("https://bcr.bazel.build/") and isinstance(sha, str):
                urls[url] = sha

reg_root = pathlib.Path("/opt/rattle/bazel-registry")
def fetch(item):
    url, expected = item
    rel = url.removeprefix("https://bcr.bazel.build/")
    dest = reg_root / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=30) as resp:
        data = resp.read()
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected:
        raise RuntimeError(f"SHA256 mismatch for {url}: expected {expected}, got {actual}")
    dest.write_bytes(data)

with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
    list(pool.map(fetch, urls.items()))
print(f"Mirrored {len(urls)} BCR registry files into {reg_root}")
EOF

RUN cd /tmp/smoke-project \
    && bazel clean --expunge \
    && bazel shutdown \
    && rm -rf /tmp/smoke-project /root/.cache/bazel

# Write build metadata for rattle-ci doctor & provenance checks
RUN KIT_VERSION="${KIT_VERSION}" \
    RATTLE_REPO="${RATTLE_REPO}" \
    RATTLE_SHA="${RATTLE_SHA}" \
    BAZEL_VERSION="${BAZEL_VERSION}" \
    RUST_TOOLCHAIN="${RUST_TOOLCHAIN}" \
    python3 - <<'EOF'
import datetime, json, os, pathlib
meta = {
    "kit_version": os.environ["KIT_VERSION"],
    "rattle_repo": os.environ["RATTLE_REPO"],
    "rattle_sha": os.environ["RATTLE_SHA"],
    "rattle_bin_sha256": pathlib.Path("/tmp/rattle_bin.sha256").read_text().strip(),
    "bazel_version": os.environ["BAZEL_VERSION"],
    "rust_toolchain": os.environ["RUST_TOOLCHAIN"],
    "checked_archives_count": int(pathlib.Path("/tmp/checked_count").read_text().strip()),
    "built_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
}
pathlib.Path("/opt/rattle/metadata.json").write_text(json.dumps(meta, indent=2) + "\n")
EOF

# ==============================================================================
# Stage 2: runtime — slim Ubuntu 24.04 x86-64 image with Bazel, Rattle, AnTT,
# pre-checked proofs, offline repository cache, and rattle-ci CLI.
# ==============================================================================
FROM --platform=linux/amd64 ${BASE_IMAGE} AS runtime

ARG KIT_VERSION=0.1.0
ARG RATTLE_SHA=3237c1496bb7566637d2bacf51c67d8c984d4e56
ARG BAZEL_VERSION=9.3.1

ENV DEBIAN_FRONTEND=noninteractive \
    TZ=UTC \
    LC_ALL=C.UTF-8 \
    LANG=C.UTF-8 \
    BAZELISK_HOME=/opt/bazelisk-home \
    USE_BAZEL_VERSION=${BAZEL_VERSION} \
    RATTLE_HOME=/opt/rattle/rattle \
    X86_MODEL=/opt/rattle/x86-model \
    RATTLE_METADATA=/opt/rattle/metadata.json \
    PATH="/opt/rattle/rattle/build:/usr/local/bin:${PATH}"

RUN apt-get update && apt-get install -y --no-install-recommends \
      bash \
      binutils \
      ca-certificates \
      coreutils \
      diffutils \
      findutils \
      gawk \
      gcc \
      git \
      grep \
      gzip \
      libc6-dev \
      patch \
      python3 \
      sed \
      tar \
      unzip \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /usr/local/bin/bazel /usr/local/bin/bazel
COPY --from=builder /usr/local/bin/antt /usr/local/bin/antt
COPY --from=builder /usr/local/bin/antt-core /usr/local/bin/antt-core
COPY --from=builder /usr/local/bin/rattle_format /usr/local/bin/rattle_format
COPY --from=builder /opt/bazelisk-home /opt/bazelisk-home
COPY --from=builder /opt/rattle /opt/rattle

# Enable offline Bazel Central Registry mirror + repository cache and strict sandbox defaults
RUN printf '%s\n' \
      'common --registry=file:///opt/rattle/bazel-registry' \
      'common --registry=https://bcr.bazel.build' \
      'common --repository_cache=/opt/rattle/bazel-repo-cache' \
      'build --incompatible_strict_action_env' \
      'build --sandbox_default_allow_network=false' \
      'test --test_output=errors' \
      > /etc/bazel.bazelrc

# Install rattle-ci CLI (stdlib-only Python 3.12 package)
COPY cli/rattle_ci /opt/rattle-ci/rattle_ci
RUN printf '%s\n' \
      '#!/bin/sh' \
      'export PYTHONPATH="/opt/rattle-ci${PYTHONPATH:+:$PYTHONPATH}"' \
      'exec python3 -m rattle_ci "$@"' \
      > /usr/local/bin/rattle-ci \
    && chmod 0755 /usr/local/bin/rattle-ci \
    && mkdir -p /workspace \
    && chmod 1777 /workspace \
    && chmod -R a+rX /opt/rattle /opt/bazelisk-home /opt/rattle-ci

LABEL org.opencontainers.image.title="rattle-toolchain" \
      org.opencontainers.image.description="Pre-bootstrapped Rattle compiler, AnTT proof checkers, Bazel offline cache, and rattle-ci CLI" \
      org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.version="${KIT_VERSION}" \
      org.opencontainers.image.revision="${RATTLE_SHA}" \
      io.rattle-ci.rattle-sha="${RATTLE_SHA}" \
      io.rattle-ci.bazel-version="${BAZEL_VERSION}"

CMD ["rattle-ci", "--help"]
