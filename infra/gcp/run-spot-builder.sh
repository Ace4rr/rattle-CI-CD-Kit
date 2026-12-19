#!/usr/bin/env bash
# Copyright 2026 Rattle CI/CD Kit Authors
# SPDX-License-Identifier: Apache-2.0

# Launches an ephemeral GCP Spot VM (e2-standard-16: 16 vCPU, 64 GiB RAM)
# registered via GitHub Just-In-Time (JIT) runner config as `rattle-builder`.
#
# Safeguards for $10 Google AI Pro GCP credits:
#   - Uses Spot pricing (--provisioning-model=SPOT)
#   - Hard-deletes the instance after MAX_RUN_DURATION (default 7h)
#   - Startup script installs Docker + actions-runner, runs ONE JIT job, and
#     immediately shuts down / deletes the VM on exit.
#
# Prerequisites on caller machine:
#   - gcloud CLI authenticated to your GCP project
#   - gh CLI authenticated with repo admin permission (for generate-jitconfig)

set -euo pipefail

REPO="${1:?Usage: $0 <owner/repo> <gcp-project> [zone]}"
GCP_PROJECT="${2:?Usage: $0 <owner/repo> <gcp-project> [zone]}"
ZONE="${3:-us-central1-a}"

MACHINE_TYPE="${MACHINE_TYPE:-e2-standard-16}"
DISK_SIZE_GB="${DISK_SIZE_GB:-150}"
MAX_RUN_DURATION="${MAX_RUN_DURATION:-7h}"
RUNNER_VERSION="${RUNNER_VERSION:-2.339.1}"
RUNNER_SHA256="${RUNNER_SHA256:-54f810059f43463d2caf9d57fec2fc04fab8f57fd207c6d77be57ff7f07ba11f}"

INSTANCE_NAME="rattle-builder-$(date -u +%Y%m%d-%H%M%S)"

if ! command -v gcloud >/dev/null 2>&1; then
  echo "error: gcloud CLI not found" >&2
  exit 2
fi
if ! command -v gh >/dev/null 2>&1; then
  echo "error: gh CLI not found" >&2
  exit 2
fi

echo "==> Requesting ephemeral GitHub JIT runner config for ${REPO}..."
JIT_CONFIG="$(
  gh api \
    --method POST \
    -H "Accept: application/vnd.github+json" \
    "/repos/${REPO}/actions/runners/generate-jitconfig" \
    -f name="${INSTANCE_NAME}" \
    -F runner_group_id=1 \
    -f 'labels[]=self-hosted' \
    -f 'labels[]=linux' \
    -f 'labels[]=x64' \
    -f 'labels[]=rattle-builder' \
    --jq '.encoded_jit_config'
)"

if [ -z "${JIT_CONFIG}" ]; then
  echo "error: failed to obtain encoded_jit_config from GitHub API" >&2
  exit 1
fi

STARTUP_SCRIPT="$(mktemp)"
trap 'rm -f "${STARTUP_SCRIPT}"' EXIT

cat > "${STARTUP_SCRIPT}" <<EOF
#!/usr/bin/env bash
set -euo pipefail
exec > >(tee -a /var/log/rattle-builder.log) 2>&1

cleanup() {
  echo "==> Cleaning up ephemeral instance ${INSTANCE_NAME}..."
  if token=\$(curl -fsSL -H "Metadata-Flavor: Google" "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token" 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])' 2>/dev/null); then
    curl -fsSL -X DELETE \
      -H "Authorization: Bearer \${token}" \
      "https://compute.googleapis.com/compute/v1/projects/${GCP_PROJECT}/zones/${ZONE}/instances/${INSTANCE_NAME}" || true
  fi
  systemctl poweroff || poweroff -f || true
}
trap cleanup EXIT

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends ca-certificates curl docker.io docker-buildx-plugin git jq python3 sudo tar

systemctl enable --now docker

if ! id -u runner >/dev/null 2>&1; then
  useradd -m -s /bin/bash -G docker runner
fi

mkdir -p /opt/actions-runner
cd /opt/actions-runner
curl -fsSL -o actions-runner.tar.gz \
  "https://github.com/actions/runner/releases/download/v${RUNNER_VERSION}/actions-runner-linux-x64-${RUNNER_VERSION}.tar.gz"
echo "${RUNNER_SHA256}  actions-runner.tar.gz" | sha256sum --check --strict -
tar xzf actions-runner.tar.gz
rm -f actions-runner.tar.gz
./bin/installdependencies.sh
chown -R runner:runner /opt/actions-runner

JIT_B64=\$(curl -fsSL -H "Metadata-Flavor: Google" "http://metadata.google.internal/computeMetadata/v1/instance/attributes/rattle-jit-config")

echo "==> Starting ephemeral GitHub Actions runner (${INSTANCE_NAME})..."
sudo -u runner env JIT_B64="\${JIT_B64}" bash -euo pipefail -c 'cd /opt/actions-runner && exec ./run.sh --jitconfig "\$JIT_B64"'
EOF

echo "==> Creating Spot VM ${INSTANCE_NAME} (${MACHINE_TYPE}, ${DISK_SIZE_GB}GB, max ${MAX_RUN_DURATION}) in ${ZONE}..."
gcloud compute instances create "${INSTANCE_NAME}" \
  --project="${GCP_PROJECT}" \
  --zone="${ZONE}" \
  --machine-type="${MACHINE_TYPE}" \
  --provisioning-model=SPOT \
  --instance-termination-action=DELETE \
  --max-run-duration="${MAX_RUN_DURATION}" \
  --image-family=ubuntu-2404-lts-amd64 \
  --image-project=ubuntu-os-cloud \
  --boot-disk-size="${DISK_SIZE_GB}GB" \
  --boot-disk-type=pd-balanced \
  --scopes=https://www.googleapis.com/auth/compute \
  --metadata="rattle-jit-config=${JIT_CONFIG}" \
  --metadata-from-file="startup-script=${STARTUP_SCRIPT}"

echo "==> Spot VM started. Trigger workflow if not queued yet:"
echo "    gh workflow run toolchain-image.yml -R ${REPO}"
echo "==> VM will self-delete once the job completes or after ${MAX_RUN_DURATION}."
