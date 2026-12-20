# Локальный и self-hosted билдер (`rattle-builder`)

Инструкция для сборки образа `rattle-toolchain` на локальном ПК (Windows 10/11 + WSL2/Docker Desktop, `i7-4790`, 16 GiB RAM, AVX2) или на любом Linux-сервере с AVX2.

## 1. Подготовка Windows-ПК (обязательно до запуска!)

На диске `C:` свободно ~5 GB, а на `D:` — >400 GB, поэтому виртуальные диски Docker Desktop и своп WSL2 нужно разместить на `D:`.

1. **Перенесите хранилище Docker Desktop на `D:\Docker`:**
   - Откройте **Docker Desktop → Settings → Resources → Advanced → Disk image location**, укажите `D:\Docker\wsl` и нажмите **Apply & Restart**.
   - Если настраиваете вручную через `%APPDATA%\Docker\settings-store.json` (при остановленном Docker Desktop), важно указать **`"CustomWslDistroDir": "D:\\Docker\\wsl"`** (а не только `"DataFolder"`), перенести `disk\docker_data.vhdx` в `D:\Docker\wsl\disk\docker_data.vhdx` и затем запустить Docker Desktop.
2. **Увеличьте лимит памяти WSL2 и вынесите своп на `D:`:**
   - Скопируйте [wslconfig.example](wslconfig.example) в `%UserProfile%\.wslconfig` (`memory=13GB`, `swap=24GB`, `swapFile=D:\\wsl-swap.vhdx`).
   - Выполните в PowerShell: `wsl --shutdown`, затем заново запустите Docker Desktop.
3. **Запустите preflight-проверку внутри WSL2:**
   ```bash
   PYTHONPATH=cli python3 -m rattle_ci doctor --skip-toolchain --min-ram-gib 11.5 --min-disk-gb 80
   ```

> Внутри `docker/toolchain.Dockerfile` при `MemTotal < 24 GiB` автоматически включается троттлинг параллельности (`CARGO_BUILD_JOBS=2`, `BOOTSTRAP_SLOTS=2` через `$RUN_UNDER` в `bootstrap/steps.sh`, `Bazel --local_resources=cpu=2`), чтобы укладываться в 13 GiB RAM без жёсткого свопинга по HDD. Ожидаемое время полной первой сборки на 4 ядрах — дольше, чем на 12 ядрах (ориентируйтесь на запуск на ночь).

## 2. Вариант А: Сборка через GitHub Actions (`toolchain-image.yml`) — рекомендуется

Так образ сразу пройдёт smoke-тесты, SBOM, Trivy, `cosign sign` и авто-PR в `versions.lock`.

**На Windows с Docker Desktop (без установки отдельного Ubuntu WSL):**
```powershell
# 1. Запустите сборку в GitHub Actions (или она уже ждёт после push в main)
gh workflow run toolchain-image.yml -R Ace4rr/rattle-CI-CD-Kit

# 2. Поднимите одноразовый контейнер-раннер на 1 задачу
powershell -ExecutionPolicy Bypass -File infra/self-hosted/run-runner-docker.ps1
```

**На Linux или в Ubuntu WSL2:**
```bash
gh workflow run toolchain-image.yml -R Ace4rr/rattle-CI-CD-Kit
bash infra/self-hosted/run-ephemeral-runner.sh Ace4rr/rattle-CI-CD-Kit
```

## 3. Вариант Б: Прямая локальная сборка без раннера

```bash
# Только собрать и прогнать offline smoke-тесты:
bash infra/self-hosted/build-local.sh

# Или собрать, прогнать тесты и запушить в GHCR:
echo "$GITHUB_TOKEN" | docker login ghcr.io -u Ace4rr --password-stdin
bash infra/self-hosted/build-local.sh --push --owner Ace4rr
```

## 4. Если решите проверять Proxmox / Mac mini

Перед настройкой ноды обязательно проверьте поддержку **AVX2** (на старых Intel Ivy Bridge 2012 года AVX2 нет, бинари Rattle упадут с `SIGILL`; в Proxmox для VM должен быть выставлен CPU type `host`):

```bash
grep -m1 -o avx2 /proc/cpuinfo || echo "NO AVX2"
```
