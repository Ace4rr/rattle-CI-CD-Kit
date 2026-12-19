# Onboarding a Rattle Repository (~15 minutes)

See [examples/hello-verified](../examples/hello-verified) for a complete working reference.

## 1. Bazel & Workspace Files

1. Create `.bazelversion`:
   ```text
   9.3.1
   ```
2. Reference the container's Rattle toolchain in `MODULE.bazel`:
   ```python
   bazel_dep(name = "rattle")
   local_path_override(
       module_name = "rattle",
       path = "/opt/rattle/rattle",
   )
   ```
3. Add `.rattle-ci.toml`:
   ```toml
   [project]
   targets = ["//..."]
   checked_mode = "take"

   [audit]
   axioms_baseline = "rattle/axioms.baseline"
   allowed_axioms = []
   review_paths = ["**/specs/**", "**/lemmas/**"]

   [release]
   critical_theorems = []
   smoke = ["./bazel-bin/your_binary"]
   ```
4. Initialize an empty axiom baseline in `rattle/axioms.baseline` (or generate via `rattle-ci audit --update-baseline` after reviewing):
   ```json
   {
     "schema_version": 1,
     "axioms": []
   }
   ```
5. Copy `.github/CODEOWNERS` from [examples/hello-verified/.github/CODEOWNERS](../examples/hello-verified/.github/CODEOWNERS).

## 2. Enable GitHub Actions

Copy [templates/github/rattle.yml](../templates/github/rattle.yml) to `.github/workflows/rattle.yml` and pin `image` to your signed `ghcr.io/ace4rr/rattle-toolchain@sha256:...` digest.

For releases on tags (`v*`), add a workflow calling `Ace4rr/rattle-CI-CD-Kit/.github/workflows/rattle-release.yml@main` with the same pinned digest.

## 3. Configure Branch Protection

Enable branch protection on `main`:
- Require Pull Requests & Code Owner reviews.
- Require status checks: `S0 Preflight (doctor)`, `S1 Lint & Format`, `S3 Proof Verification`, `S4 Sandboxed Tests`, `S5 Trusted-Base Audit`.
