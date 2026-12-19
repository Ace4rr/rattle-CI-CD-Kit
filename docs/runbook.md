# Operational Runbook

## 1. Updating `RATTLE_SHA` (Upstream Bump)

1. `toolchain-image.yml` runs a weekly check (`check-upstream`) on `ubuntu-latest` and posts a summary if `anthropics/rattle` `main` advanced.
2. Trigger a build with the new SHA:
   ```bash
   gh workflow run toolchain-image.yml -R Ace4rr/rattle-CI-CD-Kit -f rattle_sha=<40-char-sha>
   ```
3. Start your `rattle-builder` runner (`infra/self-hosted/run-runner-docker.ps1` or `run-ephemeral-runner.sh`).
4. Review and merge the automated PR created by `open-lock-pr` updating `versions.lock` with the new `TOOLCHAIN_IMAGE_DIGEST` and `RATTLE_BIN_SHA256`.
5. Update consumer `rattle.yml` workflows to the new `@sha256:...` digest.

## 2. Procedure: New Axiom Detected in PR (`S5 audit` fails)

1. Inspect the `S5 Trusted-Base Audit` log and PR summary to identify whether the axiom is:
   - **Foreign FFI (`axiom foo::bar, of the symbol ...`)**
   - **Logic axiom (`Prim.Axiom.lem`, `Prim.Axiom.ac`, etc.)**
2. Security/verification owner reviews the exact foreign contract or classical axiom usage.
3. If approved:
   - Add the axiom pattern to `[audit].allowed_axioms` in `.rattle-ci.toml` if policy permits it.
   - Run `rattle-ci audit --update-baseline` inside the toolchain container, commit `rattle/axioms.baseline`, and approve via CODEOWNERS.
4. If unintentional: remove the `extern` import or axiom opt-in.

## 3. Incident: Suspected Stale or Poisoned Bazel/AnTT Cache

Per `anthropics/rattle` `THREAT_MODEL.md`, stale AnTT caches can accept invalid proofs.
1. Stop any running verification jobs on `main`.
2. Delete the GitHub Actions cache entries (`gh cache delete --all -R <owner>/<repo>`), and purge any external `--remote_cache` / `--disk_cache`.
3. Run a clean verification with `--checked-mode off --no-cache` or `rattle-ci release-check` to establish a fresh trusted build and seed clean caches from `main`.

## 4. Formatter Notes (`S1 lint`)

`rattle_format` (from upstream `tools/format/cli`) has no `--check` flag and rejects `--` options. `rattle-ci lint` works around this by copying `.rt` files to a temporary directory, formatting the copies, and failing if byte contents differ. To auto-format locally, run `rattle-ci lint --fix`.
