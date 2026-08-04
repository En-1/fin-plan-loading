# Data Model: Шаблоны загрузки и фильтры просмотра

Схема БД не меняется. Ниже — (1) форма ответа нового эндпоинта шаблона, (2) изменения формы
ответа существующих `/batches`/`/batches/rows` (только добавление полей, без ломающих изменений),
(3) состав файла выгрузки, (4) модель состояния экранов (frontend).

## 1. `GET /plan-output/template?plan_kind=` — не JSON, файл `.xlsx`

Нет тела ответа для документирования как JSON — см.
`contracts/template-endpoint-v1.md` за структурой листа.

## 2. Изменения ответа `/batches`, `/batches/rows` (совместимые добавления)

```text
BatchSummary — БЕЗ изменений состава полей (id/loaded_at/loaded_by/source_file/param_year/
  param_plan_kind/as_of/row_count) — loaded_at остаётся полным ISO datetime (принцип: JSON — ключ
  версионирования, усечение только в представлении).

PlanRow — ДОБАВЛЕНО поле:
  indicator_name: string       # NEW — join dict_plan_indicator.name (та же схема, что
                                #   analytic_group_name уже даёт для группы)
  (остальные поля — без изменений, включая indicator_code и loaded_at с полным временем)
```

Новые опциональные query-параметры (все три эндпоинта `/batches`, `/batches/rows`,
`/batches/export`):

```text
plan_kind: "Годовой" | "Оперативный" | не указан    # не указан = без ограничения
indicator_code: string | не указан                   # не указан = без ограничения
```

## 3. Состав файла выгрузки (`/batches/export`) — обновлённый порядок колонок

```text
Версия | Дата загрузки (yyyy-mm-dd, значение-дата) | Период | Показатель | Вид плана |
Направление | Код группы | Аналитическая группа | Масса, г
```

Отличия от F7.1: добавлена колонка «Показатель» (между «Период» и «Вид плана» — рядом с
измерениями, а не в конце); «Дата загрузки» — теперь дата без времени (было — datetime);
«Код группы» — без изменений (был и остаётся, R3 этого этапа явно это подтверждает).

## 4. Модель состояния экрана «Загрузка плана» (frontend) — изменения

```text
FormState:
  ...(без изменений состава полей)...
  planKind: string   # по умолчанию теперь — код записи справочника с ЗНАЧЕНИЕМ "Оперативный",
                      #   а не первое активное значение по code (было в F7)
```

Новое действие (не меняет `FlowStage`, не связано с загрузкой/сверкой):

```text
handleDownloadTemplate():
  GET /plan-output/template?plan_kind=<form.planKind> → Blob → скачивание
  (тот же паттерн fetch→Blob→object URL, что downloadBatchesExport в F7.1)
```

## 5. Модель состояния экрана «Загруженные планы» (frontend) — изменения

```text
PageState (добавлено к существующему из F7.1):
  planKindFilter: string        # "" = без ограничения (все виды плана)
  indicatorFilter: string       # "" = без ограничения (все показатели)
  dictionaries: PlanDictionaries | null   # для списков фильтров — тот же GET /dictionaries,
                                          #   что уже использует PlanLoadPage
```

Переходы (расширяют F7.1 `data-model.md` §2):

```text
mount / изменение versionCount / изменение planKindFilter / изменение indicatorFilter
  → loadingBatches=true
  → GET /batches?limit=versionCount&plan_kind=planKindFilter?&indicator_code=indicatorFilter?
  → batches = ответ; batchIds закреплены; offset сбрасывается на 0; rowsPage=null

переключение страницы таблицы (offset меняется) — ФИЛЬТРЫ И batchIds НЕ пересчитываются
  → GET /batches/rows?batch_ids=<закреплённые>&limit=&offset=&plan_kind=planKindFilter?&indicator_code=indicatorFilter?

нажатие «Скачать» — ТЕ ЖЕ закреплённые batchIds И ТЕ ЖЕ фильтры, что сейчас применены на экране
  → GET /batches/export?batch_ids=<закреплённые>&plan_kind=planKindFilter?&indicator_code=indicatorFilter?
```

Инвариант R4 из F7.1 (`specs/006-.../research.md`) расширяется: «показанное == скачанное» теперь
означает «тот же набор `batch_ids` И те же значения фильтров», не только `batch_ids`.
