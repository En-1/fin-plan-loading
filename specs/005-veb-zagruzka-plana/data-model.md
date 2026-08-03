# Data Model: Веб-интерфейс загрузки и сверки плана выпуска

Этот этап не меняет схему БД. Ниже — (1) форма ответа нового read-only эндпоинта над уже
существующими таблицами и (2) модель состояния экрана (frontend view-model), не персистентная.

## 1. Ответ `GET /plan-output/dictionaries` (над существующими таблицами)

Существующие модели (`src/db/models.py`, без изменений): `PlanKind` (`dict_plan_kind`),
`PlanDirection` (`dict_plan_direction`), `PlanIndicator` (`dict_plan_indicator`), `AnalyticGroup`
(`dict_analytic_group`) — у каждой уже есть `code`, `name`, `is_active`.

```text
PlanDictItem:
  code: string        # натуральный ключ справочника
  name: string
  is_active: boolean

PlanDictionariesResponse:
  plan_kind: PlanDictItem[]
  direction: PlanDictItem[]
  indicator: PlanDictItem[]
  analytic_group: PlanDictItem[]
```

Правила:
- Только эти три поля — эндпоинт не отдаёт `id`/`created_at`/`updated_at` (не нужны форме, не
  формируем случайный контракт из служебных полей).
- Порядок внутри каждого списка — по `code` (как `order_by` в `dictionaries_meta.py`,
  единообразие с остальным сервисом).
- Неактивные значения (`is_active = false`) ВКЛЮЧЕНЫ в ответ (значение может стоять в старых
  версиях регистра) — фронтенд решает, показывать их в выборе или скрывать (FR-003 говорит про
  «действующий перечень», см. `contracts/dictionaries-endpoint-v1.md`).

## 2. Модель состояния экрана «Загрузка плана» (frontend, не персистентная)

```text
FormState:
  file: File | null                 # обязателен для отправки (FR-004)
  year: number                      # по умолчанию — текущий год
  planKind: string                  # code из PlanDictItem[]; выбран первый активный по умолчанию
  asOf: string | null               # YYYY-MM-DD, опционально

FlowStage:
  "idle" | "loading" | "reconciling" | "done" | "error"

LoadResult:                          # из ответа POST /plan-output/load (201)
  loadBatchId: number
  rowCount: number
  asOf: string | null
  paramYear: number
  paramPlanKind: string
  loadedAt: string
  loadedBy: string
  sourceFile: string

ReconcileReport:                     # из ответа POST /plan-output/reconcile (200)
  loadBatchId: number
  paramYear: number
  paramPlanKind: string
  status: "match" | "discrepancies_found"
  rowCount: { sourceCount: number, loadBatchRowCount: number, match: boolean }
  rowDiscrepancies: RowDiscrepancy[]
  aggregateChecks: AggregateCheck[]

RowDiscrepancy:
  kind: "missing_in_registry" | "value_mismatch"
  sheet: string
  row: number
  column: string
  period: string
  directionCode: string
  analyticGroupCode: string
  expected: string | null
  actual: string | null
  delta: string | null

AggregateCheck:
  label: string
  sheet: string
  row: number
  column: string
  scope: { period: string | null, directionCode: string | null, analyticGroupCode: string | null }
  expected: string
  actual: string
  delta: string
  tolerance: string
  withinTolerance: boolean
```

Переходы `FlowStage` (реализуют FR-005, FR-006, FR-011, edge case «сеть упала между load и
reconcile»):

```text
idle --(отправка формы, файл выбран)--> loading
loading --(201 от /load)--> reconciling
loading --(400/422/401 от /load)--> error   # LoadResult не создаётся; форма остаётся заполненной
reconciling --(200 от /reconcile)--> done    # показаны и LoadResult, и ReconcileReport
reconciling --(400/401/сеть от /reconcile)--> error  # LoadResult уже есть и ПОКАЗЫВАЕТСЯ отдельно
                                                       # от ошибки сверки (edge case спеки)
error/done --(повторная отправка формы)--> loading
```

Инвариант (FR-011): пока `stage` в `{"loading","reconciling"}`, кнопка «Загрузить» отправку не
принимает (disabled) и показывается индикатор ожидания.
