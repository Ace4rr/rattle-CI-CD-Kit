# Ephemeral GCP Spot Builder (`rattle-builder`)

Запускает одноразовую Spot VM в Google Cloud (`e2-standard-16`: 16 vCPU, 64 GiB RAM) с GitHub Just-In-Time (JIT) раннером с метками `self-hosted, linux, x64, rattle-builder`.

## Как укладывается в бюджет \$10 (Google AI Pro)

- Полная сборка `bootstrap.sh` + прогрев образа занимает **4–6 ч** (~**\$1** на Spot в `us-central1`).
- Флаги `--provisioning-model=SPOT --max-run-duration=7h --instance-termination-action=DELETE` гарантируют жёсткое удаление VM даже при зависании.
- По завершении одной job раннер сам вызывает удаление инстанса и `poweroff`.
- Образ публикуется в **GHCR**, чтобы не платить за egress из Artifact Registry.

## Перед первым запуском (в GCP Console / CLI)

1. Включите **Billing → Budgets & alerts** на лимит **\$10**.
2. Включите Compute Engine API в проекте (`gcloud services enable compute.googleapis.com`).
3. Убедитесь, что есть квота на `e2-standard-16` (16 vCPU; у нового free-trial может быть лимит 8 vCPU — тогда используйте `MACHINE_TYPE=e2-standard-8`, `32 GiB RAM`, без `recheck_backend`, сборка займёт больше времени и `MAX_RUN_DURATION=12h`).

## Запуск сборки (с локальной машины или WSL/Git Bash)

```bash
# 1. Поставьте сборку в очередь GitHub Actions (будет ждать раннер rattle-builder)
gh workflow run toolchain-image.yml -R <owner>/<repo>

# 2. Поднимите эфемерный Spot-раннер на 1 job
bash infra/gcp/run-spot-builder.sh <owner>/<repo> <gcp-project-id> us-central1-a
```

После завершения workflow проверьте, что VM удалилась:

```bash
gcloud compute instances list --project=<gcp-project-id>
```
