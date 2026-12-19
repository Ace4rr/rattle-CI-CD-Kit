# `hello-verified`

Минимальный референсный проект на Rattle с подключением через Rattle CI/CD Kit:

- `math/` — верифицированная библиотека со спецификацией (`math/specs/Lib.antt`), доказательствами (`math/proofs/Lib.antt`) и юнит-тестами (`rattle_test`).
- `src/main.rt` — тотальный бинарь (`#![total]`), доказанно возвращающий `0` без аксиом и `unsafe`.
- `.rattle-ci.toml` и `rattle/axioms.baseline` — конфигурация quality gate.
- `.github/CODEOWNERS` — защита `specs/`, `lemmas/`, baseline аксиом и `.rattle-ci.toml`.

## Локальный прогон в контейнере

```bash
bash ../../templates/generic/rattle-ci.sh all
```
