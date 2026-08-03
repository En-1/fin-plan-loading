# Data Model: Просмотр и выгрузка загруженных планов

Этот этап не меняет схему БД. Ниже — (1) формы ответов трёх новых read-only эндпоинтов над
существующими таблицами и (2) модель состояния экрана (frontend view-model), не персистентная.

## 1. Ответы новых эндпоинтов (над существующими таблицами)

Существующие модели без изменений: `LoadBatch` (`load_batch`), `PlanOutputFact`
(`plan_output_fact`), `AnalyticGroup` (`dict_analytic_group`, для join имя↔код).

```text
BatchSummary:
  id: number
  loaded_at: string            # ISO datetime
  loaded_by: string
  source_file: string
  param_year: number
  param_plan_kind: string
  as_of: string | null         # ISO date
  row_count: number

BatchesResponse:                # GET /plan-output/batches?limit=N
  batches: BatchSummary[]        # N последних load_batch по loaded_at DESC (тай-брейк — id DESC,
                                  # тот же порядок, что current_plan_statement/writer)

PlanRow:
  load_batch_id: number
  loaded_at: string             # ISO datetime — дублируется в строке, чтобы таблица не
                                  # кросс-referenced BatchSummary по id на фронте (FR-004)
  period: string                 # ISO date, 1-е число месяца
  indicator_code: string         # в ответе есть (контракт стабилен), в таблице UI не показывается (R3)
  plan_kind_code: string
  direction_code: string
  analytic_group_code: string
  analytic_group_name: string    # JOIN к dict_analytic_group.name — код сам по себе непонятен
  mass_g: string                 # Decimal → строка, как в остальных ответах сервиса (без потери 2 знаков)

BatchRowsResponse:               # GET /plan-output/batches/rows?batch_ids=...&limit=&offset=
  total: number
  limit: number
  offset: number
  items: PlanRow[]
```

Правила:
- `batch_ids` — ОБЯЗАТЕЛЬНЫЙ параметр `rows` и `export`: конкретные id, закреплённые клиентом после
  вызова `/batches` (см. `research.md` R4) — не повторный резолв «последних N».
- Сортировка строк — детерминированная: `load_batch_id DESC, period ASC, direction_code ASC,
  analytic_group_code ASC` (тот же кортеж, что уникальный индекс версии — пагинация без дублей и
  пропусков между страницами).
- `GET /plan-output/batches/export?batch_ids=...` — тот же набор строк, что `rows` вернул бы БЕЗ
  `limit`/`offset` (все строки закреплённых версий), в виде `.xlsx`-файла; тела JSON нет.

## 2. Модель состояния экрана «Загруженные планы» (frontend, не персистентная)

```text
PageState:
  versionCount: 1 | 2 | 3        # выбор оператора, по умолчанию 1
  batches: BatchSummary[] | null  # результат последнего резолва — ЗАКРЕПЛЁННЫЕ id
  batchIds: number[]              # = batches.map(b => b.id), передаётся в rows/export
  rowsPage: { items: PlanRow[], total: number, limit: number, offset: number } | null
  loadingBatches: boolean
  loadingRows: boolean
  downloading: boolean
  error: string
```

Переходы (реализуют FR-002…FR-010, edge case «смена N — таблица возвращается к началу», edge case
«рассинхрон между показом и скачиванием»):

```text
mount / изменение versionCount
  → loadingBatches=true → GET /batches?limit=versionCount
  → batches = ответ; batchIds = batches.map(id); offset сбрасывается на 0
  → loadingRows=true → GET /batches/rows?batch_ids=batchIds&limit=L&offset=0
  → rowsPage = ответ; loadingBatches=loadingRows=false

переключение страницы таблицы (offset меняется)
  → loadingRows=true → GET /batches/rows?batch_ids=batchIds&limit=L&offset=O   (batchIds НЕ меняются)
  → rowsPage = ответ; loadingRows=false
  # BatchSummary НЕ перезапрашивается (US3, сценарий 2 спеки)

нажатие «Скачать»
  → downloading=true → GET /batches/export?batch_ids=batchIds (те же закреплённые id, что сейчас
    показаны, а не новый резолв «последних N» — гарантия «показано == выгружено»)
  → Blob → object URL → скачивание → downloading=false
```

Пустое состояние (edge case «загрузок нет вообще»): `batches !== null && batches.length === 0` —
показать явное сообщение, не пустую таблицу.
