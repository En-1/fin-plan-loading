# Phase 1 — дизайн: целевые формы данных (F9.3)

Схема БД не меняется (см. Constraints спецификации) — здесь только формы ОТВЕТОВ API и объекты
прикладного слоя, которые их собирают. Существующие поля не переименовываются (Р8/FR-018).

## 1. `GET /dictionaries` (он же `/plan-output/dictionaries`) — три новых ключа

```jsonc
{
  "plan_kind": [...],       // без изменений
  "direction": [...],       // без изменений
  "indicator": [...],       // без изменений
  "analytic_group": [...],  // без изменений

  "contract_type": [
    {"code": "С покупателем", "name": "С покупателем", "is_active": true},
    {"code": "С давальцем", "name": "С давальцем", "is_active": true}
  ],

  "measure": [
    // порядок — по measures.MEASURE_CODES (R2), не по алфавиту code
    {"code": "mass_g", "name": "Масса, г", "unit": "грамм", "is_additive": true, "is_active": true},
    {"code": "revenue", "name": "Выручка", "unit": "рубль", "is_additive": true, "is_active": true},
    {"code": "margin", "name": "Маржа", "unit": "рубль", "is_additive": true, "is_active": true},
    {"code": "turnover_months", "name": "Оборачиваемость, мес", "unit": "месяц", "is_additive": false, "is_active": true}
  ],

  "indicator_measure": [
    // список объявлений; порядок measure_codes — по MEASURE_CODES (R2)
    {"indicator_code": "План выпуска", "measure_codes": ["mass_g"]},
    {"indicator_code": "План остатков", "measure_codes": ["mass_g"]},
    {"indicator_code": "План оборачиваемости", "measure_codes": ["turnover_months"]},
    {"indicator_code": "План продаж", "measure_codes": ["mass_g", "revenue", "margin"]}
  ]
}
```

`contract_type` заполняется тем же приёмом, что три существующих ключа (`_PLAN_DICTIONARY_MODELS`
охватывает `PlanContractType`, поскольку у него та же форма `code`/`name`/`is_active`). `measure` и
`indicator_measure` — два новых отдельных запроса внутри `plan_output_dictionaries()`.

## 2. `GET /batches/rows` — три новых поля в каждом элементе `items`

```jsonc
{
  "total": 600,
  "limit": 100,
  "offset": 0,
  "items": [
    {
      "load_batch_id": 12,
      "loaded_at": "2026-08-20T10:00:00",
      "period": "2026-01-01",
      "indicator_code": "План продаж",
      "indicator_name": "План продаж",
      "plan_kind_code": "Годовой",
      "direction_code": "ОСП",
      "analytic_group_code": "00001",
      "analytic_group_name": "Бриллианты",
      "contract_type_code": "С давальцем",
      "mass_g": "400.00",           // существующее поле — БЕЗ изменений формата (может быть null)
      "revenue": null,               // НОВОЕ — null, если мера не заполнена источником
      "margin": null,                // НОВОЕ
      "turnover_months": null        // НОВОЕ — для показателей без этой меры всегда null
    }
  ]
}
```

`fetch_batch_rows`/`_batch_rows_statement`/`batch_row_to_jsonable` дополняются тремя колонками той
же сериализацией, что уже применена к `mass_g` (`Decimal → str`, `None → null` без изменений).

## 3. `GET /batches` — показатель версии в сводке

```jsonc
{
  "batches": [
    {
      "id": 12,
      "loaded_at": "2026-08-20T10:00:00",
      "loaded_by": "...",
      "source_file": "...",
      "param_year": 2026,
      "param_plan_kind": "Годовой",
      "as_of": null,
      "row_count": 600,
      "indicator_codes": ["План продаж"],     // НОВОЕ — всегда массив, обычно из 1 элемента
      "indicator_names": ["План продаж"]      // НОВОЕ — параллельный массив имён (R3)
    }
  ]
}
```

`indicator_codes`/`indicator_names` — не хранимые поля (REQ-7/Р9): вычисляются `queries.
batch_indicators()` из строк `plan_output_fact`, ОДНИМ запросом на все запрошенные `id` версий.
Пустой массив — версия без строк (для write-safety не встречается: `build_write_payload` отклоняет
пустой файл, но представление обязано пережить и такой случай, не упасть).

## 4. `GET /batches/export` — новые колонки листа и правило состава (Р2/Р4/Р3)

Шапка (после существующих измерений, включая уже добавленный F7.2 «Показатель»):

```
Версия | Дата загрузки | Период | Показатель | Вид плана | Направление | Код группы |
Аналитическая группа | Вид договора | <меры — от 1 до 4 колонок>
```

- «Вид договора» — БЕЗУСЛОВНО (R10, независимо от показателя).
- Состав и заголовки колонок мер — результат `queries.select_measure_columns(measure_dicts,
  indicator_measure_dicts, indicator_codes)` (R4/R9), где `indicator_codes` — множество
  РАЗЛИЧНЫХ `indicator_code` среди уже отобранных строк экспорта.
- Пустая мера строки — пустая ячейка (не 0, Р6/FR-009), тем же приёмом, что `_cell_value` уже
  применяет к `None` (не подменяет значение).
- Числовой формат ячейки меры — `"#,##0.00"` (R8), включая существующую `mass_g`.

Имя файла (R6): один показатель среди отобранных строк → `plan-<slug>-<дата>.xlsx` (переиспользует
`_INDICATOR_FILENAME_SLUGS`); ноль или больше одного показателя → `plan-<дата>.xlsx`.

