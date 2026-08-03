# Implementation Plan: Просмотр и выгрузка загруженных планов

**Branch**: `006-prosmotr-vygruzka-planov` | **Date**: 2026-08-03 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/006-prosmotr-vygruzka-planov/spec.md`

## Summary

Страница «Загруженные планы» в существующем SPA: оператор выбирает N (1–3) последних загрузок
регистра «План выпуска», видит сводку по каждой версии и общую постранично разбитую таблицу их
строк (аналитическая группа — по наименованию), плюс скачивает файлом ПОЛНЫЙ набор строк тех же
версий. Три новых read-only GET на роутере `plan_output` (тот же гард, что `/load`/`/reconcile`):
резолв «последних N» → сводки с закреплёнными `id`; постраничные строки по закреплённым `id`;
выгрузка xlsx по тем же `id`. Схему/миграции/путь записи не трогаем.

## Technical Context

**Language/Version**: Python 3.12 (backend) / TypeScript 5.6 + React 18 (frontend) — без изменений.

**Primary Dependencies**: backend — FastAPI + SQLAlchemy async (роутер `plan_output`, `get_session`);
файл выгрузки — `openpyxl` (**уже** зависимость с F3, новую не добавляем — решение R1). Frontend —
Mantine 7, без новых зависимостей.

**Storage**: `app_fin_plan_db` — новый функционал только ЧИТАЕТ `load_batch`, `plan_output_fact`,
`dict_analytic_group` (join для наименования группы). Ни одной новой таблицы/столбца/миграции.

**Testing**: backend — pytest (фикстуры `planning_client`/`auth_headers`, `tests/conftest.py`),
обязателен для всех трёх новых GET (резолв N, пагинация+join, содержимое xlsx-файла). Frontend —
`npm run build` + ручная браузерная проверка (тот же подход, что в F7 — `research.md` 005, R2:
автотесты фронтенда в этом сервисе не вводим).

**Target Platform**: тот же контур (`https://fin-plan.srv-services.darlok.ru`), без изменений
механизма раздачи SPA.

**Project Type**: web-приложение (единый репозиторий: backend `src/`, frontend `web/`).

**Performance Goals**: при максимальном объёме этапа (3 загрузки × ~420 строк ≈ 1260 строк) —
резолв версий и страница таблицы (~100 строк) отвечают за доли секунды; выгрузка полного набора
(до ~1260 строк) в xlsx — за единицы секунд, с индикатором ожидания на фронте (FR-010).

**Constraints**: только чтение — ни одного `INSERT`/`UPDATE`/`DELETE`, схему/миграции не трогать
(принцип V); не менять `src/app/planning/{parser,writer,reconciliation}.py` и `PlanLoadPage.tsx` по
существу; плановые справочники не добавляются в `DICTIONARIES` (уже решено в F7, не переоткрываем);
скачивание обязано отдавать ПОЛНЫЙ набор строк закреплённых версий — не то же самое, что состояние
пагинации таблицы (FR-007); при переоткрытии/повторном резолве после новой загрузки набор версий
может отличаться от показанного оператору — фронтенд обязан закреплять конкретные `id`, а не
повторно резолвить N (edge case спеки).

**Scale/Scope**: 3 новых backend-эндпоинта (все GET, все на роутере `plan_output`), одна новая
страница SPA, минимальные добавления в общие `App.tsx`/`api.ts`. Остальные страницы не меняются.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Принцип | Проверка | Вывод |
|---|---|---|
| I. Схема master-data — контракт | Новые GET агрегируют существующие поля (`load_batch`, `plan_output_fact`, `dict_analytic_group.name`), ничего не добавляют и не меняют в схеме | ✅ Соответствует |
| II. Единый путь записи; read-only чтение | Все три новых маршрута — GET, ничего не пишут. Это read-путь СОБСТВЕННОГО UI сервиса (как уже существующий `/dictionaries/meta`), а не путь стороннего потребителя (тот — через MCP `fin_plan_ro`, не меняется) | ✅ Соответствует |
| III. Безопасность записи | Не применимо — этап не добавляет и не меняет ни одного write-пути | ✅ N/A |
| IV. Загрузка сверяется с источником | Не затронуто — сверка (`/reconcile`) не меняется | ✅ N/A |
| V. Схема — только миграцией | Ни одной миграции, ни одного изменения `db/models.py` | ✅ Соответствует |
| VI. Идентичность/защита по умолчанию | Новые маршруты — в роутере `plan_output`, уже защищённом на уровне `app.main` (`dependencies=[Depends(current_user)]`) | ✅ Соответствует |
| VII. Секретов нет | Не затронуто | ✅ N/A |

Нарушений нет → `Complexity Tracking` не заполняется.

## Project Structure

### Documentation (this feature)

```text
specs/006-prosmotr-vygruzka-planov/
├── plan.md              # этот файл
├── research.md          # Phase 0
├── data-model.md         # Phase 1
├── quickstart.md         # Phase 1
├── contracts/
│   ├── batches-endpoint-v1.md          # GET /plan-output/batches
│   ├── batches-rows-endpoint-v1.md     # GET /plan-output/batches/rows
│   └── batches-export-endpoint-v1.md   # GET /plan-output/batches/export
└── tasks.md              # Phase 2 (/speckit-tasks)
```

### Source Code (repository root)

```text
src/
├── app/
│   ├── routers/
│   │   └── plan_output.py        # + GET /batches, /batches/rows, /batches/export
│   └── planning/
│       ├── queries.py              # + latest_load_batches(), plan_output_rows_statement()
│       └── export.py               # НОВЫЙ: build_batches_workbook() — чистая функция,
│                                    #   без FastAPI/SQLAlchemy (только openpyxl)
└── db/
    └── models.py                   # без изменений

web/
└── src/
    ├── App.tsx                     # + одна запись в NAV: "/plans"
    ├── api.ts                      # + типы и функции: getLoadBatches, getBatchRows,
    │                                #   downloadBatchesExport (fetch → Blob → object URL)
    └── pages/
        └── PlansPage.tsx            # новая страница

tests/
└── test_plan_output_batches.py     # новый — pytest на все три эндпоинта
```

**Structure Decision**: используется существующая раскладка без новых верхнеуровневых директорий.
Backend — тонкие read-эндпоинты в уже существующем роутере `plan_output` и пакете `planning`
(запросы — в `queries.py`, рядом с `current_plan_statement`/`plan_output_dictionaries`; построение
xlsx — в новом модуле `planning/export.py`, т.к. это чистая функция без побочных эффектов, как
парсер, а не запрос к БД). Frontend — одна страница + минимальные добавления в общие
`App.tsx`/`api.ts`, по образцу `PlanLoadPage.tsx`/`DictsPage.tsx`.
