# Architecture

## 1. Core Design Principle

All pipeline logic lives in the Python 3.12 stdlib-only CLI `rattle-ci` (`cli/rattle_ci/`). CI platform integrations (GitHub Actions, GitLab CI, Jenkins, and generic `docker run`) are thin wrappers around `rattle-ci <stage>` executed inside the pinned `rattle-toolchain` OCI container.

### CLI Exit Code Contract

| Code | Meaning | CI Behavior |
|---|---|---|
| `0` | Stage passed | Proceed |
| `1` | Quality gate failed (proofs, tests, formatting, new axioms, unproved artifact) | Block merge/release (except S2) |
| `2` | Environment, configuration, or CLI usage error | Fail fast |
| `3` | Internal unexpected error | Fail fast |

## 2. Container Layout (`rattle-toolchain`)

```text
/opt/rattle/
├── rattle/                    # Pinned anthropics/rattle workspace + build/rattle + build/checked/*.tar
├── antt/                      # Dereferenced lib/, port/, crates/, kernels/ (for @antt_src & symlinks)
├── x86-model/                 # x86/antt and x86-user/antt (SHA-256 verified by model.lock)
├── bazel-repo-cache/          # Pre-warmed external Bazel modules & crates for --network none
└── metadata.json              # KIT_VERSION, RATTLE_SHA, RATTLE_BIN_SHA256, checked count
/opt/bazelisk-home/            # Pre-warmed Bazel 9.3.1 binary
/etc/bazel.bazelrc             # common --repository_cache=/opt/rattle/bazel-repo-cache
/usr/local/bin/
├── bazel, rattle, antt, antt-core, rattle_format, rattle-ci
```

## 3. Pipeline Stages (S0–S9)

- **S0 (`doctor`)**: Host & container preflight (`Linux`, `x86_64`, `avx2`, RAM, free disk, binaries, `/opt/rattle` layout).
- **S1 (`lint`)**: Copies `.rt` files to a temporary directory, runs `rattle_format`, and compares bytes (`rattle_format` lacks `--check`); runs `antt fmt --check` on surface `.antt` files.
- **S2 (`build --unproved`)**: Non-blocking fast compilation feedback; writes `.rattle-ci/unproved.marker`.
- **S3 (`verify`)**: `bazel build --define=checked=take` + BEP JSON (`bep-verify.json`) + diagnostic extraction.
- **S4 (`test`)**: `bazel test --sandbox_default_allow_network=false` inside a `--network none` container.
- **S5 (`audit`)**: Parses `bazel-bin/**/*.verdict.axioms`, diffs against `axioms.baseline`, validates `allowed_axioms`, checks `git diff` against `review_paths`, and bans `.unproved` artifacts.
- **S6 (`report`)**: Generates `.rattle-ci/report/summary.md`, `report.json`, and `results.sarif` (SARIF 2.1.0).
- **S7 (`release-check`)**: `bazel clean --expunge`, fresh `ANTT_CACHE_DIR`, `--checked-mode off --no-cache`, `audit`, `antt-core --show` on `critical_theorems`, and `smoke` execution.
- **S8 / S9**: SPDX SBOM, Cosign keyless signature, GitHub build provenance attestation, GitHub Release upload, and optional deploy hook.
