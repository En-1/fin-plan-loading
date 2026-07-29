# Implementation Plan: Парсинг и валидация Excel «План выпуска» (F3)

**Branch**: `main` (форк, без отдельной ветки) | **Date**: 2026-07-29 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/002-excel-parsing-plan-output/spec.md`

## Summary

Реализовать модуль `src/app/planning/` — чистую функцию `(байты .xlsx, параметры: год, вид плана) →
payload | детерминированный отказ`, поддерживающую обе раскладки контракта 001
(`parsing-rules.md`): годовую (блоки по направлениям) и оперативную (плоско, `direction=«Итого»`).
Модуль не пишет в БД, не обращается к БД (ссылочная валидация — F4) и не выставляет HTTP — только
парсинг + структурная валидация + нормализация (округление массы, формирование `period`). Библиотека
чтения `.xlsx` — `openpyxl` (новая зависимость, Clarifications Q2). Тесты — на синтетических
фикстурах обеих раскладок, включающих агрегаты (для доказательства их отбрасывания).

## Technical Context

**Language/Version**: Python 3.12 (существующий скелет).

**Primary Dependencies**: `openpyxl` (новая, Clarifications Q2) — чтение `.xlsx`. Пакет `src/app/planning/`
**без импорта FastAPI/SQLAlchemy** (раскладка CLAUDE.md: прикладная логика без веб-фреймворка).

**Storage**: N/A — модуль не обращается к БД (принцип «чистое чтение», Clarifications Q1).

**Testing**: pytest (существующий рантайм); фикстуры — синтетические `.xlsx`, генерируемые тестами
через `openpyxl.Workbook` (не через сохранённые бинарники, чтобы фикстура была читаема в diff).

**Target Platform**: Linux-контейнер (тот же рантайм сервиса); модуль не зависит от платформы.

**Project Type**: web-service — модуль планирования как под-пакет backend, без web-зависимостей.

**Performance Goals**: N/A — разовый парсинг файла на загрузку (единицы-десятки тысяч ячеек), не
хайлоад-путь.

**Constraints**: Чистая функция без побочных эффектов (без записи в файлы/БД/сеть); детерминированный
отказ вместо частичного результата (принцип III); обе раскладки — один модуль, один payload-контракт.

**Scale/Scope**: ~10 аналитических групп × 8 направлений (годовой) / без направления (оперативный) ×
12 (годовой) / 1-3 (оперативный) месяцев на файл — единицы тысяч строк на загрузку.

## Constitution Check

*GATE: пройти до Phase 0, перепроверить после Phase 1.* Конституция v1.1.0.

| Принцип | Требование к F3 | Статус |
|---|---|---|
| **I. Схема — контракт** | Payload следует контракту 001 (5 измерений + `mass_g`), не вводит новых полей без обоснования | ✅ payload = точное отражение data-model.md 001 |
| **III. Write-safety (NON-NEGOTIABLE)** | Без частичной записи: отказ — это отказ всего файла, не пропуск строк | ✅ FR-007/FR-011; проверяется тестами (SC-002) |
| **IV. Сверка с источником** | Детерминированный отказ на структурных дефектах, понятное сообщение | ✅ FR-011; агрегаты (ИТОГ/Год/подытоги) распознаются и не считаются «дефектом», а осознанно отбрасываются (FR-003) |
| **V. Схема — только миграцией; одна БД** | F3 схему не меняет, к БД не обращается | ✅ Clarifications Q1 (Decision 1) |
| **Раскладка (CLAUDE.md)** | Код — под `src/`, тесты — в `tests/`; прикладная логика без FastAPI | ✅ `src/app/planning/` + `tests/unit/`/`tests/contract/` |

**Вывод гейта:** нарушений нет. Единственное намеренное решение — вынести ссылочную валидацию в F4
(Decision 1) — задокументировано в Clarifications, не является отступлением от принципа (принцип IV
не требует, ЧТО именно проверяет ссылочную целостность F3 vs F4 — важно, что она проверяется
до/в момент записи; F4 гарантирует это через FK).

## Project Structure

### Documentation (this feature)

```text
specs/002-excel-parsing-plan-output/
├── plan.md              # Этот файл
├── research.md           # Phase 0: разбор реальных образцов (структура листов/строк)
├── data-model.md         # Phase 1: payload-контракт (dataclasses), отказ
├── quickstart.md         # Phase 1: как вызвать парсер, пример payload
├── checklists/
│   └── requirements.md
└── tasks.md              # Phase 2 (/speckit-tasks)
```

### Source Code (repository root)

```text
src/
└── app/
    └── planning/
        ├── __init__.py
        ├── models.py       # PlanOutputRow, BatchMeta, ParsingError (dataclasses, без ORM)
        ├── layouts.py       # определение колонок/раскладки (месяцы, направления, агрегаты)
        └── parser.py        # parse_annual(bytes, year) / parse_operational(bytes, year) →
                              # (list[PlanOutputRow], BatchMeta) | raise ParsingError

tests/
├── unit/
│   └── test_planning_parser.py   # синтетические фикстуры обеих раскладок + битые файлы
└── fixtures_planning.py          # хелперы генерации синтетических .xlsx (openpyxl.Workbook)
```

**Structure Decision**: единый backend-пакет `src/app/planning/` (Option 1 из шаблона, web-service),
без нового top-level модуля — соответствует зарезервированному в `specs/001-.../plan.md` пути
(`src/app/planning/`, без импорта FastAPI). Тесты — `tests/unit/` (юнит на парсер) вместо
`tests/contract/` (там резервируется под golden-master F4 write-payload, не парсинг).

## Complexity Tracking

> Constitution Check нарушений не выявил — таблица не заполняется.
