# Copyright 2026 Rattle CI/CD Kit Authors
# SPDX-License-Identifier: Apache-2.0

<#
.SYNOPSIS
Runs a single-use ephemeral GitHub Actions self-hosted runner (`rattle-builder`)
inside Docker Desktop on Windows (no Ubuntu WSL distro installation required).
#>

param(
    [string]$Repo = "Ace4rr/rattle-CI-CD-Kit"
)

$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$dockerfile = Join-Path $scriptDir "runner.Dockerfile"

Write-Host "==> Checking Docker Desktop daemon..."
docker info | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "Docker Desktop is not running. Start Docker Desktop first (with Disk image location set to D:\Docker)."
}

Write-Host "==> Checking gh CLI authentication..."
gh auth status | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "gh CLI is not authenticated. Run 'gh auth login'."
}

Write-Host "==> Building local runner image rattle-runner:local..."
docker build --platform linux/amd64 -f $dockerfile -t rattle-runner:local $scriptDir
if ($LASTEXITCODE -ne 0) {
    throw "Failed to build rattle-runner:local"
}

$runnerName = "rattle-builder-win-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
Write-Host "==> Requesting ephemeral JIT config for $Repo ($runnerName)..."
$jitConfig = gh api `
    --method POST `
    -H "Accept: application/vnd.github+json" `
    "/repos/$Repo/actions/runners/generate-jitconfig" `
    -f "name=$runnerName" `
    -F "runner_group_id=1" `
    -f "labels[]=self-hosted" `
    -f "labels[]=linux" `
    -f "labels[]=x64" `
    -f "labels[]=rattle-builder" `
    --jq ".encoded_jit_config"

if (-not $jitConfig) {
    throw "Empty encoded_jit_config returned from GitHub API"
}

Write-Host "==> Starting ephemeral runner container (executes 1 job and exits)..."
docker run --rm --platform linux/amd64 `
    -e "JIT_CONFIG=$jitConfig" `
    -v /var/run/docker.sock:/var/run/docker.sock `
    rattle-runner:local
