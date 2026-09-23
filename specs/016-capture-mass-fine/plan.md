# Implementation Plan: Мера «масса в чистоте» в регистре захвата

**Branch**: `016-capture-mass-fine` (main форка, прямой push — см. `docs/process/planning-handoff.md` §3)

**Date**: 2026-09-23

**Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/016-capture-mass-fine/spec.md`

## Summary

Расширить контракт регистра захвата (F8.1/F8.2/F8.3) новой мерой `mass_fine_g`, которую считает
ФинПлан и кладёт в слепок построчно, плюс контрольной суммой `checksum_mass_fine_g` на версии и в
аудите удаления. Технический узел фичи — не схема (одна ADD COLUMN), а **обратная совместимость
позиционного CSV-контракта**: заголовок набора строк сегодня проверяется точным равенством
фиксированному кортежу колонок (`csv_reader._read_header`), поэтому «необязательное поле» не может
быть выражено как в JSON (просто отсутствующий ключ) — приём обязан принимать ДВА валидных
заголовка на гранулярность: прежний (9/17 колонок) и расширенный (10/18, `mass_fine_g` после
`mass_g`). Решение — Phase 0, research.md §1.

## Technical Context

**Language/Version**: Python 3.13 (пиннутый в CI); `greenlet` ставится вручную для async SQLAlchemy
на этой версии.

**Primary Dependencies**: FastAPI, SQLAlchemy 2.0.36 (async, `mssql+aioodbc`), alembic 1.13.3,
Pydantic (только для параметров запроса роутера; доменные типы захвата — `dataclass`, не `BaseModel`
— см. research.md §4).

**Storage**: MS SQL (`app_fin_plan_db`, Enterprise Edition, схема только через alembic); тесты — на
встраиваемой БД (SQLite) для механики, кросс-диалектных мест не воспроизводит (см. «Ограничения»
мандата и `docs/pitfalls.md`).

**Testing**: pytest 8.3.3, `ruff check` 0.7.1. Докера в этой сессии нет — прогон в venv с пиннутыми
версиями CI (мандат окна, раздел «Ограничения»).

**Target Platform**: Linux-контейнер сервиса (`fin-plan`), MS SQL Server 2019 Enterprise.

**Project Type**: web-service (backend FastAPI + SQLAlchemy; фронтенд `web/` этой фичи не касается).

**Performance Goals**: без изменений относительно F8.1 — недельная публикация (до 150 000 строк) в
одной транзакции, ориентир 10–30 c (контракт `capture-load-endpoint.md` §8); новая мера добавляет
одну колонку к уже потоковому разбору, изменения профиля не ожидается.

**Constraints**: см. мандат — докера нет, SQLite не воспроизводит MS SQL, таблицы под миграцией не
пусты (185 091 строка на дату ADR-0006) и несут LOB-колонки (`ONLINE = ON` — граблю см. ниже).
Контракт двусторонний: старый payload (без `mass_fine_g`) обязан приниматься неизменно.

**Scale/Scope**: одна мера, три таблицы (`capture_row`, `capture_batch`, `capture_purge_item`), шесть
слоёв (миграция; модели/типы; приём+чексумма; исполнение удаления; чтение; контракт+тесты+golden).

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

- **Принцип I (схема — контракт; регистр-потребитель).** Добавление меры/ресурса к регистру,
  принадлежащему потребителю (ФинПлан), — MINOR при выполнении обоих условий v1.2.1: (а)
  существующие строки не меняют смысла — `NULL` у всех 185 091 существующих строк остаётся
  единственным значением; (б) потребители уведомлены ДО первой загрузки, где мера принимает
  непустое значение. **Условие (б) — релизный гейт этой фичи**, а не последующая работа.
  **Уточнение при реализации (T041):** уведомление для API-контракта регистра захвата — это
  история версий внутри самих файлов `specs/008-.../contracts/*.md` и `capture-purge-endpoints.md`
  (обновлены на этой же Phase 1), а НЕ `docs/consumer-guide.md` — тот документ адресован
  потребителям планового регистра по прямому SQL (сам принцип I называет это условие явно),
  и к регистру захвата, читаемому/пишемому через HTTP API, не относится. PASS при условии, что
  обновление контрактных документов входит в состав задач планирования (сделано, не отложено).
- **Принцип II (единый путь записи).** Не затрагивается — эндпоинт приёма и путь удаления остаются
  единственными писателями; новых путей записи фича не вводит. PASS.
- **Принцип III (безопасность записи).** Транзакционность и идемпотентность приёма не меняются
  структурно — новая мера входит в уже существующую структурную сверку (`_verify_structure`) и в
  уже существующее сравнение при идемпотентном повторе (`_resolve_existing`), симметрично `mass_g`
  (research.md §1, §2). Аудит удаления сохраняет контрольную сумму (FR-009) — прямое требование
  принципа. `[Δ]`-путь записи (приём и исполнение удаления) MUST быть прикрыт golden-master —
  `tests/golden/capture_write_payload_*.json` обновляются, а не заменяются одним новым файлом (both
  старая и новая форма — см. tasks). PASS.
- **Принцип IV (сверка с источником).** Неприменим буквально (это не Excel-загрузка), но дух
  сохранён: структурная сверка `meta` против `rows` (`_verify_structure`) расширяется третьей парой
  без ослабления точности сравнения (без допуска). PASS.
- **Принцип V (миграция; одна БД).** Единственная новая миграция alembic, ветвится по диалекту там,
  где нужно (см. research.md §3 по поводу `ONLINE = ON` — в этой миграции реально не требуется, но
  решение зафиксировано явно, а не по умолчанию). `upgrade → downgrade → upgrade` — автотестом.
  PASS.
- **Принцип VI (идентичность).** Не затрагивается. PASS.
- **Принцип VII (секреты).** Не затрагивается. PASS.

Нарушений, требующих раздела «Complexity Tracking», не выявлено — раздел ниже пуст осознанно.

**Пере-проверка после Phase 1 (data-model.md, research.md, контракты)**: дизайн не добавил ни одного
нового пути записи, ни одной новой миграции сверх заявленной, ни одного отступления от
транзакционности/идемпотентности — расширение уже существующих точек сравнения (`_verify_structure`,
`_resolve_existing`) без новых кодов ошибок (research.md §4) держит принцип III в силе без
исключений. Единственное условие, которое остаётся ЗАДАЧЕЙ (а не уже выполненным фактом) —
обновление `docs/consumer-guide.md` до первой боевой загрузки с непустой мерой (принцип I, условие
«б») — перенесено в tasks.md как обязательный пункт, не «по возможности». PASS подтверждён.

## Project Structure

### Documentation (this feature)

```text
specs/016-capture-mass-fine/
├── plan.md              # этот файл
├── research.md          # Phase 0 — решения по CSV-совместимости, чексуммам, fingerprint
├── data-model.md         # Phase 1 — изменения схемы и доменных типов
├── quickstart.md         # Phase 1 — сценарий ручной проверки на бою
└── tasks.md              # Phase 2 (/speckit-tasks, отдельная команда)
```

**Контракты правятся НА МЕСТЕ, не копируются в `016/contracts/`** — по образцу F8.2/F8.3: владеющая
фичей директория несёт живой документ с историей версий внутри самого файла.

```text
specs/008-registr-zahvata-vyborki/contracts/
├── capture-csv-format.md       # 1.0.0 → 1.1.0 (сделано на Phase 1)
├── capture-load-endpoint.md    # 1.0.0 → 1.1.0 (сделано на Phase 1)
└── capture-read-endpoints.md   # 1.1.0 → 1.2.0 (сделано на Phase 1)

specs/009-retenciya-registra-zahvata/contracts/
└── capture-purge-endpoints.md  # 1.0.0 → 1.1.0 (сделано на Phase 1)
```

### Source Code (repository root)

```text
src/
├── app/
│   ├── capture/
│   │   ├── models.py      # CaptureMeta, CaptureAccepted, CaptureVersionSnapshot, PurgeCandidate,
│   │   │                  # parse_capture_meta, _parse_checksum → + optional-вариант
│   │   ├── csv_reader.py  # COLUMNS_SUMMARY/_DETAIL(_EXTRA), CaptureRowReader — заголовок,
│   │   │                  # разбор строки, накопление checksum_mass_fine_g
│   │   ├── writer.py      # build_batch_values, _verify_structure, _resolve_existing
│   │   ├── purge.py       # _item_values (аудит удаления)
│   │   ├── retention.py   # CaptureVersionSnapshot — сборка из CaptureBatch (два места)
│   │   └── queries.py     # batch_to_jsonable, row_to_jsonable
│   └── routers/
│       └── capture.py     # _accepted_to_jsonable
└── db/
    └── models.py           # CaptureRow.mass_fine_g, CaptureBatch/CapturePurgeItem.checksum_mass_fine_g

migrations/versions/
└── 0010_capture_mass_fine.py   # новая ревизия (Revises: 0009_capture_hygiene)

tests/
├── test_migration_0010_capture_mass_fine.py   # состав колонок, upgrade→downgrade→upgrade
├── test_capture_schema.py                     # + типы/nullable новых колонок
├── test_capture_load.py                       # + приём с мерой / без меры / расхождение
├── test_capture_read.py                       # + чтение отличает значение от NULL
├── test_capture_purge_delete.py               # + перенос checksum_mass_fine_g в аудит
├── test_capture_purge_audit.py                # (при необходимости — аудит по заполненной версии)
└── golden/
    ├── capture_write_payload_detail.json      # + вариант с mass_fine_g (существующий — legacy)
    └── capture_write_payload_summary.json     # + вариант с mass_fine_g (существующий — legacy)

docs/
├── consumer-guide.md                          # + мера, история версий контракта (принцип I, б)
└── adr/0006-mass-fine-v-registre-zahvata.md   # уже принят, не меняется этим шагом
```

**Structure Decision**: изменения укладываются в существующий пакет `src/app/capture/` и
`src/db/models.py` — новых модулей фича не заводит. Новая alembic-ревизия `0010_capture_mass_fine`
цепляется к `0009_capture_hygiene` (последняя ревизия этого же регистра).

## Complexity Tracking

*(пусто — нарушений принципов, требующих обоснованного отступления, не выявлено; см. Constitution
Check выше)*
