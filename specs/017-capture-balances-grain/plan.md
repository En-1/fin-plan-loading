# Implementation Plan: Приём зерна `balances` в регистр захвата

**Branch**: `017-capture-balances-grain` (main форка, прямой push — см. `docs/process/planning-handoff.md` §3)

**Date**: 2026-11-13

**Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/017-capture-balances-grain/spec.md`

## Summary

Расширить регистр захвата (F8.1/F8.2/F8.3/F8.4) третьей гранулярностью `balances` — товарные
остатки этапа 4 ФинПлана. Приём, чтение и ретенция идут существующими протоколами без изменения
их контракта; новое зерно несёт 5 nullable-колонок `capture_row`, снятие NOT NULL с
`channel`/`analytic_*` (компенсируется третьей ветвью CHECK формы строки, миграция 0011) и третий
пер-гранулярный лимит ретенции. Технических узла два: (а) механика «мера не объявлена» — провод
balances несёт колонку `mass_fine_g` с пустыми ячейками при не-объявленной мере, а текущий
аккумулятор стартует от наличия колонки в заголовке (находка соседей §7.3: их первый publish
получил бы `checksum_mismatch`); (б) расширение доверенного CHECK на живой таблице ~185 тыс.
строк без изменения гарантий существующих зерн. Решения — research.md §1–§7.

## Technical Context

**Language/Version**: Python 3.13 (пиннутый в CI); `greenlet` ставится вручную для async
SQLAlchemy.

**Primary Dependencies**: FastAPI, SQLAlchemy 2.0.36 (async, `mssql+aioodbc`), alembic 1.13.3,
Pydantic (только параметры роутера; доменные типы захвата — `dataclass`, как и в F8.4).

**Storage**: MS SQL (`app_fin_plan_db`, Enterprise; схема только через alembic, П2). Тесты —
SQLite для механики; **SQLite не воспроизводит MS SQL** (грабля канона) — CHECK и DDL миграции
дополнительно проверяются компиляцией под `mssql.dialect()` (research.md §5).

**Testing**: pytest 8.3.3, `ruff check` 0.7.1. Докера нет — venv с пиннутыми версиями CI
(мандат, «Ограничения»). Прогон: `pytest -q` одним числом (база + новые), `skip` поимённо.

**Target Platform**: Linux-контейнер сервиса `fin-plan`, MS SQL Server 2019 Enterprise.

**Project Type**: web-service (backend FastAPI + SQLAlchemy; фронтенд фичи не касается).

**Performance Goals**: протокол не меняется — потоковый разбор, порции 5000, одна транзакция.
Тело balances (факт 346 516 строк) крупнее недельного detail (50–150 тыс.) в 2–7 раз, но под
потолком приёма (1 000 000) и ориентиром ночного окна; замер на живом прогоне — приёмка соседей,
не этого окна.

**Constraints**: таблицы под миграцией не пусты (~185 тыс. строк, число — read-only `mssql`
перед реализацией); LOB-грабля 10635 к миграции неприменима (нет UPDATE/REBUILD — зафиксировано
явно); контракт двусторонний: поведение существующих зерн не меняется ни на бит (golden-регресс).

**Scale/Scope**: 5 колонок + 3 nullability-изменения + 1 CHECK (замена); ~6 слоёв (миграция;
модели; парсер+мера; чтение; ретенция; контракты+тесты+golden).

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

- **Принцип I (схема — контракт; регистр-потребитель).** Добавление нового ЗЕРНА (не измерения к
  существующему) к регистру, принадлежащему потребителю, — аддитивное MINOR: существующие
  потребители `summary`/`detail` не замечают ни одного поля; строки balances на бою нет, смысл
  существующих данных не меняется. Уведомление потребителей — MINOR-бампы владеющих контрактов
  `008/009` с историей версий (research.md §8) — входит в задачи этого окна и выполняется ДО
  первой боевой загрузки balances (условие «б» v1.2.1 — релизный гейт). Бизнес-смысл строк
  зерна — владение ФинПлана (§6.5 ТЗ): сервис проверяет только структуру. `docs/consumer-guide.md`
  не трогается — уточнение T041 фичи 016: он про плановый регистр по прямому SQL. PASS.
- **Принцип II (единый путь записи).** Не затрагивается: эндпоинт приёма остаётся единственным
  писателем; новых путей записи нет. PASS.
- **Принцип III (безопасность записи).** Транзакционность/идемпотентность приёма не меняются
  структурно: balances входит в существующие `_verify_structure` (пара `None == None` по
  не-объявленной мере) и `_resolve_existing`. Ретенция — по опубликованному правилу, метаданные
  и суммы сохраняются, аудит не тронут. `[Δ]`-путь записи прикрыт golden-master: новый эталон
  balances + регресс существующих эталонов без правок ожиданий (SC-004/SC-005). Откат миграции
  отказывает при живых данных balances, а не теряет их (FR-003). PASS.
- **Принцип IV (сверка с источником).** Дух сохранён: структурная сверка `meta` против `rows`
  расширяется только формой (третья гранулярность), точность сравнений не ослабляется. PASS.
- **Принцип V (миграция; одна БД).** Единственная новая ревизия `0011_capture_balances`,
  обратимая, с явным guard на откат; приложение миграции не накатывает. Ветвление по диалекту —
  по канону 0009; грабля 10635 рассмотрена и неприменима (research.md §5). PASS.
- **Принцип VI (идентичность).** Не затрагивается: новых эндпоинтов нет, существующие защищены
  гардом роутера. PASS.
- **Принцип VII (секреты).** Не затрагивается. PASS.

Нарушений, требующих Complexity Tracking, нет.

**Пере-проверка после Phase 1 (research.md, data-model.md, контракты):** дизайн не добавил путей
записи, миграций сверх одной, эндпоинтов и кодов ошибок (отказы — существующие
`meta_invalid`/`header_mismatch`/`row_invalid`/`checksum_mismatch` и 409-семантика).
Осознанные ограничения, не отступления от принципов: (а) `balances_limit` не пишется в журнал
прогона — мандат закрывает purge/аудит от правок; точка расширения — backlog (research.md §7);
(б) `ROW_COUNT_MAX = 1 000 000` покрывает факт 346 516 и ориентир ~1 млн. PASS подтверждён.

## Project Structure

### Documentation (this feature)

```text
specs/017-capture-balances-grain/
├── plan.md              # этот файл
├── research.md          # Phase 0 — решения §1–§8 (заголовок/мера, NULL-политика, CHECK,
│                       #         миграция, чтение, ретенция+журнал, контракты)
├── data-model.md        # Phase 1 — схема, константы, правила валидации, форма по зернам
├── quickstart.md        # Phase 1 — ручная проверка на тестовом контуре
└── tasks.md             # Phase 2 (/speckit-tasks, отдельная команда)
```

Контракты правятся НА МЕСТЕ (по образцу F8.4/016 — владеющая фича несёт живой документ):

```text
specs/008-registr-zahvata-vyborki/contracts/
├── capture-csv-format.md       # 1.1.0 → 1.2.0 (§3.5 balances; сделано на Phase 1)
├── capture-load-endpoint.md    # 1.1.0 → 1.2.0 (зерна, объёмы; сделано на Phase 1)
└── capture-read-endpoints.md   # 1.2.0 → 1.3.0 (колонки ответа по зерну; сделано на Phase 1)

