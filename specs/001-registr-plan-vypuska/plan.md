# Implementation Plan: Модель регистра «План выпуска» и контракт v1

**Branch**: `001-registr-plan-vypuska` | **Date**: 2026-07-29 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/001-registr-plan-vypuska/spec.md`

> **Дизайн-only фича (📐).** Этот план НЕ порождает код или DDL. Его «реализация» —
> **проектные артефакты** ([research.md](research.md), [data-model.md](data-model.md),
> [contracts/](contracts/), [quickstart.md](quickstart.md)), которые становятся входом для
> F2 (миграции), F3 (парсинг), F4 (запись). Изменений в `src/` и `migrations/` быть не должно;
> хук `guard-src` не снимается. `/speckit-implement` для этой фичи не запускается.

## Summary

Зафиксировать контракт v1 регистра сведений «План выпуска»: схему (натуральный ключ = 5 измерений
`period`/`indicator`/`plan_kind`/`direction`/`analytic_group` + ресурс `mass_g`, расширяемо под доп.
ресурсы), опорные справочники измерений с решением reuse-first (`analytic_group` — локальное зеркало
источника `bigsoft5_bi_storage`, остальные — локальные), модель журнала загрузок `load_batch` c
append-only версионированием (`текущий = max(loaded_at)`, откат = корректирующая версия), контракт-правила
парсинга (агрегаты не грузим, год-параметр, масса 2 знака, оперативный → `direction=«Итого»`) и правила
версионирования контракта (MINOR/MAJOR). Точка входа записи (для F3/F4) — endpoint `POST /plan-output/load`.

Технический подход синтезирован из существующего скелета сервиса (SQLAlchemy 2.0 async, alembic,
NVARCHAR, паттерн справочника `id`+`code`+`is_active`+`TimestampMixin`) и разведки источников измерений
(память `fin-plan-loader-stage1-model`, `docs/skeleton-map.md`).

## Technical Context

**Language/Version**: Python 3.12 (проектируем под существующий скелет; кода в этой фиче не пишем).

**Primary Dependencies**: FastAPI 0.115, SQLAlchemy 2.0 (async, aioodbc) / pyodbc (alembic), alembic 1.13,
pydantic 2.9. **Новых зависимостей фича не вводит.** Excel-парсер (openpyxl/иное) — решение этапа F3.

**Storage**: MS SQL Server (`app_fin_plan_db`), одна БД на сервис. Текстовые поля — NVARCHAR (Unicode).

**Testing**: pytest на in-memory SQLite (как в текущих тестах); для F1 — тестов кода нет (дизайн-only).
Проверка фичи — ревью документа против конституции и образцов Excel + гейты `/speckit-verify`/`review`.

**Target Platform**: Linux-контейнер (сервис за Traefik); загрузка — HTTP-endpoint под JWT-гардом.

**Project Type**: web-service (FastAPI backend + React SPA); данная фича — модель данных backend.

**Performance Goals**: N/A для дизайн-фичи. Ориентир этапа записи — разовая загрузка планового файла
(единицы-десятки тысяч строк), не высоконагруженный путь.

**Constraints**: Дизайн-only (без правок `src/`/`migrations/`); натуральный ключ = кортеж 5 измерений
(не `code`); FK на `analytic_group` через границу серверов невозможен (зеркало по `Код`); принципы
конституции I/II/III/V обязательны; модель зафиксирована оператором и не переоткрывается.

**Scale/Scope**: Регистр одного показателя («план выпуска»), ~10 аналитических групп × 8 направлений ×
12 месяцев × 2 вида плана × N версий загрузки. Стартовый ресурс один (`mass_g`).

## Constitution Check

*GATE: пройти до Phase 0, перепроверить после Phase 1.* Конституция v1.1.0.

| Принцип | Требование к F1 | Статус (до Phase 0) |
|---|---|---|
| **I. Схема — контракт** | Состав измерений (натур. ключ) + ресурсов фиксируется как версионируемый контракт; поля обобщённые; reuse-first с обоснованием | ✅ Цель фичи; правила версионирования и таблица обоснований — в артефактах |
| **II. Единый путь записи** | Точка входа записи — через сервис; потребители read-only | ✅ Endpoint `POST /plan-output/load` под сервисом (Q2); read-путь вне скоупа |
| **III. Write-safety (NON-NEGOTIABLE)** | Транзакционность, идемпотентность (детерминированная версия), аудит/версии, без тихой перезаписи, откат | ✅ Модель `load_batch` append-only + `max(loaded_at)` + откат корректирующей версией — проектируется |
| **IV. Сверка с источником** | Отбраковка агрегатов и правила отказа без частичной записи как контракт для F3/F5 | ✅ Контракт-правила парсинга фиксируются; сама сверка — F5 |
| **V. Схема — только миграцией; одна БД** | F1 схему НЕ меняет; DDL — в F2 | ✅ Дизайн-only, `guard-src` не снимается |
| **VI. Идентичность/защита по умолчанию** | Endpoint под `current_user` по умолчанию | ✅ Зафиксировано в контракте точки входа |
| **VII. Секретов в репозитории нет** | Артефакты не содержат секретов/DSN | ✅ Только имена, без значений |

**Вывод гейта:** нарушений нет; отступлений в Complexity Tracking не требуется. Дизайн-only снимает риски
V автоматически. Ключевой принцип под контролем — III (проектируется явно в data-model.md).

## Project Structure

### Documentation (this feature)

```text
specs/001-registr-plan-vypuska/
├── plan.md              # Этот файл (/speckit-plan)
├── research.md          # Phase 0: трасса измерение→источник, reuse-first, решения
├── data-model.md        # Phase 1: схема регистра + справочники + load_batch (проект, не DDL)
├── contracts/           # Phase 1: контракт v1 регистра + правила парсинга + версионирование
│   ├── register-contract.md
│   ├── parsing-rules.md
│   └── load-endpoint.md
├── quickstart.md        # Phase 1: как читать контракт и что берёт F2/F3/F4
├── checklists/
│   └── requirements.md  # Чек-лист качества spec (/speckit-specify)
└── tasks.md             # Phase 2 (/speckit-tasks) — для дизайн-фичи опционально
```

### Source Code (repository root)

Данная фича кода НЕ добавляет. Ниже — **целевые места будущей реализации** (F2+), зафиксированные для
трассируемости; в F1 они не создаются и не меняются:

```text
src/
├── db/
│   └── models.py         # [F2] ORM регистра + справочников измерений + load_batch (сейчас: 3 справочника)
├── app/
│   ├── routers/
│   │   └── plan_output.py # [F3/F4] POST /plan-output/load (UploadFile, под current_user)
│   └── planning/          # [F3] прикладной пакет парсинга/валидации (без импорта FastAPI, принцип раскладки)
migrations/
└── versions/
    └── 0002_*.py          # [F2] регистр + справочники + load_batch (+ downgrade)
tests/
├── contract/              # [F3+] golden-master на write-payload
└── unit/                  # [F3+] правила парсинга/валидации
```

**Structure Decision**: web-service, единый backend-пакет под `src/` (Option 1). Прикладная логика
планирования — отдельным пакетом `src/app/planning/` без импорта FastAPI (раздел «раскладка» конституции).
В F1 ничего из этого не создаётся — только фиксируется как целевые пути для F2/F3/F4.

## Complexity Tracking

> Constitution Check нарушений не выявил — таблица не заполняется.

Единственное осознанное проектное решение, потенциально требующее внимания гейтов: **`analytic_group`
как локальное зеркало без FK** (источник на другом сервере). Это не отступление от принципа, а следствие
топологии (FK через границу серверов невозможен); обосновано в [research.md](research.md) и согласовано
с принципом I (reuse = зеркало по натуральному ключу `Код`).
