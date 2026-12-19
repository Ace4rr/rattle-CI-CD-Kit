# Rattle CI/CD Kit (`v0.1.0-beta.1`)

Набор инструментов и пайплайнов для автоматической сборки, формальной верификации (AnTT + Bazel) и безопасного выпуска проектов на языке [Rattle](https://github.com/anthropics/rattle).

Репозиторий: `https://github.com/Ace4rr/rattle-CI-CD-Kit`

## Статус проекта (Beta-ready)

Подробный план: [PLAN.md](PLAN.md).

- **Ф1 (Образ тулчейна):** готовы `versions.lock`, multi-stage `docker/toolchain.Dockerfile`, offline smoke-тесты (`docker/smoke/`), скрипты билдера `infra/self-hosted/`. *Ожидает запуска первой сборки образа на вашем ПК (Docker Desktop на `D:\`).*
- **Ф2 (CLI `rattle-ci`):** реализованы все стадии `S0–S7` (`doctor`, `lint`, `build --unproved`, `verify`, `test`, `audit`, `report`, `release-check`), поддержка `.rattle-ci.toml`, BEP JSON, SARIF 2.1.0, `antt-core` recheck и юнит-тесты (`cli/tests/`).
- **Ф3 (GitHub Actions):** готовы `action/action.yml`, reusable `rattle-verify.yml` (`S0–S6`), шаблон `templates/github/rattle.yml`.
- **Ф4 (Release & Hardening):** готовы reusable `rattle-release.yml` (`S7–S9`: чистая пересборка без кэшей, `antt-core`, SBOM, `cosign`, provenance attestation, GitHub Release, deploy hook) и `docs/security.md`.
- **Ф5 (Адаптеры):** готовы `templates/generic/rattle-ci.sh`, `templates/gitlab/.gitlab-ci.yml`, `templates/jenkins/Jenkinsfile`.
- **Ф6 (Пример и документация):** добавлены `examples/hello-verified/` и документация (`docs/architecture.md`, `docs/security.md`, `docs/onboarding.md`, `docs/runbook.md`). *Живой пилот на реальных PR пройдёт после публикации образа `rattle-toolchain`.*

## Структура

```text
├── PLAN.md                         # Дорожная карта и архитектура (S0–S9)
├── versions.lock                   # Пины RATTLE_SHA, Rust nightly, Bazel, Bazelisk и digest
├── docker/
│   ├── toolchain.Dockerfile        # Builder (bootstrap + checked=record) + slim runtime
│   └── smoke/                      # Offline проверка образа (--network none)
├── cli/                            # CLI rattle-ci (Python 3.12 stdlib) + тесты
├── action/action.yml               # Composite GitHub Action
├── .github/workflows/
│   ├── toolchain-image.yml         # Сборка образа, SBOM, Trivy, GHCR, Cosign, lock PR
│   ├── rattle-verify.yml           # Reusable PR/main verify (S0–S6)
│   ├── rattle-release.yml          # Reusable release gate & attestation (S7–S9)
│   └── self-ci.yml                 # Самопроверка репозитория кита
├── templates/                      # GitHub, GitLab, Jenkins и generic docker wrapper
├── examples/hello-verified/        # Эталонный верифицируемый проект
├── docs/                           # architecture, security, onboarding, runbook
└── infra/self-hosted/              # Скрипты и гайд сборки на локальном ПК / Linux
```

## Что нужно для запуска бета-сборки

1. Подготовьте Docker Desktop (`Disk image location` → `D:\Docker`) по [infra/self-hosted/README.md](infra/self-hosted/README.md).
2. Запустите одноразовый билдер-раннер:
   ```powershell
   powershell -ExecutionPolicy Bypass -File infra/self-hosted/run-runner-docker.ps1
   ```
3. После сборки образа примите авто-PR в `versions.lock` и обновите digest в [examples/hello-verified](examples/hello-verified) и [templates/github/rattle.yml](templates/github/rattle.yml).