specs/009-retenciya-registra-zahvata/contracts/
└── capture-purge-endpoints.md  # 1.1.0 → 1.2.0 (balances_limit, limits.balances; Phase 1)
```

### Source Code (repository root)

```text
src/
├── app/
│   ├── config.py             # + capture_retention_balances_limit = 6
│   ├── capture/
│   │   ├── models.py         # GRAIN_BALANCES/GRAINS; PurgePlan/PurgeOutcome.balances_limit;
│   │   │                     # validate_purge_params + balances_limit
│   │   ├── csv_reader.py     # COLUMNS_BALANCES, HEADER_VARIANTS, MASS_FINE_DECLARED_BY_GRAIN,
│   │   │                     # REF_COLUMNS/TEXT_LIMITS/REQUIRED_TEXT/NULLABLE_TEXT,
│   │   │                     # _read_header (аккумулятор от объявления), _build_row (balances)
│   │   ├── queries.py        # RESPONSE_COLUMNS_BY_GRAIN; row_to_jsonable одним циклом
│   │   └── retention.py      # plan_retention: третий проход цикла
│   └── routers/
│       └── capture.py        # RetentionRequest.balances_limit; limits.balances; GrainParam
└── db/
    └── models.py             # CaptureRow: +5 колонок, channel/analytic_* → nullable,
                              # CheckConstraint — расширенный текст

migrations/versions/
└── 0011_capture_balances.py  # новая ревизия (Revises: 0010_capture_mass_fine)

tests/
├── fixtures_capture.py                        # make_row/make_capture для balances
├── unit/test_capture_csv_reader.py            # + заголовок/ячейки balances, мера, NULL-текст
├── unit/test_capture_payload.py               # + golden write-payload balances
├── golden/capture_write_payload_balances.json # новый эталон (образец соседей)
├── test_capture_load.py                       # + 201/200/409/422-семантика balances
├── test_capture_read.py                       # + чтение balances (NULL wh_type_rest, ключи)
├── test_capture_retention.py                  # + план трёх зерн, изоляция лимита
├── test_capture_schema.py                     # + колонки/nullable/CHECK в моделях
├── test_migration_0011_capture_balances.py    # up-down-up, CHECK-формы, guard отката,
│                                              # компиляция под mssql.dialect()
└── (существующие golden'ы summary/detail — без правок ожиданий)

docs/
└── backlog.md                                 # строка: колонка balances_limit в журнале прогона
```

**Structure Decision**: изменения укладываются в существующие пакеты `src/app/capture/`,
`src/app/routers/`, `src/db/` — новых модулей фича не заводит. Ревизия `0011` цепляется к
`0010_capture_mass_fine`. Purge (`src/app/capture/purge.py`) и аудит — не трогаются (мандат).

## Complexity Tracking

*(пусто — нарушений принципов, требующих обоснованного отступления, не выявлено; см. Constitution
Check выше)*
