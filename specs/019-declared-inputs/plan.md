# Implementation Plan: Регистр объявленных входов — ядро (Ш6.1)

**Branch**: `019-declared-inputs` | **Date**: 2026-11-17 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/019-declared-inputs/spec.md`

## Summary

Ядро регистра объявленных входов по ADR-0005: три таблицы (заголовок версии, строки,
аудит правок), миграция 0013, write-API `POST /declared-inputs/load` (абсолют,
происхождение, две ссылки Р-3, идемпотентность по `client_ref`, `409 stale_basis`),
read-API (`batches`, `batches/rows`, `current`, `audit`) и golden-master write-payload.
Три открытых вопроса ADR закрыты спекой (FR-030/031/032) по рекомендациям брифа.

## Technical Context

**Language/Version**: Python 3.13 (venv, версии CI; докера нет)

**Primary Dependencies**: FastAPI, SQLAlchemy 2 (async), alembic, pydantic v2; новых
зависимостей нет.

**Storage**: MS SQL `app_fin_plan_db` (миграция 0013; SQLite в тестах ≠ MS SQL — DDL/CHECK
компилируются под `mssql.dialect()`).

**Testing**: pytest (база 788 зелёных + новые; 11 deselected = slow); golden-master
write-payload по образцу `tests/golden/capture_write_payload_*`; миграционные тесты
up→down→up + сведение литералов; ruff чист.

**Target Platform**: контур `fin-plan` (upstream через MR оператором).

**Project Type**: web-service (FastAPI), домен без FastAPI (`app.declared_inputs`).

**Performance Goals**: пачки до сотен строк, разовый ручной ввод; OLTP-нагрузки нет.

**Constraints**: транзакционность «всё или ничего»; отказ — регистр нетронут; пишет только
сервис (принцип II); регистр захвата/plan-output не меняются (read-only ссылки).

**Scale/Scope**: регистр пуст, потребителей нет; проектируется под Э2 (десятки правок/мес).

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Принцип | Статус | Как соблюдён |
|---|---|---|
| I. Схема — контракт | ✅ | новый ресурс `declared-inputs` — новый контракт v1.0.0 (research §8); измерения/меры объявлены до первой строки; NULL-политика аудита (`old_mass_g` NULL = первой правки не было) описана до появления строк; `contracts/declared-inputs-api.md` |
| II. Единый путь записи | ✅ | пишет только сервис через новый write-API; правки capture/plan-output — только read-only (`current`, stale-проверки — SELECT) |
| III. Write-safety | ✅ | транзакционность, идемпотентность (`client_ref` UNIQUE), аудит (кто/когда/старое/внешняя ссылка), без тихой перезаписи (история append-only; откат — новой правкой), golden на write-payload; удаления нет вовсе |
| IV. Сверка с источником | ✅ | источник — человек: `row_count` сверяется с фактически вставленными строками; расхождение → отказ, не тихий успех |
| V. Схема — миграцией | ✅ | только alembic 0013, обратима, downgrade с защитой от потери (канон 0011); приложение не мигрирует при старте |
| VI. Идентичность внешняя | ✅ | гард `current_user` на роутере, `RequiredUser` на write; автора — из токена |
| VII. Секретов нет | ✅ | новых секретов не появляется |

Нарушений нет; Complexity Tracking пуст.

## Project Structure

### Documentation (this feature)

```text
specs/019-declared-inputs/
├── plan.md              # этот файл
├── research.md          # Phase 0: техника (идемпотентность, stale, схема, миграция)
├── data-model.md        # Phase 1: три таблицы, валидация, состояния
├── quickstart.md        # Phase 1: ручная проверка
├── contracts/
│   └── declared-inputs-api.md  # REST-контракт v1.0.0
└── tasks.md             # Phase 2 (/speckit-tasks)
```

### Source Code (repository root)

```text
src/
├── app/
│   ├── declared_inputs/          # домен: БД есть, FastAPI нет
│   │   ├── __init__.py
│   │   ├── models.py             # константы, доменные ошибки, парсеры
│   │   ├── writer.py             # build_declared_payload (чистая), publish_declared
│   │   └── queries.py            # current_value, чтение версий/строк/аудита
│   └── routers/
│       └── declared_inputs.py    # тонкий адаптер; включён в app.main с гарда
├── db/
│   └── models.py                 # + DeclaredInputBatch/Row/Audit
migrations/versions/
    └── 0013_declared_inputs.py   # три CREATE TABLE + индексы, обратимая
tests/
├── test_migration_0013_declared_inputs.py
├── test_declared_inputs_write.py     # приём, идемпотентность, stale, отказы, нетронутость
├── test_declared_inputs_read.py      # batches, rows, current, audit
└── golden/
    └── declared_inputs_write_payload_*.json
```

**Structure Decision**: копия раскладки `app.capture` (домен/роутер/тесты/golden) —
проверенный шаблон проекта; новый домен не импортирует FastAPI.

## Complexity Tracking

> Пусто: нарушений конституции нет.
