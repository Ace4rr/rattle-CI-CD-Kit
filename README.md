# Rattle CI/CD Kit

![Rattle CI/CD Kit](docs/assets/social-preview.png)

[![Self CI](https://img.shields.io/github/actions/workflow/status/Ace4rr/rattle-CI-CD-Kit/self-ci.yml?branch=main&style=for-the-badge&label=Self%20CI)](https://github.com/Ace4rr/rattle-CI-CD-Kit/actions/workflows/self-ci.yml)
[![GitHub Release](https://img.shields.io/github/v/release/Ace4rr/rattle-CI-CD-Kit?include_prereleases&style=for-the-badge)](https://github.com/Ace4rr/rattle-CI-CD-Kit/releases)
[![License](https://img.shields.io/badge/License-Apache--2.0-blue.svg?style=for-the-badge)](LICENSE)

[![GHCR Toolchain](https://img.shields.io/badge/GHCR-rattle--toolchain-2496ED.svg?style=for-the-badge&logo=docker&logoColor=white)](https://github.com/Ace4rr/rattle-CI-CD-Kit/pkgs/container/rattle-toolchain)
[![Bazel](https://img.shields.io/badge/Bazel-9.3.1-43A047.svg?style=for-the-badge&logo=bazel&logoColor=white)](versions.lock)
[![Python CLI](https://img.shields.io/badge/CLI-Python%203.12%20Stdlib-3776AB.svg?style=for-the-badge&logo=python&logoColor=white)](cli/rattle_ci)

_Platform-independent CI/CD toolkit, pinned toolchain container, and formal verification quality gates for [Rattle](https://github.com/anthropics/rattle) projects._

[What Is This?](#what-is-this) · [Quick Start](#quick-start-consumer-repositories) · [Stages (`S0`–`S9`)](#pipeline-stages-s0s9) · [Configuration](#configuration-rattle-citoml) · [Security](#security--trust-boundaries) · [Self-Hosting](#self-hosting--building-rattle-toolchain) · [Troubleshooting](#troubleshooting)

---

## What Is This?

**Rattle CI/CD Kit** is a production-ready continuous integration and release-verification suite for software written in [Rattle](https://github.com/anthropics/rattle) — Anthropic's Rust-like, dependently-typed systems language verified via the **AnTT** proof assistant and **Bazel**.

Bootstrapping the Rattle compiler and verifying formal standard-library proofs from scratch requires hours of compilation, x86-64 AVX2 hardware, >10 GiB memory pools, and strict trust boundaries against stale or poisoned proof caches. **Rattle CI/CD Kit** eliminates that operational overhead by delivering:
- a reproducible, Cosign-signed OCI runtime containing pre-bootstrapped compilers (`rattle`, `antt`, `antt-core`, `rattle_format`), pre-checked proof archives (`--define checked=take`), and an offline Bazel registry mirror;
- a zero-dependency Python 3.12 orchestrator (`rattle-ci`) that enforces formatting, proof checking, `--network none` testing, trusted-base axiom auditing (`*.verdict.axioms`), and clean cacheless release re-verification; and
- drop-in CI/CD workflows and templates for GitHub Actions, GitLab CI, Jenkins, and generic Docker runners.

### Supported Features
 * **Pinned OCI Toolchain (`rattle-toolchain`):** Multi-stage Ubuntu 24.04 x86-64 container pre-bootstrapped with `rattle`, `antt`, `antt-core`, `rattle_format`, Bazel `9.3.1`, pre-checked logic/stdlib proofs (`--define checked=take`), and an offline Bazel Central Registry + repository cache (`--network none`).
 * **Zero-Dependency Orchestrator (`rattle-ci`):** Python 3.12 stdlib-only CLI implementing stages **`S0`–`S7`** (`doctor`, `lint`, `build --unproved`, `verify`, `test`, `audit`, `report`, `release-check`) with structured JSON, Markdown, and SARIF 2.1.0 outputs.
 * **GitHub Actions Reusable Workflows & Composite Action:** Drop-in [`rattle-verify.yml`](.github/workflows/rattle-verify.yml) (`S0`–`S6`), [`rattle-release.yml`](.github/workflows/rattle-release.yml) (`S7`–`S9` with SPDX SBOM, keyless Cosign signing, and provenance attestation), and [`action/action.yml`](action/action.yml) for custom workflows.
 * **Multi-Platform Adapters:** Ready-to-use templates for **GitLab CI**, **Jenkins**, and generic **Docker / POSIX shell** runners ([`templates/`](templates)).
 * **Trusted-Base Guardrails:** Automated diffing of `*.verdict.axioms` against `rattle/axioms.baseline`, `[audit].allowed_axioms` allowlist enforcement, CODEOWNERS checks on `**/specs/**` and `**/lemmas/**`, `.unproved` artifact blocking, and strict PR/cache isolation.

### When Is It Worth Using?
* **Best fit:** Team-developed verified libraries, cryptographic primitives, and systems protocols where PRs must block unproved axioms or weakened specs automatically; multi-repo/multi-CI teams (GitHub Actions, GitLab, Jenkins) avoiding multi-hour `rattle` + `x86-model` bootstrap builds; and regulated releases requiring Cosign-signed containers, SPDX SBOMs, and SARIF reports.
* **Overkill for:** Quick solo throwaway prototypes where local Bazel runs suffice, or non-Rattle/non-Bazel projects (though the ephemeral runner, `audit`, and Cosign/SBOM patterns can be reused as an architectural reference).

---

## Quick Start (Consumer Repositories)

### Recommended: GitHub Actions Reusable Workflows

1. **Prepare your Rattle repository** (see [`examples/hello-verified`](examples/hello-verified) for a complete reference):
   - Pin Bazel in `.bazelversion` (`9.3.1`).
   - Point `MODULE.bazel` to the container's pre-built Rattle workspace:
     ```python
     bazel_dep(name = "rattle")
     local_path_override(
         module_name = "rattle",
         path = "/opt/rattle/rattle",
     )
     ```
   - Add [`.rattle-ci.toml`](examples/hello-verified/.rattle-ci.toml), an initial `rattle/axioms.baseline` (`{"schema_version": 1, "axioms": []}`), and [`.github/CODEOWNERS`](examples/hello-verified/.github/CODEOWNERS) protecting `specs/`, `lemmas/`, `rattle/axioms.baseline`, and `.rattle-ci.toml`.

2. **Add PR & `main` verification** as `.github/workflows/rattle.yml` (copied from [`templates/github/rattle.yml`](templates/github/rattle.yml)):
   ```yaml
   name: Rattle CI

   on:
     pull_request:
     push:
       branches: [main]

   permissions:
     contents: read

   jobs:
     verify:
       uses: Ace4rr/rattle-CI-CD-Kit/.github/workflows/rattle-verify.yml@main
       with:
         # Pin to the immutable @sha256:... digest from versions.lock in production
         image: ghcr.io/ace4rr/rattle-toolchain:latest
       permissions:
         contents: read
         pull-requests: write
         security-events: write
   ```

3. **Add clean release verification** (optional, on version tags) via `.github/workflows/release.yml`:
   ```yaml
   name: Rattle Release

   on:
     push:
       tags: ["v*"]

   permissions:
     contents: read

   jobs:
     release:
       uses: Ace4rr/rattle-CI-CD-Kit/.github/workflows/rattle-release.yml@main
       with:
         image: ghcr.io/ace4rr/rattle-toolchain:latest
         publish_release: true
       permissions:
         contents: write
         id-token: write
         attestations: write
   ```

4. **Enable Branch Protection on `main`** requiring:
   - Status checks: `S0 Preflight (doctor)`, `S1 Lint & Format`, `S3 Proof Verification`, `S4 Sandboxed Tests`, and `S5 Trusted-Base Audit`.
   - **Require review from Code Owners** for specification, lemma, and axiom baseline changes.

### Alternatives

<details>
<summary>Alternatives (Composite Action, GitLab CI, Jenkins, Generic Docker / Local CLI)</summary>

#### GitHub Composite Action (`action/action.yml`)
Run individual stages inside a custom job (either inside a `container:` job or by passing `image:` so the action invokes `docker run`):

```yaml
steps:
  - uses: actions/checkout@v4
  - name: Preflight
    uses: Ace4rr/rattle-CI-CD-Kit/action@main
    with:
      stage: doctor
      image: ghcr.io/ace4rr/rattle-toolchain:latest
  - name: Verify proofs
    uses: Ace4rr/rattle-CI-CD-Kit/action@main
    with:
      stage: verify
      image: ghcr.io/ace4rr/rattle-toolchain:latest
```

#### GitLab CI
Copy [`templates/gitlab/.gitlab-ci.yml`](templates/gitlab/.gitlab-ci.yml) into `.gitlab-ci.yml` on Linux `x86_64` AVX2 Docker runners. Feature branches automatically enforce `RATTLE_CACHE_READ_ONLY=1` on `verify`, and tagged pipelines trigger `s7_release_check`.

#### Jenkins
Copy [`templates/jenkins/Jenkinsfile`](templates/jenkins/Jenkinsfile) to use declarative parallel stages (`S1 Lint` + `S2 Unproved`, `S4 Tests` + `S5 Audit`) inside the `rattle-toolchain` container on a `linux-x86_64-avx2` Docker agent.

#### Generic Docker / Local POSIX Shell
Use [`templates/generic/rattle-ci.sh`](templates/generic/rattle-ci.sh) on any Linux/WSL2 host with Docker:

```bash
# Run full S0..S6 local pipeline (S2 is non-blocking; S4 runs with --network none)
RATTLE_IMAGE=ghcr.io/ace4rr/rattle-toolchain:latest ./templates/generic/rattle-ci.sh all

# Run a single stage (e.g. S7 clean release gate without caches)
./templates/generic/rattle-ci.sh release-check
```

</details>

---

## Pipeline Stages (`S0`–`S9`)

| Stage | CLI / Workflow Step | Purpose | Gate? |
|---|---|---|---|
| **S0** | `rattle-ci doctor --json` | Verify Linux x86-64 + AVX2, visible RAM/disk, binaries, `/opt/rattle` layout & pinned `RATTLE_SHA` | Yes |
| **S1** | `rattle-ci lint` | Byte-diff formatting check via `rattle_format` (`.rt`) and `antt fmt --check` (`.antt`) | Yes |
| **S2** | `rattle-ci build --unproved` | Fast feedback compilation on PRs without proof checking; writes `.rattle-ci/unproved.marker` | No |
| **S3** | `rattle-ci verify` | Run `bazel build --define checked=take` with BEP JSON diagnostics and verdict extraction | Yes |
| **S4** | `rattle-ci test` | Execute `bazel test` inside `docker run --network none` (`--sandbox_default_allow_network=false`) | Yes |
| **S5** | `rattle-ci audit` | Diff `*.verdict.axioms` vs `axioms.baseline`, check `allowed_axioms`, `review_paths`, and banned `.unproved` files | Yes |
| **S6** | `rattle-ci report` | Generate `.rattle-ci/report/summary.md`, `report.json`, and `results.sarif` (SARIF 2.1.0) | Report |
| **S7** | `rattle-ci release-check` | `bazel clean --expunge`, empty `ANTT_CACHE_DIR`, `--checked-mode off --no-cache`, `antt-core` theorem rechecks & smoke binaries | Release |
| **S8** | `rattle-release.yml` | Bundle binaries + verdicts + `SHA256SUMS`, generate SPDX SBOM, keyless Cosign sign & GitHub build provenance attestation | Release |
| **S9** | `deploy_command` hook | Optional consumer deployment step executed after S8 verification | Release |

---

## Configuration (`.rattle-ci.toml`)

Schema implemented in [`cli/rattle_ci/config.py`](cli/rattle_ci/config.py) using Python 3.12 stdlib `tomllib`. If omitted, sensible defaults apply; passing `-c <path>` to a missing file exits with code `2`.

| Section & Key | Default | Description |
|---|---|---|
| `[project].targets` | `["//..."]` | Bazel targets built and proved by `verify` / `test` / `release-check` |
| `[project].unproved_targets` | `[]` (falls back to `targets`) | Targets compiled during fast non-blocking `S2 build --unproved` |
| `[project].entry` | `""` | Optional entry target metadata |
| `[project].checked_mode` | `"take"` | Bazel `--define checked=...` mode (`"take"` or `"off"`) |
| `[project].lint_paths` | `[]` | Specific directories/files scanned by `lint` (empty = repository discovery) |
| `[project].state_dir` | `".rattle-ci"` | Output directory for stage JSONs, logs, BEP files, and reports |
| `[audit].axioms_baseline` | `"rattle/axioms.baseline"` | Committed JSON baseline of approved `*.verdict.axioms` entries |
| `[audit].allowed_axioms` | `[]` | Wildcard/pattern allowlist for permitted logic or FFI axioms |
| `[audit].review_paths` | `["**/specs/**", "**/lemmas/**"]` | Globs requiring `RATTLE_CODEOWNERS_APPROVED=1` when `--enforce-review` is set |
| `[audit].require_review_approval` | `true` | Controls review-path enforcement in `audit` |
| `[audit].banned_artifacts` | `["*.unproved", ".rattle-ci/unproved.marker"]` | Forbidden markers causing `S5 audit` and `S7 release-check` to fail |
| `[release].critical_theorems` | `[]` | AnTT theorem targets independently rechecked with `antt-core` in `S7` |
| `[release].antt_dirs` | `[]` | Additional AnTT source/proof directories checked during `S7` |
| `[release].smoke` | `[]` | Post-build runtime smoke commands executed inside `S7 release-check` |
| `[release].binary_paths` | `[]` | Release artifact paths staged/validated alongside smoke runs |
| `[cache].remote` | `""` | Optional Bazel `--remote_cache` URL (read-only enforced on PRs) |
| `[cache].disk` | `""` | Optional `--disk_cache` directory (e.g. `/tmp/rattle-bazel-disk-cache`) |

---

## Workflow & CLI Reference

### Reusable Workflow Inputs

<details>
<summary><code>rattle-verify.yml</code> &amp; <code>rattle-release.yml</code> inputs</summary>

#### [`rattle-verify.yml`](.github/workflows/rattle-verify.yml) (`S0`–`S6`)

| Input | Default | Description |
|---|---|---|
| `image` | _required_ | Pinned toolchain image (`ghcr.io/<org>/rattle-toolchain@sha256:...`) |
| `config` | `".rattle-ci.toml"` | Path to `.rattle-ci.toml` |
| `runner` | `"ubuntu-latest"` | Linux x86-64 AVX2 runner label (`>=16 GiB RAM` recommended) |
| `upload_sarif` | `true` | Upload `.rattle-ci/report/results.sarif` to GitHub Code Scanning (`continue-on-error: true`) |
| `comment_pr` | `true` | Post or update a sticky summary comment (`<!-- rattle-ci-report -->`) on same-repo PRs |
| `enforce_review` | `false` | Pass `--enforce-review` to `rattle-ci audit` |

#### [`rattle-release.yml`](.github/workflows/rattle-release.yml) (`S7`–`S9`)

| Input | Default | Description |
|---|---|---|
| `image` | _required_ | Pinned toolchain image (`ghcr.io/<org>/rattle-toolchain@sha256:...`) |
| `config` | `".rattle-ci.toml"` | Path to `.rattle-ci.toml` |
| `runner` | `"ubuntu-latest"` | Trusted Linux x86-64 AVX2 runner label |
| `publish_release` | `true` | Attach `release-dist/**` to a GitHub Release on `refs/tags/*` |
| `deploy_command` | `""` | Optional shell command executed in `S9` after attestation & signing |

</details>

### Composite Action & CLI Contract

* **`action/action.yml` inputs:** `stage` (`doctor`, `lint`, `build-unproved`, `verify`, `test`, `audit`, `report`, `release-check`), `config` (`.rattle-ci.toml`), `image` (optional OCI image for `docker run`), `extra_args`, `working_directory` (`.`). Exposes output `exit_code`.
* **`rattle-ci` exit codes:**

| Code | Meaning | Pipeline Action |
|---|---|---|
| `0` | Stage passed | Proceed |
| `1` | Quality gate failed (proof failure, unformatted code, new axiom, unproved marker) | Block merge/release (except non-gate `S2`) |
| `2` | Environment, configuration, or CLI usage error | Fail fast |
| `3` | Unexpected internal error | Fail fast |

---

## Security & Trust Boundaries

> **Threat model alignment.** Rattle proves MIR-to-executable semantics only when specifications/axioms are human-reviewed and Bazel/AnTT caches remain unpoisoned. Unproved builds (`--unproved`) carry zero guarantees.

- **Fork PR isolation:** `S0 preflight` hard-fails on `pull_request_target` (exit `2`). External PRs never receive write credentials or cache upload access.
- **Cache poisoning prevention:** PR jobs use `actions/cache/restore` only with `RATTLE_CACHE_READ_ONLY=1` (`--remote_upload_local_results=false`); only `main` pushes update shared caches.
- **Zero-network test execution:** `S4` wraps `bazel test` in `docker run --network none` on top of Bazel's `--sandbox_default_allow_network=false`, backed by the container's `/opt/rattle/bazel-registry` and `/opt/rattle/bazel-repo-cache`.
- **Clean release verification:** `S7 release-check` runs `bazel clean --expunge`, clears `ANTT_CACHE_DIR`, disables checked/remote caches (`--checked-mode off --no-cache`), rechecks critical theorems with the formally verified `antt-core` kernel, and executes runtime smoke tests.
- **Supply-chain pinning:** All third-party GitHub Actions are pinned to 40-character commit SHAs; Rustup, Bazelisk, and `actions/runner` downloads are SHA-256 verified in [`versions.lock`](versions.lock) and [`runner.Dockerfile`](infra/self-hosted/runner.Dockerfile).

---

## Self-Hosting & Building `rattle-toolchain`

Because bootstrapping `anthropics/rattle` (`stage0`..`stage5`) plus pre-checking `--define checked=record` takes multi-hour compilation and >14 GB disk, [`toolchain-image.yml`](.github/workflows/toolchain-image.yml) targets a `[self-hosted, linux, x64, rattle-builder]` runner (`timeout-minutes: 1080`), while [`Self CI`](.github/workflows/self-ci.yml) validates workflows, scripts, YAML SHA pins, and all 24 CLI unit tests on `ubuntu-latest`.

<details>
<summary>Building locally &amp; running the ephemeral builder (Linux / Windows Docker Desktop)</summary>

1. Configure host prerequisites (`x86-64` AVX2 CPU, `>=16 GiB` RAM or `13 GB` RAM + `24 GB` WSL2 swap on a fast/large disk — on Windows set Docker Desktop `CustomWslDistroDir` off `C:` per [`infra/self-hosted/README.md`](infra/self-hosted/README.md)).
2. Optional local prebuild to populate persistent BuildKit cache directly in the host daemon:
   ```bash
   bash infra/self-hosted/build-local.sh
   ```
3. Launch a single-use ephemeral `--jitconfig` runner for GitHub Actions:
   ```powershell
   # Windows PowerShell (Docker Desktop + gh CLI)
   powershell -ExecutionPolicy Bypass -File infra/self-hosted/run-runner-docker.ps1
   ```
   ```bash
   # Linux host / GCP spot VM (see infra/gcp/README.md)
   REPO=Ace4rr/rattle-CI-CD-Kit bash infra/self-hosted/run-ephemeral-runner.sh
   ```
4. Once `Build Toolchain Image` pushes to GHCR and signs with Cosign, merge the automated `open-lock-pr` PR updating `TOOLCHAIN_IMAGE_DIGEST` and `RATTLE_BIN_SHA256` in [`versions.lock`](versions.lock).

</details>

---

## Repository Structure

```text
├── PLAN.md                         # Full implementation roadmap (S0–S9, F0–F7)
├── versions.lock                   # Single source of truth for RATTLE_SHA, Rust, Bazel & digest pins
├── docker/
│   ├── toolchain.Dockerfile        # Multi-stage bootstrap, checked=record cache, BCR mirror & runtime
│   └── smoke/                      # Offline --network none smoke test suite (5 checks)
├── cli/
│   ├── rattle_ci/                  # Stdlib-only Python 3.12 CLI (doctor, lint, build, verify, test, audit, report, release)
│   └── tests/                      # 24 unit tests + axiom fixtures
├── action/action.yml               # Composite GitHub Action for per-stage invocation
├── .github/workflows/
│   ├── toolchain-image.yml         # Self-hosted image build, smoke check, SBOM, Trivy, GHCR push, Cosign, lock PR
│   ├── rattle-verify.yml           # Reusable PR/main verification pipeline (S0–S6)
│   ├── rattle-release.yml          # Reusable clean release gate, SBOM, attestation & deploy (S7–S9)
│   └── self-ci.yml                 # Repo validation (YAML, 40-char SHAs, bash -n, unit tests)
├── templates/                      # Drop-in adapters: GitHub, GitLab CI, Jenkins, generic docker wrapper
├── examples/hello-verified/        # Minimal #![total] Rattle project with verified math library & CODEOWNERS
├── infra/                          # Self-hosted runner containers, WSL2 config, and GCP Spot scripts
└── docs/                           # architecture.md, onboarding.md, security.md, runbook.md
```

---

## Troubleshooting

**`S0 Preflight (doctor)` fails on RAM, disk, or CPU flags**

Rattle proof checking uses AVX2 instructions and large AnTT memory pools (`//library/core:theorem` reserves >10 GB in Bazel). Ensure runners expose `x86_64` + `avx2` with at least `16 GiB` RAM (or `>=11.5 GiB` + `24 GB` swap under Docker/WSL2; pass `--min-ram-gib 11.5` locally if needed) and `>=80 GB` free storage when building the toolchain image.

**`S5 Trusted-Base Audit` blocks a PR with new axioms or spec edits**

Inspect the `S5 Trusted-Base Audit` log and PR summary:
1. Verify whether an unintended `extern` FFI import or classical axiom (`Prim.Axiom.*`) was introduced.
2. If intentional and approved by verification owners, add it to `[audit].allowed_axioms` or regenerate `rattle/axioms.baseline` inside the toolchain container via `rattle-ci audit --update-baseline`, commit the baseline, and obtain CODEOWNERS sign-off.

**Builds hang or fail under `--network none` trying to fetch Bazel modules**

Consumer projects must use Bazel `9.3.1` (matching `.bazelversion`) and consume `/opt/rattle/rattle` via `local_path_override` in `MODULE.bazel`. The container's `/etc/bazel.bazelrc` automatically configures `--registry=file:///opt/rattle/bazel-registry` and `--repository_cache=/opt/rattle/bazel-repo-cache`; adding extra external Bazel dependencies requires pre-warming them in [`toolchain.Dockerfile`](docker/toolchain.Dockerfile).

**GHCR `docker push` fails with `error from registry: denied`**

Ensure the workflow job grants `packages: write`, the container package under **GitHub Packages -> Package settings -> Manage Actions access** grants **Write** to the repository (especially if a repository was deleted and recreated), and check private GitHub Packages free-tier storage limits (`500 MB` private vs unlimited public).

---

## Documentation & Tests

- [`docs/onboarding.md`](docs/onboarding.md) — 15-minute setup checklist for new Rattle repositories.
- [`docs/architecture.md`](docs/architecture.md) — CLI contract, container layout, and `S0`–`S9` stage internals.
- [`docs/security.md`](docs/security.md) — Threat model alignment and CI hardening controls.
- [`docs/runbook.md`](docs/runbook.md) — Upstream `RATTLE_SHA` bumps, axiom incident response, and cache purging.
- [`PLAN.md`](PLAN.md) — Project architecture, risk matrix, and rollout phases.
- Run local CLI validation:
  ```bash
  python3 -m unittest discover -s cli/tests -v
  ```
