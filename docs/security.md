# Security & Hardening Guide

## Threat Model Alignment (`anthropics/rattle`)

Rattle verifies MIR-to-executable semantics under the assumption that:
1. All specifications (`specs/`, `lemmas/`) and axioms (`*.verdict.axioms`) are human-reviewed.
2. AnTT and Bazel caches come only from trusted executions (stale or poisoned caches can pass invalid proofs).
3. Unproved builds (`--unproved`) carry zero safety or correctness guarantees.
4. Programs may still abort on stack/heap exhaustion (`smoke` runtime execution is mandatory).

## Enforced Guardrails

- **No `pull_request_target`:** `rattle-verify.yml` explicitly fails in `preflight` if `GITHUB_EVENT_NAME == pull_request_target`.
- **Cache Isolation:**
  - PRs (including forks) restore cache via `actions/cache/restore` only and set `--remote_upload_local_results=false`.
  - Only trusted `push` to `main` writes to the Bazel disk/remote cache.
  - `S7 release-check` invokes `bazel clean --expunge`, allocates an empty `ANTT_CACHE_DIR`, passes `--define=checked=off --noremote_accept_cached`, and rechecks `critical_theorems` with `antt-core` (proved kernel).
- **Network Sandbox for Tests:** `S4` runs `bazel test` inside `docker run --network none` in addition to Bazel's `--sandbox_default_allow_network=false`.
- **Pinned Dependencies:** All GitHub Actions are pinned by 40-char commit SHA; Bazelisk, rustup, and `actions-runner` downloads are SHA-256 verified; base and toolchain OCI images are pinned by `@sha256:` digest and signed with Cosign.
- **Human Review Gates:** Configure GitHub Branch Protection on `main` with:
  - Required status checks: `S0 Preflight (doctor)`, `S1 Lint & Format`, `S3 Proof Verification`, `S4 Sandboxed Tests`, `S5 Trusted-Base Audit`.
  - **Require review from Code Owners** covering `**/specs/**`, `**/lemmas/**`, `rattle/axioms.baseline`, and `.rattle-ci.toml`.
