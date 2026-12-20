# Rattle CI/CD Kit — план проекта

> **Цель:** дать командам, которые пишут на [Rattle](https://github.com/anthropics/rattle), готовый набор для CI/CD: Docker-образ с тулчейном, платформонезависимый CLI `rattle-ci`, переиспользуемые GitHub Actions и quality gate. Merge и релиз блокируются, если доказательства не проходят, появилась новая аксиома или контракт изменён без ревью.

Статус: план v1 от 19.12.2026. Пометка **[Ф0]** = факт ещё не подтверждён, проверяется в фазе 0.

---

## 1. Ограничения upstream и что из них следует для CI

Проверено по README и THREAT_MODEL репозитория `anthropics/rattle` (ветка main, 19.12.2026).

| Факт | Что это значит для CI |
|---|---|
| Research preview, проект не поддерживается и не принимает контрибьюции | Пиним commit SHA, держим свой mirror. Обновление — только PR с полным прогоном |
| Поддерживается только x86-64 Linux с AVX2 (x86-64-v3), без glibc | Только Linux-раннеры. Windows/macOS — через WSL или удалённый раннер. `doctor` проверяет флаги CPU |
| Готовых бинарей нет. Bootstrap идёт 4–6 ч на 12 ядрах / 32 GiB, пересборка через `./bootstrap.sh build/rattle` — ~45 мин | Тулчейн собираем один раз отдельным пайплайном и публикуем образом. На hosted-раннерах (лимит job 6 ч) не собираем |
| Для работы нужно 16 GiB RAM и ~10 GB диска. Первая сборка проверяет logic + std (~5 мин на 12 ядрах) | Раннеры с ≥16 GiB. Прогреваем кэш доказательств std/logic прямо в образе |
| Подключение к своему проекту: Bazel-модуль `bazel_dep(name = "rattle")` + `local_path_override`, правило `rattle_binary` из `@rattle//bazel:rules.bzl` (пример — `rattle/tests/outside`). В соседних каталогах требуются `../antt` и `../x86-model` (`model.bzl`), Bazel `9.3.1`, Rust `nightly-2026-08-15` | Образ кладёт `/opt/rattle/{rattle,antt,x86-model}` и шаблон `MODULE.bazel` ссылается на `/opt/rattle/rattle`. Прогретые proof-артефакты `std`/`logic` пакуются через `--define checked=record` и подключаются в PR через `--define checked=take` |
| `rattle build --unproved` пропускает все доказательства, гарантий нет, «даже safe-код может портить память» | Unproved-сборка — только быстрый фидбек с меткой UNPROVED. Как артефакт релиза — никогда |
| Аксиомы (FFI, классическая логика) печатаются и пишутся в `NAME.verdict.axioms`. Одна ложная аксиома обнуляет все гарантии | Сравниваем с утверждённым baseline. Новая аксиома — обязательное ревью |
| Доказательства читать не обязательно, а контракты и спецификации (`specs/`, `lemmas/`) — обязательно | CODEOWNERS на `specs/`, `lemmas/` и baseline аксиом. `proofs/` могут писать агенты |
| Кэшам AnTT/Bazel от недоверенных job доверять нельзя. Известны дыры со stale-кэшем | В remote cache пишет только доверенная ветка main. Релиз собирается с нуля, без кэша |
| Тесты запускают непроверенные программы | Тесты — в песочнице: эфемерный контейнер без сети |
| Переполнение стека формально удовлетворяет любому контракту | Перед деплоем обязателен smoke-запуск бинаря |
| Быстрое ядро AnTT доверенное. Есть медленное проверенное ядро `antt-core` | В релизе критичные теоремы перепроверяются через `antt-core` с чистым `ANTT_CACHE_DIR` |

---

## 2. Что получаем на выходе

**Входит в проект:**
1. OCI-образ `ghcr.io/<org>/rattle-toolchain:<rattle-sha12>-<kit-version>`: подписан, потребители пинят его по `@sha256:`.
2. CLI `rattle-ci` (Python 3.12, только stdlib) — вся логика стадий.
3. GitHub Action и reusable workflows (`workflow_call`) для verify и release.
4. Шаблоны для GitLab CI, Jenkins и generic shell (`docker run`).
5. Пример проекта `examples/hello-verified`.
6. Документация: архитектура, безопасность, runbook, onboarding.

**Не входит:** правки самого Rattle/AnTT, пакетный реестр, архитектуры кроме x86-64, деплой под конкретные прод-окружения (есть только хук `deploy`).

---

## 3. Архитектура

```mermaid
flowchart LR
    U["anthropics/rattle @ pinned SHA"] --> TP["Toolchain pipeline"]
    TP --> IMG["OCI-образ rattle-toolchain: подписан, по digest"]
    IMG --> CLI["rattle-ci CLI внутри образа"]
    CLI --> GHA["GitHub Action + reusable workflows"]
    CLI --> GL["GitLab template"]
    CLI --> JK["Jenkinsfile"]
    CLI --> SH["generic: rattle-ci.sh + docker"]
    GHA --> R["Репозиторий команды"]
    GL --> R
    JK --> R
    SH --> R
```

**Принцип:** вся логика живёт в `rattle-ci <stage>`, а CI-адаптеры — тонкие обёртки, которые запускают его в контейнере. Поэтому локально (`docker run ... rattle-ci verify`) и в любом CI поведение одинаковое.

**Коды выхода CLI (контракт для всех адаптеров):** `0` — ок, `1` — gate не пройден, `2` — ошибка окружения или конфига, `3` — внутренняя ошибка.

---

## 4. Пайплайн проекта-потребителя (основной)

```mermaid
flowchart LR
    PR["PR / push"] --> S0["S0 Preflight: doctor"]
    S0 --> S1["S1 Lint и format"]
    S0 --> S2["S2 Fast build --unproved, не gate"]
    S1 --> S3["S3 Проверка доказательств"]
    S3 --> S4["S4 Тесты в песочнице"]
    S3 --> S5["S5 Аудит trusted base"]
    S2 --> S6["S6 Отчёт"]
    S4 --> S6
    S5 --> S6
    S6 --> M{"Merge разрешён?"}
    M -->|"main + tag"| S7["S7 Release gate: чистая сборка"]
    S7 --> S8["S8 SBOM, attestation, подпись"]
    S8 --> S9["S9 Smoke-run + deploy hook"]
```

| # | Стадия | Команда | Когда | Gate | Цель по времени |
|---|---|---|---|---|---|
| S0 | Preflight | `rattle-ci doctor`: Linux, x86-64, AVX2, RAM ≥16 GiB, диск, digest образа | всегда | да | < 1 мин |
| S1 | Lint/format | `rattle-ci lint`: `rattle_format` (режима `--check` в апстриме нет — прогоняем по временной копии и сравниваем diff) | PR | да | < 2 мин |
| S2 | Fast feedback | `rattle-ci build --unproved`: ловит синтаксис и типы, артефакт помечается UNPROVED | PR, параллельно с S1/S3 | нет | < 5 мин |
| S3 | Проверка доказательств | `rattle-ci verify` → `bazel build <targets>` с доказательствами + BEP JSON | PR, main | да | ≤ 20 мин с тёплым кэшем |
| S4 | Тесты | `rattle-ci test` → `bazel test <targets>` в контейнере `--network none` | после S3 | да | ≤ 15 мин |
| S5 | Аудит trusted base | `rattle-ci audit`: diff `*.verdict.axioms` против baseline, только разрешённые аксиомы, изменения в `specs/`/`lemmas/` → нужен апрув CODEOWNERS, запрет unproved-артефактов | после S3 | да | < 2 мин |
| S6 | Отчёт | `rattle-ci report`: job summary, sticky-комментарий в PR, артефакты (verdict, axioms, BEP, логи), SARIF если удастся **[Ф0]** | всегда (`if: always()`) | нет | < 1 мин |
| S7 | Release gate | `rattle-ci release-check`: `bazel clean --expunge`, без remote cache, свежий `ANTT_CACHE_DIR`, полный verify + test, перепроверка `critical_theorems` через `antt-core` | tag / release-ветка | да | до 2 ч |
| S8 | Упаковка | SBOM, `actions/attest-build-provenance`, cosign. Бинарь, verdict, axioms и SBOM прикладываются к релизу | tag | да | < 10 мин |
| S9 | Smoke + deploy | Запуск бинаря на тестовых входах из конфига (ловим переполнение стека/кучи), затем пользовательский deploy-шаг | после S8 | да | зависит от проекта |

**Правила merge:** обязательные проверки — S0, S1, S3, S4, S5. Branch protection включена. CODEOWNERS на `**/specs/**`, `**/lemmas/**`, baseline аксиом и `.rattle-ci.toml`.

**Конфиг в репозитории потребителя — `.rattle-ci.toml`:**

```toml
[project]
targets = ["//..."]

[audit]
axioms_baseline = "rattle/axioms.baseline"
allowed_axioms  = []            # например ["LEM", "choice"] — только осознанно
review_paths    = ["**/specs/**", "**/lemmas/**"]

[release]
critical_theorems = ["mycrate.main_contract"]
smoke = ["bazel-bin/program < tests/smoke/input.txt"]

[cache]
remote = ""                     # опционально: grpcs://... (только чтение в PR)
```

**Политика кэшей и доверия:**
- PR (в том числе из форков) только читает кэш: `actions/cache/restore`, `--remote_upload_local_results=false`. Секретов нет, self-hosted раннеры не используются.
- В кэш пишет только push в `main` на доверенном пуле раннеров. Ключ кэша = digest образа + хеш `MODULE.bazel.lock`.
- Release (S7) кэши не использует вообще.
- Используем только `pull_request`, никогда `pull_request_target`. `permissions` минимальные. Сторонние actions пиним по SHA, образ — по digest.
- Self-hosted раннеры только эфемерные (`--ephemeral` / ARC), пулы trusted и untrusted разделены.

---

## 5. Пайплайн тулчейна (сборка образа)

```mermaid
flowchart TD
    T0["Триггер: bump RATTLE_SHA, вручную или еженедельная проверка upstream"] --> T1["Checkout pinned SHA вместе с x86-model"]
    T1 --> T2["Сборка AnTT: cargo, overflow-checks"]
    T2 --> T3["bootstrap.sh: 4-6 ч, self-hosted 12 ядер / 32 GiB"]
    T3 --> T4["Проверка: две O3-сборки совпадают побайтно"]
    T4 --> T5["Опционально: recheck backend proofs"]
    T5 --> T6["Smoke: tests/programs/cat и tests/outside"]
    T6 --> T7["Прогрев: Bazel repository cache, доказательства std и logic"]
    T7 --> T8["Slim runtime stage"]
    T8 --> T9["SBOM и скан уязвимостей"]
    T9 --> T10["cosign sign + push в GHCR по digest"]
    T10 --> T11["PR: обновить digest в versions.lock и шаблонах"]
```

- `versions.lock`: `RATTLE_SHA`, `BAZELISK_VERSION`, digest базового образа, `KIT_VERSION`.
- Офлайн-режим: в образ кладём `--repository_cache` с зависимостями Bazel (rules_rust, rules_cc и т.д.), чтобы S3/S4 работали без сети **[Ф0]**.
- Воспроизводимость: при пересборке с того же SHA sha256 бинаря `rattle` должен совпасть. Хеш записываем в labels образа.

---

## 6. Структура репозитория кита

```
Rattle/
├── PLAN.md
├── README.md
├── versions.lock
├── docker/
│   ├── toolchain.Dockerfile      # builder: bootstrap; runtime: slim
│   └── smoke/                    # smoke-тесты образа
├── cli/
│   ├── pyproject.toml
│   ├── rattle_ci/
│   │   ├── __main__.py           # argparse, сабкоманды
│   │   ├── config.py             # .rattle-ci.toml (tomllib)
│   │   ├── doctor.py
│   │   ├── build.py              # lint, build --unproved, verify, test
│   │   ├── audit.py              # аксиомы, review paths, unproved-бан
│   │   ├── report.py             # Markdown, JSON, SARIF
│   │   └── release.py            # release-check, antt-core recheck, smoke
│   └── tests/
│       └── fixtures/             # реальные выводы, снятые в Ф0
├── action/
│   └── action.yml
├── .github/workflows/
│   ├── toolchain-image.yml       # сборка образа (self-hosted rattle-builder)
│   ├── rattle-verify.yml         # reusable: S0–S6
│   ├── rattle-release.yml        # reusable: S7–S9
│   └── self-ci.yml               # CI самого кита
├── templates/
│   ├── github/rattle.yml         # ≤ 20 строк для потребителя
│   ├── gitlab/.gitlab-ci.yml
│   ├── jenkins/Jenkinsfile
│   └── generic/rattle-ci.sh
├── examples/hello-verified/      # MODULE.bazel, BUILD.bazel, src/, specs/, proofs/
└── docs/
    ├── architecture.md
    ├── security.md
    ├── runbook.md
    ├── onboarding.md
    └── spike-results.md
```

---

## 7. Фазы работ

```mermaid
flowchart LR
    F0["Ф0 Spike, 1 нед"] --> F1["Ф1 Образ тулчейна, 1-2 нед"]
    F0 --> F2["Ф2 CLI rattle-ci, 2 нед"]
    F1 --> F3["Ф3 GitHub Actions, 1-2 нед"]
    F2 --> F3
    F3 --> F4["Ф4 Release и hardening, 1-2 нед"]
    F3 --> F5["Ф5 Адаптеры, 1 нед"]
    F4 --> F6["Ф6 Пилот, 2 нед"]
    F5 --> F6
    F6 -.-> F7["Ф7 Агентный цикл, опционально"]
```

Итого ~8–10 недель. Ф1 и Ф2 идут параллельно, Ф4 и Ф5 тоже.

### Ф0 — Spike и замеры (1 неделя)
- [ ] Bootstrap на Linux/WSL-машине (≥12 ядер, 32 GiB) по pinned SHA; замерить время, пиковую RAM и диск.
- [ ] Определить минимальный набор файлов для runtime: `build/rattle`, `antt`, `library/`, `logic/`, `bazel/`, библиотеки AnTT, нужен ли `x86-model`.
- [ ] Снять реальные выводы: успешный и упавший proof (stderr Bazel, verdict-файлы, `*.verdict.axioms`), BEP JSON (`--build_event_json_file`). Сохранить как фикстуры.
- [ ] Проверить CLI: форматтер `tools/format` (есть ли режим check), `antt report` (JSON), `antt-core --show`.
- [ ] Проверить GitHub-hosted ubuntu runner: есть ли AVX2, хватает ли RAM и диска. Решить: hosted larger или self-hosted.
- [ ] Проверить офлайн-сборку с `--repository_cache`.

**DoD:** `docs/spike-results.md` с таблицей замеров и закрытыми вопросами из раздела 10.

### Ф1 — Образ тулчейна (1–2 недели) — *в работе (файлы готовы, ожидается прогон на локальном ПК)*
- [x] `docker/toolchain.Dockerfile` (multi-stage: `builder` с bootstrap + авто-троттлингом для 16 GiB RAM через `$RUN_UNDER` + `checked=record` + `repository_cache`; `runtime` slim) + `versions.lock`.
- [x] Минимальный скелет `cli/` с командой `rattle-ci doctor` и тестами (`cli/tests/test_doctor.py`), чтобы DoD образа проверялся сразу в Ф1.
- [x] `.github/workflows/toolchain-image.yml` на эфемерном self-hosted раннере `rattle-builder` + скрипты локального/WSL2 билдера (`infra/self-hosted/`).
- [x] Smoke-тесты (`docker/smoke/`), SBOM, скан Trivy, cosign, push в GHCR по digest, авто-PR с новым digest (в workflow).
- [ ] Прогон на локальном ПК (WSL2 / Docker Desktop на `D:\`, `i7-4790` AVX2, `memory=13GB` + swap): первая сборка, проверка `docker run --rm <img> rattle-ci doctor` → 0, сборка `docker/smoke/project` с `--network none`, `cosign verify`, сверка sha256 `rattle` при пересборке.

**DoD:** `docker run --rm <img> rattle-ci doctor` → 0. Пример собирается внутри образа с `--network none` (`--define checked=take`). `cosign verify` проходит. Пересборка с того же SHA даёт тот же sha256 `rattle`.

### Ф2 — CLI `rattle-ci` (2 недели) — *реализован*
- [x] Сабкоманды: `doctor`, `lint`, `build --unproved`, `verify`, `test`, `audit` (+ `--update-baseline`), `report`, `release-check`.
- [x] Загрузка конфига (`tomllib`), коды выхода по контракту из раздела 3.
- [x] `audit`: собрать `*.verdict.axioms` из `bazel-bin`, нормализовать, сравнить с baseline. Review paths — через `git diff --name-only $BASE...HEAD`.
- [x] `report`: Markdown + JSON + SARIF 2.1.0 (парсер `error: ...` / `--> file:line:col` из `render.rt`).
- [x] Юнит-тесты в `cli/tests/` с фикстурами (`unittest` / `pytest`).

**DoD:** все 8 стадий реализованы на stdlib Python 3.12, покрыты юнит-тестами (`cli/tests/`), прогон в живом контейнере — после сборки образа Ф1.

### Ф3 — Интеграция с GitHub Actions (1–2 недели) — *реализована*
- [x] `action/action.yml` (inputs: `stage`, `config`, `image`, `extra_args`).
- [x] Reusable `rattle-verify.yml`: job'ы S0–S6, `container: <image>`, `permissions: contents: read` (у `report` — `pull-requests: write`, `security-events: write`), запрет `pull_request_target`.
- [x] Кэши по политике из раздела 4 (`restore` в PR, `save` только в `main`).
- [x] Job summary, SARIF upload и sticky-комментарий в PR (`<!-- rattle-ci-report -->`).
- [x] Шаблон `templates/github/rattle.yml`.

**DoD на примере:** живая проверка на `examples/hello-verified` после публикации `rattle-toolchain`.

### Ф4 — Release-пайплайн и hardening (1–2 недели) — *реализован*
- [x] Reusable `rattle-release.yml`: S7–S9.
- [x] Перепроверка `critical_theorems` через `antt-core` с чистым `ANTT_CACHE_DIR` (`--checked-mode off --no-cache`).
- [x] SPDX SBOM (`anchore/sbom-action`), `actions/attest-build-provenance`, `cosign sign-blob`, release assets (`SHA256SUMS`, `SHA256SUMS.sig`, бинари, verdict/axioms).
- [x] `docs/security.md`: изоляция кэшей, `--network none`, запрет `pull_request_target`, CODEOWNERS.

**DoD:** теговый прогон после публикации `rattle-toolchain`.

### Ф5 — Платформонезависимые адаптеры (1 неделя) — *реализованы*
- [x] `templates/generic/rattle-ci.sh` (обёртка над `docker run`, `--network none` для `test`).
- [x] Шаблон GitLab (`templates/gitlab/.gitlab-ci.yml`) и `templates/jenkins/Jenkinsfile`.

**DoD:** `bash -n` и YAML-проверка пройдены; живой прогон на `examples/hello-verified` — после публикации образа.

### Ф6 — Пилот и rollout (2 недели) — *подготовлена документация и пример*
- [x] Референсный проект `examples/hello-verified/` (`MODULE.bazel`, `math/`, `src/main.rt`, `specs/`, `proofs/`, `.rattle-ci.toml`, `CODEOWNERS`).
- [x] `docs/architecture.md`, `docs/runbook.md`, `docs/onboarding.md`.
- [ ] Живой пилот на `examples/hello-verified` и одном реальном репозитории (≥ 10 PR, сбор метрик из раздела 11).

### Ф7 — Агентный цикл (опционально)
- [ ] Упавшие proof obligations — машиночитаемым артефактом для AI-агентов (skills `antt` и `rattle` из upstream).
- [ ] Бот предлагает исправления доказательств в PR. `proofs/` правит агент, `specs/` — только человек.

---

## 8. Таймлайн

| Неделя | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|
| Ф0 Spike | ■ | | | | | | | | | |
| Ф1 Образ | | ■ | ■ | | | | | | | |
| Ф2 CLI | | ■ | ■ | | | | | | | |
| Ф3 GitHub Actions | | | | ■ | ■ | | | | | |
| Ф4 Release | | | | | | ■ | ■ | | | |
| Ф5 Адаптеры | | | | | | ■ | | | | |
| Ф6 Пилот | | | | | | | | ■ | ■ | (■) |

---

## 9. Риски

| Риск | Вероятность | Влияние | Митигация |
|---|---|---|---|
| Upstream не поддерживается, API/CLI меняются без предупреждения | высокая | высокое | Pinned SHA, mirror, обновление только PR с полным прогоном |
| Hosted-раннерам не хватает RAM или диска | высокая | среднее | Larger runners или self-hosted, slim-образ, шаг очистки диска |
| Bootstrap дольше лимита job | средняя | высокое | Только self-hosted `rattle-builder`, инкрементальный `bootstrap.sh build/rattle` |
| Отравленный или stale кэш даёт ложный «зелёный» | низкая | критичное | Запись только из main, release без кэшей, `antt-core` recheck |
| Вводящие в заблуждение контракты (например, `Some LIMIT` в паттерне) | средняя | высокое | Обязательное ревью `specs/`, позже — линтер известных паттернов |
| Образ ~10 GB: медленный pull | высокая | среднее | Slim runtime, кэш слоёв на self-hosted, прогрев |
| Форматы вывода нестабильны, парсер отчётов ломается | средняя | низкое | Фикстуры из Ф0, fallback на сырой лог в отчёте |

---

## 10. Открытые вопросы (закрыть в Ф0)

1. Раннеры: для сборки тулчейна — локальный self-hosted билдер (`infra/self-hosted/`, ПК `i7-4790` AVX2, 16 GiB RAM, WSL2/Docker на `D:\`); для PR-проверок — GitHub-hosted (`ubuntu-latest`, 16 GiB RAM, AVX2) с `--define checked=take` (замерить в Ф0/Ф3).
2. Удалённый Bazel-кэш (bazel-remote / BuildBuddy) или только `actions/cache`?
3. Реестр образа: `ghcr.io/ace4rr/rattle-toolchain` (обратить внимание: для приватного репо действуют лимиты GitHub Actions 2000 мин/мес и нужна авторизация на pull из GHCR).
4. ~~Есть ли у форматтера режим check?~~ Проверено в `rattle/tools/format/cli/src/main.rt`: режима `--check` нет, `rattle_format` отклоняет аргументы с `--`. S1 будет проверять через копию во временный каталог + diff (и `antt fmt` для `.antt`).
5. Реально ли сделать SARIF (позиции ошибок в выводе)?
6. Кто утверждает список `critical_theorems` и baseline аксиом?

---

## 11. Метрики успеха

- Время до фидбека по PR: p50 ≤ 20 мин.
- Попадание в кэш Bazel на PR: ≥ 80%.
- Unproved-артефактов в релизах: 0.
- Новых аксиом без ревью: 0.
- Обновление `RATTLE_SHA` (bump → новый образ в шаблонах): ≤ 1 рабочий день.
- Подключение нового репозитория: ≤ 15 минут по onboarding.

---

## 12. Инфраструктура билдера (текущая конфигурация)

Сборка `anthropics/rattle` выполняется на локальном ПК (вместо отменённого GCP Spot):

| Узел | Параметры | Роль |
|---|---|---|
| Локальный ПК (WSL2 / Docker Desktop) | `i7-4790` (4 ядра / 8 потоков, **AVX2**), 16 GiB RAM, диски Docker/WSL на `D:\` (>400 GB) | Сборка образа тулчейна (`infra/self-hosted/`) с авто-троттлингом: `CARGO_BUILD_JOBS=2`, `BOOTSTRAP_SLOTS=2` через `$RUN_UNDER`, `Bazel --local_resources=cpu=2` |
| GitHub-hosted (`ubuntu-latest`) | 4 vCPU, 16 GiB RAM | `self-ci.yml`, `check-upstream`, `open-lock-pr`, в дальнейшем — PR-пайплайн `rattle-verify.yml` с `--define checked=take` |
| Proxmox / Mac mini (резерв) | 8 GiB RAM, 250 GB диск, i7 4 ядра | Не используется до проверки `avx2` и выделения ≥16 GiB RAM / быстрого SSD-свопа |

> Примечание: скрипты для GCP Spot оставлены в `infra/gcp/` на случай появления облачного бюджета в будущем.
