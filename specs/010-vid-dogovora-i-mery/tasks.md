# Tasks: F9.1 — «Вид договора» как измерение и меры по показателю

**Input**: Design documents from `/specs/010-vid-dogovora-i-mery/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/measures-and-contract-type.md](contracts/measures-and-contract-type.md)

**Tests**: обязательны — этап `[Δ]` (изменение схемы и гранулы), конституция принцип III требует
golden-master на write-payload, принцип V — рабочий `downgrade`.

## Format: `[ID] [P?] [Story] Description`

- **[P]** — можно делать параллельно (разные файлы, нет зависимости от незавершённых задач)
- **[Story]** — к какой пользовательской истории относится (US1…US5 из spec.md)

---

## Phase 1: Setup

**Purpose**: убедиться, что проверки вообще исполнимы до правок (docker недоступен — работаем в venv)

- [X] T001 Прогнать базовую линию: `.venv/Scripts/python.exe -m pytest -q` и
      `.venv/Scripts/python.exe -m ruff check src tests` — зафиксировать, что до правок всё зелёное
      (иначе чужая красная проверка будет выглядеть как регрессия этапа)

---

## Phase 2: Foundational (блокирующие пререк­визиты)

**Purpose**: справочные сущности и объявление мер — родители FK и вход валидации; без них ни одна история
не реализуема

- [X] T002 Добавить модели `PlanContractType`, `PlanMeasure`, `PlanIndicatorMeasure` в
      `src/db/models.py` по §1–§3 data-model (паттерн локальных справочников `0002`;
      `PlanMeasure.code` — латиница = имя колонки регистра, `unit`, `is_additive`;
      у связки составной PK `(indicator_code, measure_code)`)
- [X] T003 Добавить в `src/db/models.py` четыре колонки `PlanOutputFact`: `contract_type_code`
      (NOT NULL, `server_default` «С покупателем», FK `fk_plan_output_fact_contract_type`),
      `revenue`/`margin` `Numeric(18,2)` nullable, `turnover_months` `Numeric(9,2)` nullable;
      `mass_g` → nullable
- [X] T004 Обновить в `src/db/models.py` `uq_plan_output_fact_version` (+ `contract_type_code`) и
      `ix_plan_output_fact_dims` (6 измерений + `load_batch_id`), имена сохранить
- [X] T005 Создать `src/app/planning/measures.py`: коды мер ↔ имена колонок регистра, диапазоны
      значений (все меры ≥ 0), `DEFAULT_CONTRACT_TYPE = "С покупателем"`, единицы и аддитивность
      как канон кода (данные — в БД, здесь только то, что нужно записи и сверке)
- [X] T006 Написать миграцию `migrations/versions/0006_contract_type_and_measures.py` по §8
      data-model: создание трёх таблиц + seed, пополнение `dict_plan_indicator` (+3) и
      `dict_plan_direction` (+«ОСП»), добавление колонок nullable, **бэкфилл явным `UPDATE`
      с проверкой `rowcount`**, доводка схемы (NOT NULL + `DEFAULT`, FK, `mass_g` nullable,
      замена уникального ключа и индекса) — ветка по диалекту: MS SQL прямые `ALTER`,
      SQLite `batch_alter_table` (research R1)
- [X] T007 Дописать в `0006` симметричный `downgrade` с предусловиями §8: остановка при `NULL` в
      `mass_g` и при виде договора ≠ «С покупателем»; удаление seed-значений с проверкой
      «на них никто не ссылается» (приём миграции `0003`)
- [X] T008 [P] Обновить канон справочников в `tests/fixtures_planning.py`: `DICT_CONTRACT_TYPES`,
      `DICT_MEASURES`, `DICT_INDICATOR_MEASURES`, `DICT_INDICATORS` (4), `DICT_DIRECTIONS` (9);
      добавить seed новых справочников в тестовую БД

**Checkpoint**: `alembic upgrade head` проходит на пустой SQLite; модели и миграция согласованы

---

## Phase 3: User Story 2 — уже загруженные планы остаются целыми (Priority: P1) 🎯 самое рискованное

**Goal**: изменение гранулы на таблице с данными не теряет и не размножает строки; откат работает.

**Independent Test**: наполнить БД строками по прежней схеме → `upgrade` → число строк не изменилось,
у всех «С покупателем» → `downgrade` → `upgrade`.

> Идёт первой из историй, хотя в spec она US2: остальные истории проверяются **после** миграции, а эта
> проверяет саму миграцию. Начинать с менее рискованного значило бы строить на непроверенном основании.

- [X] T009 [US2] Создать `tests/test_migration_0006_contract_type.py` по образцу
      `test_migration_0003_directions.py`: фикстура пустой SQLite + alembic-конфиг, явная `TARGET`
      (не `head`), проверка `down_revision == 0005`
- [X] T010 [US2] Тест **бэкфилла на данных**: до миграции вставить строки регистра по прежней схеме
      (через `0005`), затем `upgrade` → число строк то же, `contract_type_code` = «С покупателем»
      у всех, прочие поля и `mass_g` не изменились
- [X] T011 [US2] Тест `upgrade → downgrade → upgrade` на БД **с данными**: на каждом шаге сверять
      число строк и содержимое; после `downgrade` — прежний уникальный ключ (5 измерений) и
      отсутствие новых колонок/справочников
- [X] T012 [US2] Тест предусловий `downgrade`: строка с `NULL` в `mass_g` → остановка с внятной
      причиной; строка с «С давальцем» → остановка; данные при этом не тронуты
- [X] T013 [US2] Тест уникальности: две строки в одной версии, различающиеся только видом договора —
      допустимы; полный повтор кортежа шести измерений — отклоняется
- [X] T014 [P] [US2] Расширить `tests/test_schema_plan_output.py`: типы новых колонок в MS SQL-варианте
      (`DECIMAL(18,2)` / `DECIMAL(9,2)`), nullability `mass_g`, состав `uq_plan_output_fact_version`
      и `ix_plan_output_fact_dims`, наличие FK на `dict_plan_contract_type`
- [X] T015 [P] [US2] Тест согласованности источников правды: `measures.DEFAULT_CONTRACT_TYPE` совпадает
      со `server_default` модели/миграции; каждый код меры из seed соответствует колонке
      `plan_output_fact` и наоборот (иначе объявление и схема разъедутся молча)

**Checkpoint**: миграция обратима и не портит данные — можно строить прикладной слой

---

## Phase 4: User Story 1 — разрез по виду договора не теряется (Priority: P1)

**Goal**: шестое измерение проходит весь путь записи и чтения; дефолт подставляется и виден в аудите.

**Independent Test**: записать программно две строки, различающиеся только видом договора; прочитать их
как два факта; загрузить раскладку без вида договора и увидеть в логе подстановку дефолта.

- [X] T016 [US1] Добавить в `src/app/planning/models.py` поля `PlanOutputRow`: `contract_type_code`
      (`str | None = None`), `revenue`/`margin`/`turnover_months` (`Decimal | None = None`);
      `mass_g` → `Decimal | None` (значение по умолчанию, чтобы существующие вызовы парсера остались
      валидными)
- [X] T017 [US1] Расширить `DimensionIndex` и `load_dimension_index` в `src/app/planning/writer.py`:
      `contract_types: frozenset[str]`, `measures_by_indicator: Mapping[str, frozenset[str]]`
      (чтение `dict_plan_contract_type` и `plan_indicator_measure`)
- [X] T018 [US1] В `writer.build_write_payload`: валидация вида договора (reject-don't-map, в общий
      список претензий), подстановка `DEFAULT_CONTRACT_TYPE` при `None`, лог факта подстановки с
      числом строк; `contract_type_code` и четыре меры — в `facts` payload
- [X] T019 [US1] Обновить `queries.DIMENSION_COLUMNS` (+ `contract_type_code`) в
      `src/app/planning/queries.py` — окно правила «текущая версия»
- [X] T020 [US1] Добавить `contract_type_code` в `_batch_rows_statement`/`fetch_batch_rows`
      (`src/app/planning/queries.py`): шестое измерение обязано быть видно в строках версии, иначе
      два факта неотличимы от дубля (research R5); новые **меры** здесь НЕ добавляем — это F9.3
- [X] T021 [US1] Обновить golden-master `tests/golden/write_payload_annual.json` и
      `write_payload_operational.json` — осознанно, в этом же diff (принцип III)
- [X] T022 [P] [US1] Тесты записи в `tests/test_plan_output_load.py`: две строки, различающиеся только
      видом договора, записываются; полный дубль отклоняется целиком (0 строк, 0 записей журнала)
- [X] T023 [P] [US1] Тесты в `tests/unit/test_planning_writer.py`: неизвестный вид договора → отказ
      со перечислением метки; подстановка дефолта при отсутствии разреза + запись в лог (`caplog`)
- [X] T024 [P] [US1] Тест чтения в `tests/test_plan_output_batches.py`: строки версии отдают
      `contract_type_code`; правило «текущая версия» не схлопывает строки, различающиеся видом договора

**Checkpoint**: US1 и US2 вместе дают рабочую грануляцию — MVP этапа

---

## Phase 5: User Story 3 — меры объявлены данными и проверяются (Priority: P1)

**Goal**: строка несёт ровно свои меры; нарушение — отказ всей загрузки с внятным сообщением.

**Independent Test**: по каждому из четырёх показателей — строка со своими мерами проходит, строка с
чужой мерой отклоняется.

- [X] T025 [US3] Реализовать в `writer.build_write_payload` проверку INV-5: для показателя строки взять
      объявленные меры и сверить с фактически заполненными — лишние и недостающие собрать в **одно**
      сообщение вместе с остальными претензиями (FR-015), до обращения к БД
- [X] T026 [US3] Диапазонная проверка каждой присутствующей меры (≥ 0, 2 знака) в
      `src/app/planning/measures.py` + вызов из `writer`; сообщение называет меру и координату строки
- [X] T027 [US3] Отказ при показателе без объявленных мер и при строке без единой меры (edge cases spec)
- [X] T028 [P] [US3] Тесты в `tests/unit/test_planning_writer.py` по каждому показателю: «План остатков»
      с выручкой → отказ; «План продаж» без выручки → отказ; «План оборачиваемости» с массой → отказ;
      корректные наборы → проходят
- [X] T029 [P] [US3] Тест «все претензии за одну попытку»: файл с двумя разными нарушениями мер даёт
      одно сообщение с обоими
- [X] T030 [P] [US3] Тест чтения объявления: связка и признак аддитивности доступны из данных
      (`turnover_months.is_additive = 0`, остальные `1`)

**Checkpoint**: правило мер существует как проверка, а не как соглашение

---

## Phase 6: User Story 4 — сверка знает меры (Priority: P2)

**Goal**: допуск контрольной суммы выбирается по мере; ключи сверки содержат шестое измерение.

**Independent Test**: чистые функции допуска и индексации на подготовленных числах, без БД и файлов.

- [X] T031 [US4] Параметризовать `reconciliation.tolerance` мерой (`src/app/planning/reconciliation.py`):
      минимум и цена знака берутся из объявления меры; действующее правило массы не меняется
- [X] T032 [US4] Добавить `contract_type_code` в `RegistryRow` и в ключ индекса
      `_index_registry_rows`/сравнения построчной сверки (`src/app/planning/reconciliation.py`) —
      иначе вторая строка перезаписывает первую в словаре (research R5)
- [X] T033 [P] [US4] Тесты в `tests/unit/test_planning_reconciliation.py`: допуск по мере (включая
      равенство чисел сегодня и независимость правил друг от друга), ключи с шестым измерением
- [X] T034 [P] [US4] Тест регрессии сверки плана выпуска: существующие сценарии
      `tests/test_plan_output_reconcile.py` проходят без изменения ожиданий

---

## Phase 7: User Story 5 — справочные значения заведены (Priority: P2)

**Goal**: состав справочников после миграции — ровно ожидаемый; прежние значения не переименованы.

**Independent Test**: чтение справочников после `upgrade`.

- [X] T035 [P] [US5] Тесты состава в `tests/test_migration_0006_contract_type.py`:
      `dict_plan_contract_type` = 2, `dict_plan_measure` = 4, `plan_indicator_measure` = 6,
      `dict_plan_indicator` = 4, `dict_plan_direction` = 9 (включая «ОСП»)
- [X] T036 [P] [US5] Тест «прежние значения не тронуты»: `ОПТ заявки`/`ОПТ остатки` и шесть остальных
      направлений на месте, «План выпуска» не переименован
- [X] T037 [P] [US5] Тест соответствия канона тестов и миграции (как
      `test_dictionary_after_migrations_matches_test_canon` в `0003`): seed `0006` == канон
      `tests/fixtures_planning.py`

---

## Phase 8: Polish — контракт и завершение

- [X] T038 Обновить публичный контракт `specs/001-registr-plan-vypuska/contracts/register-contract.md`
      до **v1.2.0** по §1 и §5 дельты (`contracts/measures-and-contract-type.md`): §1–§4, §6 инварианты,
      §7 история версий
- [X] T039 Обновить `specs/001-registr-plan-vypuska/data-model.md`: шестое измерение, четыре меры,
      единицы и валюта, новый уникальный ключ и индекс, ссылка на миграцию `0006`
- [X] T040 [P] Обновить `docs/consumer-guide.md` — раздел о чтении регистра: шестое измерение, `NULL`
      в мере ≠ ноль, неаддитивность оборачиваемости
- [X] T041 [P] Обновить `CLAUDE.md` (карта кода: `src/app/planning/measures.py`) и добавить в «Грабли»
      запись о `DROP CONSTRAINT`/`ALTER COLUMN` на SQLite против MS SQL, если она подтвердится на прогоне
- [X] T042 Финальный прогон: `pytest -q` + `ruff check src tests` целиком, зелёные
- [X] T042a Побочная находка этапа (исправлена): `fileConfig()` в `migrations/env.py` отключал
      логгеры приложения (`disable_existing_loggers=True` по умолчанию), из-за чего проверка
      INV-6 падала только в полном прогоне. Плюс ключ «дубля внутри файла» в `parser.py`
      расширен шестым измерением — иначе F9.2 отклонял бы законные строки плана продаж
- [X] T043a `/speckit-verify` (Opus) — PASS по FR-001…FR-023. Закрыты находки гейта: M2 (тест
      согласованности `layouts.MASS_MAX` ↔ `measures.MEASURE_RANGE`), M3 (подставленный дефолт
      сверяется со справочником), L1 (недостающая мера у второго показателя), L2 (меры в payload
      собираются по `MEASURE_CODES`, не хардкодом). **Блокер гейта**: в рабочем дереве в
      `docs/consumer-guide.md:19` оказался открытый пароль `fin_plan_ro` (правка не из этого
      этапа; в `HEAD` там placeholder) — строка возвращена к формулировке `HEAD`, ротация пароля
      остаётся за архитектором
- [X] T043b `/speckit-review` (Opus) — было ДВА must-fix, оба исправлены:
      M1 — `downgrade` упал бы на MS SQL: `alter_column(server_default=…)` создаёт БЕЗЫМЯННЫЙ
      default-констрейнт, который держит колонку; добавлен `mssql_drop_default=True` (на SQLite
      этот путь не исполняется вовсе — колонка снимается пересборкой таблицы);
      M2 — `downgrade` молча удалял значения новых мер: строка «Плана продаж» с дефолтным видом
      договора проходила прежние предусловия; добавлена проверка «в снимаемой колонке нет
      значений» + тест-близнец.
      should-fix: S1 (все предусловия отката — до первого DDL), S2 (мёртвые константы допуска
      убраны), S3 (единицы/аддитивность живут только данными), S4 (комментарий про выгрузку),
      S6 (причина `elif` — NaN), N1.
- [ ] T043c Коммит и push в `origin/main` (файлы чужого этапа — F8.2/F8.3 task-specs — НЕ стейджим)

---

## Dependencies

```text
Phase 1 (T001)
   ↓
