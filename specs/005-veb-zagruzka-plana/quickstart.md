# Quickstart — F7: веб-интерфейс загрузки и сверки плана выпуска

**Feature**: 005-veb-zagruzka-plana | **Date**: 2026-08-03

## 1. Backend: новый GET справочников

```bash
curl -s "https://fin-plan.srv-services.darlok.ru/api/v1/fin-plan/plan-output/dictionaries" \
  -H "Authorization: Bearer $TOKEN"
# → {"plan_kind": [...], "direction": [...], "indicator": [...], "analytic_group": [...]}
```

Полный контракт — [contracts/dictionaries-endpoint-v1.md](contracts/dictionaries-endpoint-v1.md).
`/load` и `/reconcile` не меняются — контракты `specs/003.../load-endpoint-v1.md` и
`specs/004.../reconcile-endpoint-v1.md` в силе без изменений.

## 2. Backend: локальные проверки (docker на хосте недоступен, как в F3–F5)

venv с пиннутыми версиями CI:

```bash
python -m venv .venv-ci && .venv-ci/Scripts/python -m pip install -r requirements-dev.txt greenlet
```

```bash
.venv-ci/Scripts/python -m ruff check src tests
```

```bash
.venv-ci/Scripts/python -m pytest -q
```

В контейнере (когда docker доступен) — как в `CLAUDE.md`:

```bash
docker compose -f docker-compose.dev.yml exec app pytest -q
docker compose -f docker-compose.dev.yml exec app ruff check src tests
```

## 3. Frontend: сборка и типы

```bash
cd web && npm run build
```

`build` = `tsc --noEmit && vite build` — единственная автоматическая проверка фронтенда в этом
этапе (см. `research.md`, решение R2). Падение сборки или ошибка типов — блокер для `/speckit-
verify`.

## 4. Frontend: ручная проверка в браузере (сценарии US1–US3 спеки)

```bash
cd web && npm run dev
```

Открыть `/plan-load`, войти под учёткой с доступом `fin_plan`, проверить:

1. **US1 (счастливый путь)**: выбрать корректный `.xlsx`, год, вид плана → «Загрузить» → видна
   сводка версии (`load_batch_id`, `row_count`, `loaded_at`, `as_of`) → без дополнительных
   действий появляется отчёт сверки со статусом `match`.
2. **US2 (отказы)**: отправить без файла (кнопка не должна отправлять запрос); отправить с файлом,
   отклоняемым по содержимому (например, неизвестная аналитическая группа) → видно сообщение
   `detail` с координатами; форма не сброшена (кроме файла).
3. **US3 (детальный отчёт)**: загрузить годовой файл (реальный, ~204 контрольных суммы) → отчёт
   по умолчанию свёрнут в сводку («N проверок, вне допуска M»), разворачивается по клику; если
   есть расхождения вне допуска — они видны без разворачивания.
4. **Индикатор ожидания**: во время запроса кнопка «Загрузить» недоступна повторно, виден
   индикатор (`Loader`/`loading` состояние кнопки).
5. **401**: с истёкшим/битым токеном (например, очистить `localStorage.fin_plan_jwt` в DevTools и
   обновить) — редирект на `/login`, как и в разделе «Справочники».

Деплой и полный сквозной прогон на реальном контуре (годовой + оперативный файлы, включая
негативные сценарии) выполняет планирующий чат после `/speckit-verify`/`/speckit-review` и MR —
см. `docs/roadmap.md`.
