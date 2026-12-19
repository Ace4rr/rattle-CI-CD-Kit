# Rattle CI/CD Kit

Набор инструментов и пайплайнов для автоматической сборки, формальной верификации (AnTT + Bazel) и безопасного выпуска проектов на языке [Rattle](https://github.com/anthropics/rattle).

Репозиторий: `https://github.com/Ace4rr/rattle-CI-CD-Kit`

## Статус проекта

Подробный дорожный план: [PLAN.md](PLAN.md).

- **Ф1 (Образ тулчейна):** готовы `versions.lock`, multi-stage `docker/toolchain.Dockerfile`, offline smoke-тесты (`docker/smoke/`), минимальный CLI `rattle-ci doctor`, GitHub workflow `toolchain-image.yml` и набор скриптов `infra/self-hosted/` для сборки на локальном ПК (WSL2 / Docker Desktop, 16 GiB RAM, AVX2). Ожидается первый прогон сборки образа.
- **Ф2–Ф6 (CLI, GitHub Actions, Release gate, адаптеры):** в очереди после Ф1.

## Структура

```
├── PLAN.md                         # Дорожная карта и архитектура пайплайнов (S0–S9)
├── versions.lock                   # Пины RATTLE_SHA, Rust nightly, Bazel, Bazelisk и digest образа
├── docker/
│   ├── toolchain.Dockerfile        # Builder (bootstrap + checked=record) + slim runtime
│   └── smoke/                      # Проверка образа в --network none
├── cli/                            # Платформонезависимый CLI rattle-ci (Python 3.12, только stdlib)
├── .github/workflows/
│   ├── toolchain-image.yml         # Сборка, smoke, SBOM, Trivy, GHCR push, Cosign, lock PR
│   └── self-ci.yml                 # Быстрая проверка CLI и скриптов на ubuntu-latest
└── infra/
    ├── self-hosted/                # Скрипты и гайд сборки на локальном ПК / Linux (основной путь)
    └── gcp/                        # Опциональный архив под эфемерные Spot VM в GCP
```

## Быстрый старт (локальный билдер)

1. Настройка Docker Desktop + WSL2 (перенос диска на `D:` и лимит памяти): см. [infra/self-hosted/README.md](infra/self-hosted/README.md).
2. Запуск локальной проверки CLI:
   ```bash
   python -m unittest discover -s cli/tests -v
   ```
3. Сборка образа тулчейна через одноразовый раннер или локально: см. [infra/self-hosted/README.md](infra/self-hosted/README.md).