## 5. `POST /load` — три новых поля в ответе

```jsonc
{
  "load_batch_id": 12,
  "row_count": 600,
  "as_of": null,
  "param_year": 2026,
  "param_plan_kind": "Годовой",
  "loaded_at": "2026-08-20T10:00:00",
  "loaded_by": "...",
  "source_file": "...",
  "indicator": "План продаж",              // НОВОЕ — параметр загрузки, уже известен роутеру
  "skipped_preamble": ["Остатки"],         // НОВОЕ — из meta.skipped_preamble (F9.2), список, не только лог
  "negative_margin_rows": 3                // НОВОЕ — из WritePayload.negative_margin_rows (F9.2), 0 если не считалось применимым
}
```

`indicator` берётся напрямую из уже существующего параметра запроса — не требует новой логики.
`skipped_preamble`/`negative_margin_rows` требуют, чтобы `LoadResult` (сегодня их не хранит) донёс
`negative_margin_rows` от `WritePayload` до ответа роутера; `skipped_preamble` уже долетает до
роутера через `meta` (сейчас используется только для лога — добавляется и в тело ответа).

### Изменение прикладного объекта: `writer.LoadResult`

```python
@dataclass(frozen=True, slots=True)
class LoadResult:
    load_batch_id: int
    loaded_at: datetime
    loaded_by: str
    source_file: str
    param_year: int
    param_plan_kind: str
    as_of: date | None
    row_count: int
    negative_margin_rows: int = 0   # НОВОЕ — из WritePayload.negative_margin_rows
```

Аддитивное поле с дефолтом — существующие вызовы `LoadResult(...)` без него не ломаются (сегодня
только один вызывающий, `write_plan_version`, который и заполнит его явно).

## 6. `GET /reconcile` — без изменений формы, но новая ВИДИМОСТЬ существующего поля

`RowDiscrepancy.measure_code` уже сериализуется в `report_to_jsonable` (F9.2, `reconciliation.py`
строка ~607) — это поле НЕ новое на бэкенде, задача только выводит его на экран (FR-016). Формат
ответа сверки не меняется вовсе.

## 7. Новые прикладные функции (без изменения схемы БД)

### `app/planning/queries.py::batch_indicators`

```python
async def batch_indicators(
    session: AsyncSession, batch_ids: list[int]
) -> dict[int, list[tuple[str, str]]]:
    """load_batch_id → [(indicator_code, indicator_name), ...] среди его строк, ОДНИМ запросом.

    Пустой список — версия без строк регистра (не встречается при штатной записи, но не должно
    падать при чтении). Более одного элемента — версия несёт больше одного показателя (REQ-7,
    не штатный случай, но представление обязано его показать, а не скрыть).
    """
```

### `app/planning/queries.py::select_measure_columns`

```python
def select_measure_columns(
    measures: list[dict[str, Any]],           # снимок ключа "measure" /dictionaries
    indicator_measures: list[dict[str, Any]],  # снимок ключа "indicator_measure" /dictionaries
    indicator_codes: Iterable[str],            # РАЗЛИЧНЫЕ показатели среди отбираемых строк
) -> list[dict[str, Any]]:
    """Правило Р2/Р4: ровно один показатель → только его объявленные меры (в порядке measures);
    ноль или больше одного — все меры из `measures` (в том же порядке). Чистая функция без БД —
    входные списки уже прочитаны вызывающим (`plan_output_dictionaries()`).
    """
```

### `web/src/planColumns.ts` (НОВЫЙ модуль, зеркало по алгоритму — не по коду, R4)

```typescript
export interface MeasureDictItem {
  code: string; name: string; unit: string; is_additive: boolean; is_active: boolean;
}
export interface IndicatorMeasureDictItem {
  indicator_code: string; measure_codes: string[];
}

export function measureColumnsForIndicators(
  measures: MeasureDictItem[],
  indicatorMeasures: IndicatorMeasureDictItem[],
  indicatorCodes: string[],
): MeasureDictItem[];

// Формат экрана (R7): разделитель разрядов + 2 знака; null/undefined → "" (пустая ячейка, FR-009).
export function formatMeasureValue(value: string | null | undefined): string;
```

## 8. Изменения TypeScript-типов `web/src/api.ts` (аддитивные)

- `PlanDictionaries`: `+ measure: MeasureDictItem[]`, `+ indicator_measure: IndicatorMeasureDictItem[]`,
  `+ contract_type: PlanDictItem[]`.
- `PlanRow`: `+ revenue: string | null`, `+ margin: string | null`, `+ turnover_months: string | null`;
  ИСПРАВЛЕНО `mass_g: string` → `mass_g: string | null` (поле и раньше могло быть `null` в ответе
  API для показателей без массы — тип был неточным ДО этой задачи, не новой регрессией).
- `PlanLoadResult`: `+ indicator: string`, `+ skipped_preamble: string[]`,
  `+ negative_margin_rows: number`.
- `BatchSummary`: `+ indicator_codes: string[]`, `+ indicator_names: string[]`.
- `RowDiscrepancy`: `+ measure_code: string` (поле реально приходит с сервера уже сегодня —
  добавляется только в TS-тип).
- `LoadPlanOutputParams`: `+ indicator: string`.
- `downloadPlanTemplate(planKind, indicator)` — новый обязательный второй параметр (внутренний
  клиентский API, не HTTP-контракт — вызывающий код обновляется тут же).