Phase 2 (T002…T008)  ← блокирует всё
   ↓
Phase 3 US2 (T009…T015)   миграция и её обратимость — основание для остального
   ↓
Phase 4 US1 (T016…T024)   ─┬─ US1 и US3 правят один файл (writer.py) → последовательно
Phase 5 US3 (T025…T030)   ─┘
   ↓
Phase 6 US4 (T031…T034)   независима от US3 по файлам (reconciliation.py) → можно параллельно с Phase 5
Phase 7 US5 (T035…T037)   только тесты, можно параллельно с Phase 5/6
   ↓
Phase 8 (T038…T043)
```

**Внутри фаз**: задачи с `[P]` — разные файлы, идут параллельно. Задачи без `[P]` в Phase 2 и Phase 4/5
трогают `src/db/models.py` и `src/app/planning/writer.py` соответственно — только последовательно.

## Implementation Strategy

**MVP этапа** = Phase 2 + Phase 3 (US2) + Phase 4 (US1): гранула изменена, данные целы, разрез пишется и
читается. В этом состоянии этап уже имеет смысл: F9.2 может начинать разбор.

**Полный объём** добавляет US3 (проверка мер — то, без чего правило остаётся фольклором), US4 (правила
сверки для F9.2) и US5 (справочные значения).

**Порядок, который нельзя менять**: миграция проверяется до прикладного слоя, а контракт (Phase 8)
обновляется последним — по фактически реализованной схеме, а не по замыслу.
