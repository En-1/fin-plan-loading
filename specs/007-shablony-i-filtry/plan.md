# Implementation Plan: Шаблоны загрузки и фильтры просмотра

**Branch**: `007-shablony-i-filtry` | **Date**: 2026-08-03 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/007-shablony-i-filtry/spec.md`

## Summary

Четыре независимые правки по итогам ручного тестирования F7/F7.1, все read-only/UI, без изменения
схемы, записи, парсера и сверки по существу:

1. Новый `GET /plan-output/template?plan_kind=` — пустой `.xlsx`-шаблон, структура и подписи
   которого строятся из ТЕКУЩИХ активных справочников (переиспользует `plan_output_dictionaries`).
   Round-trip тест: шаблон, заполненный числами, должен пройти `parse_plan_output` без отказа.
2. Вид плана по умолчанию на форме загрузки — «Оперативный».
3. `/batches`, `/batches/rows`, `/batches/export` получают опциональные фильтры `plan_kind` и
   `indicator_code`; отбор «последних N» — среди версий, подходящих под фильтр (`EXISTS` по
   строкам для показателя); показатель добавлен в join строк (как уже сделано для аналитической
   группы) и показан колонкой на экране и в файле; код группы убран со экрана, остаётся в файле.
4. `loaded_at` в таблице и файле показывает только дату; JSON-ответы `/batches`/`/batches/rows` не
   меняются (там же и точный ключ версионирования `max(loaded_at)`).

## Technical Context

**Language/Version**: Python 3.12 (backend) / TypeScript 5.6 + React 18 (frontend) — без изменений.

**Primary Dependencies**: `openpyxl` — уже зависимость (F3 чтение, F7.1 запись); шаблон использует
её же, без чтения/записи новых типов ячеек. Frontend — Mantine 7, без новых зависимостей.

**Storage**: `app_fin_plan_db` — только ЧТЕНИЕ существующих таблиц (`dict_plan_direction`,
`dict_analytic_group`, `dict_plan_indicator`, `load_batch`, `plan_output_fact`). Ни одной новой
таблицы/столбца/миграции.

**Testing**: backend — pytest. Обязательный round-trip тест шаблона (генерация → заполнение →
`parse_plan_output` → сверка измерений со справочниками) — единственный тест этого этапа, который
реально гоняет ДВА модуля вместе (генератор + парсер), а не мокает один из них; остальное —
обычные HTTP-тесты по образцу `test_plan_output_batches.py`. Frontend — `npm run build` + ручная
браузерная проверка (тот же подход, что F7/F7.1 — автотесты фронтенда не вводим).

**Target Platform**: тот же контур, без изменений механизма раздачи SPA.

**Project Type**: web-приложение (backend `src/`, frontend `web/`), без изменений.

**Performance Goals**: шаблон — единицы КБ (десятки строк), отвечает мгновенно. Фильтры на
`/batches` не меняют порядок величины запроса (`EXISTS`-подзапрос по индексированному
`load_batch_id` — тот же индекс, что уже используют `count_batch_rows`/`fetch_batch_rows`).

**Constraints**: не менять схему/миграции (принцип V); не менять `parser.py`/`writer.py`/
`reconciliation.py` по существу — шаблон ПОДСТРАИВАЕТСЯ под их правила, не меняет правила
(генератор — новый модуль, читающий контракт, а не модифицирующий его); плановые справочники не
добавляются в `DICTIONARIES`; фильтров по году/направлению НЕ вводим (только показатель и вид
плана — решение оператора); JSON-ответы `/batches`/`/batches/rows` не теряют `loaded_at` с
временем (усечение — только в таблице экрана и в файле выгрузки).

**Scale/Scope**: один новый backend-эндпоинт (`/template`) + новый чистый модуль
`planning/template.py`; расширение трёх существующих эндпоинтов (`/batches`, `/batches/rows`,
`/batches/export`) опциональными query-параметрами; join показателя в `queries.py` — по образцу
уже существующего join аналитической группы; правки в двух существующих страницах SPA
(`PlanLoadPage.tsx`, `PlansPage.tsx`) и `api.ts`.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Принцип | Проверка | Вывод |
|---|---|---|
| I. Схема master-data — контракт | Шаблон и фильтры только ЧИТАЮТ существующие поля; JSON-контракт `/batches`/`/batches/rows` не меняется (новые query-параметры — опциональны, обратно совместимы; новое поле `indicator_name` в строке — совместимое добавление) | ✅ Соответствует |
| II. Единый путь записи; read-only чтение | `/template` — GET, ничего не пишет. Запись остаётся только через `/load` (не меняется) | ✅ Соответствует |
| III. Безопасность записи | Не применимо — write-путь не затронут | ✅ N/A |
| IV. Загрузка сверяется с источником | Не затронуто; шаблон не обходит парсер/запись — заполненный шаблон проходит ТОТ ЖЕ путь `/load`→`/reconcile`, что и любой другой файл | ✅ Соответствует |
| V. Схема — только миграцией | Ни одной миграции | ✅ Соответствует |
| VI. Идентичность/защита по умолчанию | `/template` — новый маршрут в том же роутере `plan_output`, под тем же гардом `app.main` | ✅ Соответствует |
| VII. Секретов нет | Не затронуто | ✅ N/A |

Нарушений нет → `Complexity Tracking` не заполняется.

## Project Structure

### Documentation (this feature)

```text
specs/007-shablony-i-filtry/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── template-endpoint-v1.md
│   └── batches-filters-v1.md        # расширение контрактов F7.1 (batches/rows/export)
└── tasks.md
```

### Source Code (repository root)

```text
src/
├── app/
│   ├── routers/
│   │   └── plan_output.py        # + GET /template; + query-параметры plan_kind/indicator_code
│   │                              #   на /batches, /batches/rows, /batches/export
│   └── planning/
│       ├── template.py             # НОВЫЙ: build_plan_template() — чистая функция на openpyxl
│       ├── queries.py               # latest_load_batches/_batch_rows_statement получают
│       │                            #   опциональные фильтры; join indicator_name
│       └── export.py                # + колонка «Показатель»; loaded_at → дата с форматом
│                                    #   yyyy-mm-dd; «Код группы» остаётся (не трогаем состав)

web/
└── src/
    ├── api.ts                      # + downloadPlanTemplate(); фильтры в getLoadBatches/
    │                                #   getBatchRows/downloadBatchesExport; +indicator_name в PlanRow
    └── pages/
        ├── PlanLoadPage.tsx          # + кнопка «Скачать шаблон»; planKind по умолчанию —
        │                            #   значение с кодом "Оперативный", не первое по code
        └── PlansPage.tsx             # + фильтры «Вид плана»/«Показатель»; колонка «Показатель»;
                                     #   «Код группы» убран из ячейки; дата загрузки без времени

tests/
├── test_plan_output_template.py   # новый — round-trip + структура + гард
└── test_plan_output_batches.py    # РАСШИРЕН — тесты фильтров (не переписан с нуля)
```

**Structure Decision**: используется существующая раскладка. Генератор шаблона — новый модуль в
`planning/` (по образцу `export.py`: чистая функция на `openpyxl`, без FastAPI/SQLAlchemy).
Фильтры — расширение уже существующих функций `queries.py`/маршрутов `plan_output.py`
дополнительными опциональными параметрами, не новые модули. Frontend — правки внутри двух уже
существующих страниц, без новых файлов.
