# Tasks: Приём зерна `balances` в регистр захвата

**Input**: Design documents from `/specs/017-capture-balances-grain/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [quickstart.md](quickstart.md); мандат
[`docs/task-specs/017-capture-balances-grain.task-spec.md`](../../docs/task-specs/017-capture-balances-grain.task-spec.md)

**Tests**: включены — риск `[Δ]` (схема + запись + чтение) требует golden-master на write-payload,
автотест миграции `up-down-up` и явного отката (конституция, принцип III/V; бриф, «Проверки»).

**Organization**: US1 (приём, P1) — ядро и MVP; US2 (чтение, P2) и US3 (ретенция, P2) зависят от
фундамента (схема + доменные типы), но не друг от друга. Фаза 6 — сборка и заморозка.

## Format: `[ID] [P?] [Story] Description`

---

## Phase 1: Setup

- [X] T001 Зафиксировать базу: прогнать `pytest -q` в venv (пиннутые версии CI) ДО изменений, Итог: 708 passed / 11 deselected (deselect — маркер slow: test_capture_load_volume ×7, test_capture_purge_volume ×4); read-only mssql окна смотрит на BI-сервер соседей, app_fin_plan_db недоступна — боевые числа не сняты, строк balances на бою нет по брифу.
      записать число зелёных и поимённые `skip` с условием — база для «было N + M новых»
      (заморозка, вердикты, tasks.md — одно число везде). Заодно снять фактический объём регистра
      read-only `mssql` (`SELECT grain, COUNT(*) FROM capture_row GROUP BY grain` +
      `capture_batch`) — числа в заморозку, не из брифа.
- [X] T002 Проверить, что рабочее дерево чистое и HEAD — старт окна
      (`git log --oneline -1` = коммит плана), ветка `main` форка.

## Phase 2: Foundational (схема + доменные типы — блокирует все истории)

**Purpose**: миграция 0011 и расширенные доменные константы — без них не работают ни приём, ни
чтение, ни ретенция. Внутри фазы порядок жёсткий: сначала миграция и модели, потом константы.

**⚠️ CRITICAL**: US1/US2/US3 не начинаются до завершения этой фазы.

- [X] T003 Написать миграцию `migrations/versions/0011_capture_balances.py`
      (`Revises: 0010_capture_mass_fine`): 5 nullable-колонок `capture_row`
      (`series_ref`/`warehouse_ref`/`warehouse_rest_ref` — `LargeBinary(16)`, `wh_type`/
      `wh_type_rest` — `Unicode(30)`); `channel`/`analytic_group_code`/`analytic_group_name` →
      nullable; замена `ck_capture_row_grain_matches_references` расширенным текстом (research.md
      §4, data-model.md §1) — MS SQL прямыми `op` + `WITH CHECK`, SQLite через
      `batch_alter_table`; `downgrade` c guard-отказом при живых данных balances или заполненных
      новых колонках (канон `0010._assert_columns_empty`), затем обратный порядок. Докстринг:
      почему нет UPDATE/REBUILD и почему грабля 10635 неприменима (research.md §5).
- [X] T004 Отразить схему в `src/db/models.py` (`CaptureRow`): 5 новых nullable-колонок,
      `channel`/`analytic_*` → `Mapped[str | None]`, `CheckConstraint` — расширенный текст
      (дубль текста миграции — паттерн 0009).
- [X] T005 Доменные константы `src/app/capture/models.py`: `GRAIN_BALANCES = "balances"`;
      `GRAINS` + balances; `PurgePlan.balances_limit`/`PurgeOutcome.balances_limit`
      (`int | None = None`); `validate_purge_params` — параметр `balances_limit` теми же
      правилами.
- [X] T006 Константы парсера `src/app/capture/csv_reader.py`: `COLUMNS_BALANCES` (13 колонок в
      порядке образца соседей); `HEADER_VARIANTS_BY_GRAIN[GRAIN_BALANCES] =
      (COLUMNS_BALANCES, COLUMNS_BALANCES)`; `MASS_FINE_DECLARED_BY_GRAIN` (summary/detail True,
      balances False); `REF_COLUMNS` + `series_ref`/`warehouse_ref`/`warehouse_rest_ref`;
      `TEXT_LIMITS` + `wh_type`/`wh_type_rest` = 30; `REQUIRED_TEXT` + `wh_type`;
      `NULLABLE_TEXT = {"wh_type_rest"}` (research.md §1, §3).
- [X] T007 Конфиг `src/app/config.py`: `capture_retention_balances_limit: int = 6` после
      detail-лимита, комментарий со ссылкой на §7.1/§8.3 ТЗ (факт 346 516, пересогласование при
      ~1 млн — владелец бюджета).
- [X] T008 Автотест миграции `tests/test_migration_0011_capture_balances.py` (по канону
      `test_migration_0010_capture_mass_fine.py`): seed на ревизии 0010 (версии summary/detail со
      строками + позиция аудита) → `upgrade`: новые колонки nullable и NULL у существующих
      строк; CHECK принимает корректные формы трёх зерн и отвергает некорректные (balances с
      заполненным `channel`/`analytic_*`/`mass_fine_g`/detail-полем, с NULL `wh_type`/ссылки;
      summary/detail — прежние правила, включая регресс старых ветвей) → `downgrade` чистый →
      `upgrade` снова; откат отказывает ДО изменения схемы, если вставить версию balances или
      заполнить новую колонку; DDL upgrade/downgrade и текст CHECK компилируются под
      `mssql.dialect()` (SQLite целевую СУБД не воспроизводит).
- [X] T009 Тест схемы моделей `tests/test_capture_schema.py`: +5 колонок с типами и nullable,
      `channel`/`analytic_*` nullable, текст `CheckConstraint` несёт ветвь balances; существующие
      ассерты не правятся, только добавляются.

**Checkpoint**: `alembic upgrade head` зелёный на SQLite, миграционный тест и тест схемы зелёные,
`pytest -q` без новых красных. US1/US2/US3 можно вести параллельно.

## Phase 3: User Story 1 - Регистр принимает версию зерна `balances` (Priority: P1) 🎯 MVP

**Goal**: полный путь `POST /capture/load` для `grain="balances"`: meta → строки → структурная
сверка → `accepted`; идемпотентность и конфликты — те же; НЕ-пустая `mass_fine_g` — 422.

**Independent Test**: см. spec.md US1, сценарии 1–5; быстрая проверка — quickstart.md §1/§3.

### Implementation for User Story 1

- [X] T010 [US1] Фикстуры `tests/fixtures_capture.py`: `make_row` — ветка balances (13 колонок:
      `period`, `source_code`, 4 ссылки — сентинел `0`*32 у части строк, `wh_type` непустой,
      `wh_type_rest` пустая у строк «Пути»-профиля, `contract_type_d`/`use_flag`, `qty_pcs`,
      `mass_g`, `mass_fine_g` ПУСТАЯ); `make_capture` — сборка meta без ключа `mass_fine_g`,
      заголовок `COLUMNS_BALANCES`. Детерминированность — от номера строки, как у существующих.
- [X] T011 [US1] `src/app/capture/csv_reader.py` — механика приёма: `_read_header` стартует
      аккумулятор `checksum_mass_fine_g` только при `MASS_FINE_DECLARED_BY_GRAIN[grain]` и
      расширенном заголовке (у balances — никогда); `_parse_value`: НЕ-пустая ячейка
      необъявленной меры → `row_invalid` с координатами (research.md §2); `_parse_text`:
      `NULLABLE_TEXT` → пустая ячейка отдаёт `None`; `_build_row` для balances: явные `None`
      не-провода (`channel`, `analytic_*`, 8 detail-полей), трекинг
      `unknown_analytic_group_codes` только для зерн с колонкой в проводе.
- [X] T012 [P] [US1] Юнит-тесты парсера `tests/unit/test_capture_csv_reader.py`: фиксированный
      заголовок balances (и только он); пустые `mass_fine_g` → строки NULL, аккумулятор/чексумма
      `None` (REQ-5, находка §7.3); НЕ-пустая `mass_fine_g` → 422 `row_invalid`; пустая
      `wh_type_rest` → `None`; пустая `wh_type` → 422; 31 символ `wh_type` → 422; битые/пустые
      ссылки → 422; сентинел 32 нуля проходит; регресс-механика summary/detail (легаси без
      аккумулятора, расширенный с нулём) не тронута.
- [X] T013 [P] [US1] HTTP-тесты приёма `tests/test_capture_load.py`: публикация balances по
      образцу соседей → 201 `accepted`, `checksums.mass_fine_g: null`; повтор → 200
      `"created": false` тот же `capture_id`; другой отпечаток → 409 `fingerprint_conflict`;
      тот же отпечаток с другими характеристиками → 409 `checksum_conflict`; заголовок с
      добавленной `channel`/переставленной колонкой → 422 `header_mismatch`; после каждого
      отказа регистр не изменился (снимок до/после).
- [X] T014 [US1] Golden-master write-payload balances: `tests/golden/capture_write_payload_balances.json`
      по образцу строк соседей (`ФинПлан/docs/drafts/balances-rows-sample.csv` с ПУСТЫМИ
      `mass_fine_g`): 3 строки — «Ост» с сентинелом `warehouse_rest_ref`, «Пути» с пустой
      `wh_type_rest`, «шт > 0, масса = 0»; эталон несёт NULL у `channel`/`analytic_*`/detail-полей,
      ссылки hex, суммы `qty_pcs`/`mass_g`, `checksum_mass_fine_g: null`. Тест в
      `tests/unit/test_capture_payload.py` — тот же путь, что у существующих эталонов
      (разбор → `build_capture_payload` → сверка с JSON).
- [X] T015 [US1] Адверсариальные проверки приёма (мутации эталона, критерий приёмки — детерминированный
      отказ): убрать строку из набора при прежнем `row_count` → 422 `row_count_mismatch`;
      изменить `mass_g` ячейки на 1 → 422 `checksum_mismatch`; ключ `mass_fine_g` в meta
      checksums при пустых ячейках → 422 `checksum_mismatch` (заявлена несуществующая мера);
      `grain: "Balances"` (регистр) → 422 `meta_invalid`.

**Checkpoint**: приём balances полностью реализован и протестирован независимо от US2/US3;
`payload_to_jsonable` эталон воспроизводится.

## Phase 4: User Story 2 - Потребитель читает версии `balances` теми же средствами (Priority: P2)

**Goal**: `GET /capture/batches/rows` и `GET /capture/batches` отдают колонки зерна balances
одним кодовым путём; несуществующие на гранулярности ключи отсутствуют.

**Independent Test**: см. spec.md US2, сценарии 1–3; quickstart.md §2.

### Implementation for User Story 2

- [X] T016 [US2] `src/app/capture/queries.py`: `RESPONSE_COLUMNS_BY_GRAIN` (summary →
      `COLUMNS_SUMMARY_EXTENDED`, detail → `COLUMNS_DETAIL_EXTENDED`, balances →
      `COLUMNS_BALANCES`); `row_to_jsonable` — один цикл по карте (порядок колонок
      summary/detail байт-в-байт прежний — research.md §6).
- [X] T017 [US2] Тесты чтения `tests/test_capture_read.py`: принятая версия balances (фикстуры
      US1) → строки несут 13 колонок + `row_no`, `wh_type_rest: null` у «Пути», `mass_fine_g:
      null`, ключей `channel`/`analytic_*`/detail НЕТ; `?grain=balances` в `/batches` и
      «последняя версия гранулярности» `/batches/rows?grain=balances&limit=1`; несуществующий
      `capture_id` с `grain=balances` → 404; чужая гранулярность → 422; регресс: ответы
      summary/detail не изменились (существующие ассерты без правок).

**Checkpoint**: чтение работает одним кодовым путём для трёх зерн.

## Phase 5: User Story 3 - Ретенция хранит версии `balances` своим лимитом (Priority: P2)

**Goal**: `plan_retention` отбирает balances третьим лимитом (конфиг/запрос), изоляция по
гранулярности, отчёт несёт все три лимита; исполнение и аудит не тронуты.

**Independent Test**: см. spec.md US3, сценарии 1–3.

### Implementation for User Story 3

- [X] T018 [US3] `src/app/capture/retention.py`: `plan_retention` — параметр `balances_limit`,
      третий проход цикла `((GRAIN_SUMMARY, …), (GRAIN_DETAIL, …), (GRAIN_BALANCES, …))`;
      передать лимит в `PurgePlan`.
- [X] T019 [US3] `src/app/routers/capture.py`: `RetentionRequest.balances_limit: StrictInt |
      None`; wiring из настроек `capture_retention_balances_limit`;
      `_outcome_to_jsonable` → `limits` несёт `balances`; описание `GrainParam` — три зерна.
- [X] T020 [US3] Тесты ретенции `tests/test_capture_retention.py`: версии трёх зерн со смешанной
      глубиной (balances 8 версий, лимит 6) → план содержит 2 кандидата balances и НЕ содержит
      версий других зерн; лимит balances в запросе перекрывает конфиг; `balances_limit = 0` →
      422 `purge_params_invalid`; `plan_for_grain` остаётся чистым правилом (существующие тесты
      без правок); сухой прогон по смешанному регистру не меняет ничего.

**Checkpoint**: ретенция планирует balances изолированно; purge/аудит без правок
(`git diff --stat src/app/capture/purge.py` пуст).

## Phase 6: Полная сборка — регресс, число, заморозка

**Purpose**: сквозная проверка инкремента и артефакты гейтов; всё, что не привязано к одной
истории.

- [X] T021 Регресс golden'ов: `tests/golden/capture_write_payload_summary*.json`,
      `capture_write_payload_detail*.json`, `capture_write_payload_unknown.json`,
      `capture_purge_plan.json` зелёные БЕЗ правок ожиданий (SC-004) — если эталон покраснел,
      это дефект реализации, а не повод править эталон.
- [X] T022 Полный прогон: `pytest -q` — записать число (база T001 + новые), поимённые `skip` с Итог: 771 passed / 11 deselected (708 базы + 63 новых), ruff check src tests чист.
      условием; `ruff check src tests` чист. Число идёт одинаковым в `tasks.md` (этот пункт),
      `docs/handoff/017-freeze.md` и вердикты гейтов.
- [X] T023 Заморозка `docs/handoff/017-freeze.md`: все поля по шаблону
      (`templates/handoff-template.md`) на текущем SHA: БАЗА (записана первым коммитом окна),
      SHA, ТЕСТЫ с числом и skip, СОСТАВ ЧИСЛА (было N + M), СОСТАВ КОММИТА, СДЕЛАНО по пунктам
      мандата, НЕ СДЕЛАНО/ОТЛОЖЕНО/ОТКРЫТО, ДАЛЬШЕ (гейты verify + review на этом инкременте,
      приёмка — планирующий чат после повторного publish соседей), ГРАБЛИ (до 3 строк).
      Обновить строку роадмапа F17 (`docs/roadmap.md`) по факту завершения, если требуется.
- [X] T024 Коммит реализации на `src/` + тесты + заморозка (`add`+`commit` одной командой,
      сообщение `feat(017): приём зерна balances — миграция 0011, парсер, чтение, ретенция`;
      ссылка на заморозку). `push` — ТОЛЬКО после слова владельца. Дальше — гейты
      `verify + review` по свежей заморозке (мандат: предел три прогона, вердикты — файлы
      `docs/gates/017-*.md`; при `PASS` не правится ничего).

**Checkpoint**: инкремент готов к `/speckit-verify` + `/speckit-review` на свежей заморозке.

## Dependencies & Execution Order

### Phase Dependencies

```text
Phase 1 (T001–T002)
  └─▶ Phase 2 (T003–T009, порядок внутри жёсткий: T003→T004, T005–T007 после T004,
        T008–T009 после T003/T004)
        ├─▶ Phase 3 US1 (T010→T011→{T012,T013,T014}→T015)
        ├─▶ Phase 4 US2 (T016→T017)
        └─▶ Phase 5 US3 (T018→T019→T020)
              └─▶ Phase 6 (T021–T024, после ВСЕХ историй)
