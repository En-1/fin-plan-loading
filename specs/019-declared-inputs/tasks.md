# Tasks: Регистр объявленных входов — ядро (Ш6.1)

**Input**: Design documents from `/specs/019-declared-inputs/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [quickstart.md](quickstart.md),
[contracts/declared-inputs-api.md](contracts/declared-inputs-api.md); мандат
[`docs/task-specs/019-declared-inputs-core.task-spec.md`](../../docs/task-specs/019-declared-inputs-core.task-spec.md)

**Tests**: включены — риск `[Δ]` (новая сущность, схема, write-путь): golden-master на
write-payload, миграция up-down-up, отказы детерминированы (конституция III/V; бриф).

**Organization**: US1 (корректировка, P1) — MVP, включает фундамент домена и write-путь
целиком; US2 (перенос) поверх US1 — только вторая ось в тестах и golden; US3 (stale) и
US4 (откат) — самостоятельные ветки write-поведения после US1; US5 (read) зависит только от
фундамента. Фаза 7 — сборка, self-checks, заморозка.

## Format: `[ID] [P?] [Story] Description`

---

## Phase 1: Setup

- [ ] T001 Зафиксировать базу: `pytest -q` в venv (пиннутые версии CI) ДО изменений —
      записать число зелёных и поимённые deselect с условием (ожидание из брифа: 788 passed /
      11 deselected = slow); `git status --short` пуст, HEAD = коммит tasks.md. Число —
      база для «было N + M новых» (заморозка, вердикты, tasks.md — одно число везде).
- [ ] T002 [P] Сверить фактические ссылки-операнды для тестов и quickstart: какие зерна
      `capture_batch` и оси `load_batch (param_year, param_plan_kind)` существуют в тестовой
      схеме после 0012 (миграционные фикстуры) — вход для stale-тестов и golden.

## Phase 2: Foundational (схема — блокирует все истории)

**⚠️ CRITICAL**: US1…US5 не начинаются до зелёного чекпоинта фазы.

- [ ] T003 Миграция `migrations/versions/0013_declared_inputs.py`
      (`Revises: 0012_capture_balances_wh_type`): три CREATE TABLE по data-model.md §1–3 —
      `declared_input_batch` (UNIQUE `client_ref`, индекс `loaded_at`), `declared_input_row`
      (PK `(batch_id, row_no)`, UNIQUE полного ключа, CHECK `mass_g >= 0` и `origin IN
      ('manual','calculated')` — литералы константами модуля, FK на batch/справочники/
      `capture_batch`/`load_batch`, два индекса), `declared_input_audit` (снимки, `old_mass_g`
      NULL-able, `reverts_batch_id` БЕЗ FK, два индекса); `downgrade` — DROP в обратном
      порядке с guard-отказом при живых строках регистра ДО любых DDL (канон 0011
      `_assert_no_balances_data`). Докстринг: почему грабля 10635 неприменима (только CREATE,
      research.md §5).
- [ ] T004 Модели `src/db/models.py`: `DeclaredInputBatch`, `DeclaredInputRow`,
      `DeclaredInputAudit` — дословно по data-model.md §1–3, хелперы `_bigint_identity`/
      `_loaded_at_type` переиспользовать; тексты CHECK и составы UNIQUE/индексов — синхронны
      миграции (проверит тест сведения, грабля F8.3).
- [ ] T005 Автотест миграции `tests/test_migration_0013_declared_inputs.py` (канон
      `test_migration_0012_capture_balances_wh_type.py`): seed справочников на 0001+ →
      `upgrade`: таблицы/колонки/типы/nullable/FK/индексы соответствуют data-model; CHECK
      отвергает `mass_g < 0` и `origin` вне множества; UNIQUE полного ключа работает →
      `downgrade` чистый → `upgrade` снова; откат отказывает ДО DDL при вставленной строке
      регистра; DDL обеих сторон и тексты CHECK компилируются под `mssql.dialect()`.
- [ ] T006 Тест суждения моделей↔миграция (в `tests/test_migration_0013_declared_inputs.py`
      или рядом по канону 0012): литералы CHECK `origin`/`mass_g`, составы UNIQUE и индексов
      из `db.models` совпадают с миграцией до имени.

**Checkpoint**: `alembic upgrade head` зелёный, T005–T006 зелёные, `pytest -q` без новых
красных (число — в заморозку).

## Phase 3: User Story 1 — Корректировка: write-путь целиком (Priority: P1) 🎯 MVP

**Goal**: `POST /declared-inputs/load` принимает корректировку (оси равны): версия + строки +
аудит одной транзакцией, идемпотентность по `client_ref`, все 422-отказы из data-model §5
детерминированы, регистр при отказе нетронут. Независимая проверка: сценарий US-1 спеки
руками по quickstart §1–2.

- [ ] T007 Домен `src/app/declared_inputs/__init__.py`, `models.py`: константы
      (`ORIGIN_*`, `ORIGINS`, `STATUS_ACCEPTED`, `LOADED_BY_MAX`, `CLIENT_REF_MAX`,
      `EXTERNAL_REF_MAX`), доменные ошибки (`DeclaredRejectedError`, `DeclaredStaleBasisError`
      с полями свежих операндов, `DeclaredClientRefConflictError`, `DeclaredNotFoundError`),
      парсеры тела (масса ≥ 0 с 3 знаками, периоды — первый день месяца, `origin`, длины
      строк, `reverts_batch_id ≥ 1`) — research.md §6, data-model.md §4.
- [ ] T008 `src/app/declared_inputs/writer.py`: ЧИСТАЯ `build_declared_payload(body, *,
      loaded_by)` → датакласс `DeclaredWritePayload` (`batch` dict + `rows` list[dict] +
      `audit` list[dict]; `old_mass_g` в аудит — из переданной карты текущих значений) и
      `payload_to_jsonable` (Decimal→str с сохранением масштаба — канон capture) — вход
      golden; без БД и времени.
- [ ] T009 `src/app/declared_inputs/writer.py`: `publish_declared(session, body, *,
      loaded_by)` — порядок из data-model §5: идемпотентность `client_ref` ДО разбора тела →
      валидации → stale-проверки обеих ссылок (research.md §2) → `current_value` по полным
      ключам пачки → вставка batch → flush → строки → аудит → commit; `IntegrityError` по
      `client_ref` (гонка) → перечитывание и идемпотентный ответ, по полному ключу — 422;
      любой отказ — rollback, регистр нетронут.
- [ ] T010 `src/app/declared_inputs/queries.py`: `current_value(session, period,
      request_period, direction_code, analytic_group_code)` — max `batch_id` по полному
      ключу (одна функция для аудита и read-API, research.md §3).
- [ ] T011 Роутер `src/app/routers/declared_inputs.py` + включение в `src/app/main.py`:
      `POST /declared-inputs/load` (`RequiredUser`), Pydantic-форма тела, доменные ошибки →
      422/409/404 по контракту; `loaded_by` из токена (обрезка). Тонкий адаптер.
- [ ] T012 Тесты `tests/test_declared_inputs_write.py` (US1-часть): приём корректировки —
      200 `created: true`, в БД версия+строка+аудит (`old_mass_g IS NULL`); идемпотентный
      повтор тем же `client_ref` — `created: false`, ноль новых записей; повтор ключа с другим
      телом — 409; вторая правка ключа — `old_mass_g` = первой массе; негативные 422 по
      каждому правилу §5 (пустая пачка, дубли ключа в пачке, справочники, мёртвые операнды,
      отрицательная масса, точность >3, период не первым днём, `origin` вне множества,
      `reverts_batch_id` фиктивный); после каждого отказа — «в регистре ноль новых записей»
      (канон SC-002/017).
- [ ] T013 Golden `tests/test_declared_inputs_golden.py` + эталон
      `tests/golden/declared_inputs_write_payload_correction.json`: `build_declared_payload`
      для корректировки (оси равны, первая правка) — канон `capture_write_payload_*`; в эталон
      входит и аудит с `old_mass_g: null`.

**Checkpoint**: US-1 сценарии зелёные, golden закоммичен.

## Phase 4: User Story 2 — Перенос: вторая ось живёт (Priority: P1)

**Goal**: перенос (оси различны) принимается и читается тем же путём; сосуществует с
корректировкой того же кортежа. Независимая проверка: US-2 спеки.

- [ ] T014 Тесты в `tests/test_declared_inputs_write.py` (US2): перенос принят, вторая ось
      хранится; корректировка и перенос одного кортежа — обе строки действующие (различие
      полным ключом); дубль полного ключа в пачке отклонён, а кортеж+другая ось — принят.
- [ ] T015 [P] Golden-кейс `tests/golden/declared_inputs_write_payload_transfer.json`:
      перенос с `period ≠ request_period` в той же пачке с корректировкой.

## Phase 5: User Story 3 — Stale basis: 409 со свежими операндами (Priority: P2)

**Goal**: сменившийся базис (свежий слепок того же зерна / свежая версия оси базиса) → 409
`stale_basis` + тело свежих операндов, регистр нетронут; одинаковые актуальные операнды у
двух операторов — обе правки живут, действующая последняя. Независимая проверка: US-3 спеки.

- [ ] T016 Тесты в `tests/test_declared_inputs_write.py` (US3): свежий `capture` того же
      зерна → 409 с `fresh_operands.capture`; свежий `load_batch` той же оси → 409 с
      `fresh_operands.load_batch`; план другой оси — НЕ stale; слепок другого зерна — НЕ
      stale; скрытый (`rows_purged_at IS NOT NULL`) присланный слепок → 422 (не 409);
      последовательные правки одного ключа на актуальных операндах — обе в истории,
      `current` — последняя.

## Phase 6: User Story 4 — Откат: новая правка, история цела (Priority: P2)

**Goal**: откат — новая версия, возвращающая прежний абсолют, `reverts_batch_id` в аудите;
удаления и перезаписи нет. Независимая проверка: US-4 спеки.

- [ ] T017 Тесты в `tests/test_declared_inputs_write.py` (US4): откат возвращает
      действующее значение; аудит — пара записей с `reverts_batch_id`; исходная строка не
      изменена (сравнение до/после).

## Phase 7: User Story 5 — Read-API: версии, строки, current, аудит (Priority: P2)

**Goal**: четыре read-эндпоинта из контракта отдают всё для экрана Э2; пагинация
limit/offset; меры строкой с масштабом. Независимая проверка: US-5 спеки, quickstart §3.

- [ ] T018 `src/app/declared_inputs/queries.py`: `list_batches` (свежие первыми, total),
      `fetch_rows` (по `batch_id`, порядок `row_no`, total), `fetch_current` (последняя правка
      полного ключа, фильтры опциональны, total), `fetch_audit` (цепочка по полному ключу и/или
      `batch_id`, свежие первыми, total) — по образцу `capture/queries.py`.
- [ ] T019 Роутер: `GET /batches`, `GET /batches/rows`, `GET /current`, `GET /audit` —
      параметры и тела по contracts/declared-inputs-api.md; `limit`/`offset` с границами
      канона (batches 1..50, прочие 1..1000); 404 у несуществующей версии.
- [ ] T020 Тесты `tests/test_declared_inputs_read.py`: формы ответов всех четырёх
      эндпоинтов (поля, порядок, пагинация, total, меры строкой `"1500.000"`, `old_mass_g`
      null/значение, `reverts_batch_id`), 404, пустой результат пустых фильтров, гард —
      без токена 401.

## Phase 8: Polish — сборка, self-checks, заморозка

- [ ] T021 Прогон полного набора: `pytest -q` — записать число (база T001 + новые; deselect
      поимённо, условие неизменно), `ruff check src tests` чист; расхождение числа — объяснить
      состав.
- [ ] T022 Мутационное зондирование ключевых инвариантов (задача реализации, не гейта):
      точечно сломать в `writer/queries` (а) `old_mass_g` ← new вместо old, (б) stale-проверку
      слепка «забыть фильтр зерна», (в) `current_value` — сортировку не по `batch_id` —
      каждая мутация обязана краснить соответствующий тест; после проверки — вернуть код.
- [ ] T023 Заморозка `docs/handoff/019-freeze.md` по шаблону: состав инкремента, число
      тестов, самотест, база дифа для гейтов; `/speckit-analyze` — без расхождений;
      коммит+push одной командой.
- [ ] T024 Обновить строку роадмапа Ш6.1 (статус по факту) и `docs/skeleton-map.md`/
      `docs/project-profile.md` — карта «что где» (одна строка про `declared_inputs`),
      если эти файлы перечисляют домены.

## Dependency Graph

```text
T001,T002 → T003 → T004 → T005,T006 → [US1: T007→T008→T009,T010→T011→T012,T013]
          → [US2: T014,T015 | после US1]
          → [US3: T016 | после US1] ∥ [US4: T017 | после US1] ∥ [US5: T018→T019→T020 | после фазы 2]
          → T021 → T022 → T023 → T024
```

US3/US4/US5 взаимно параллельны (разные файлы тестов; US5 — свой код queries/роутера).
MVP = Phase 2 + Phase 3.

## Implementation Strategy

MVP первым (фундамент + US1) — write-путь с транзакционностью, идемпотентностью и golden;
затем независимые ветки US2/US3/US4 (тесты поведения) и US5 (read-API) — в любом порядке;
сборка и заморозка в конце. Каждый чекпоинт — зелёный `pytest -q` с записанным числом.