```

### Parallel Opportunities

- T012/T013/T014 — независимые файлы тестов после T010–T011.
- US2 (T016–T017) и US3 (T018–T020) параллельны друг другу и US1-хвосту: разные файлы
  (`queries.py` vs `retention.py`/`routers/capture.py`).
- T021 можно запускать после US1 (эталоны summary/detail от неё не зависят), но фиксируется
  число только в T022 после всего.

## Implementation Strategy

### MVP First

US1 (Phase 3) — единственная история, закрывающая исходный блокер (отказ `422 meta_invalid` у
соседей); US2/US3 — приёмка соседей и бюджет, выполняются после на том же фундаменте.

### Incremental Delivery

Фаза 2 сама по себе не меняет поведение (колонки nullable, CHECK расширен ветвью нового зерна —
существующие строки проходят); фазы 3–5 включают зерно послойно (приём → чтение → ретенция).
Откат окна целиком = откат миграции 0011 (guard не даст потерять данные balances).

### Остановка перед `/speckit-implement`

После коммита `tasks.md` окно ПРИОСТАНАВЛИВАЕТСЯ: печать
`⏸️ ПЕРЕКЛЮЧЕНИЕ: GLM-5.3 / medium — жду подтверждения владельца`
и ожидание. Основание: мандат окна (маршрут `high → medium`); уровень размышлений наследуют
субагенты, на гейтах он обязан быть `medium`. Умолчание на границе — закрыть окно: заморозка +
стартовый промпт следующей фазы (`docs/handoff/017-opening.md`,
`templates/phase-opening-prompt.md`) одним коммитом.
