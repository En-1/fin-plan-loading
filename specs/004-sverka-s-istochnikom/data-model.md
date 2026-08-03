# Phase 1 — Data Model (F5)

**Feature**: 004-sverka-s-istochnikom | **Date**: 2026-08-03

> Схема БД (`001/data-model.md`, `db/models.py`) не меняется — F5 только читает. Здесь фиксируются
> НОВЫЕ payload-объекты (по аналогии с F3 `models.py`/F4 `WritePayload`) и правило вычисления
> контрольных сумм/допуска. Живут в `src/app/planning/models.py` (расширение) и
> `src/app/planning/reconciliation.py` (новое).
>
> **Уточнение при реализации:** `PlanOutputRow` (F3, `models.py`) дополнен тремя опциональными
> полями `sheet`/`row`/`column` (по умолчанию `None`) — координаты ячейки-источника, нужные для
> `RowDiscrepancy` (§5.2, FR-004/FR-005). Поля не входят в запись (F4 `writer.build_write_payload`
> их не читает), обратной совместимости с golden-master не нарушают (эталон строится из явно
> перечисленных полей, а не `asdict`).

## 1. `SourceAggregate` — отбрасываемая агрегатная ячейка источника

Возвращается `parser.extract_source_aggregates()`. Не запись БД — как `PlanOutputRow`, чистый
payload-объект без SQLAlchemy.

| Поле | Тип | Описание |
|---|---|---|
| `sheet` | `str` | Имя листа (для координат в отчёте) |
| `row` | `int` | Номер строки Excel (1-based) |
| `column` | `str` | Буква столбца Excel (напр. `"N"` для «Год») |
| `scope` | `AggregateScope` | Какие измерения фиксированы (см. §2) |
| `expected_value` | `Decimal` | Значение ячейки как есть (без округления до 2 знаков — в отличие
| | | от `round_mass`, чтобы не вносить дополнительную погрешность в эталон) |
| `label` | `str` | Человекочитаемое имя разновидности: `"подытог направления"` \|
| | | `"блок ИТОГ"` \| `"столбец Год"` \| `"грандтотал"` — для сообщений отчёта |

## 2. `AggregateScope` — какие измерения фиксированы

| Поле | Тип | Описание |
|---|---|---|
| `period` | `date \| None` | Месяц зафиксирован; `None` — суммируется по всем месяцам года |
| `direction_code` | `str \| None` | Направление зафиксировано; `None` — по всем направлениям |
| `analytic_group_code` | `str \| None` | Группа (код) зафиксирована; `None` — по всем группам |

`indicator_code`/`plan_kind_code` в scope не входят — они те же для ВСЕХ строк одной сверки (из
`load_batch`), поэтому фиксированы контекстом вызова, а не объектом scope.

Соответствие разновидностям контракта — см. `research.md §R3`.

## 3. Правило вычисления ожидаемой суммы регистра по `scope`

```python
def registry_sum(current_rows: Sequence[RegistryRow], scope: AggregateScope) -> Decimal:
    return sum(
        row.mass_g
        for row in current_rows
        if (scope.period is None or row.period == scope.period)
        and (scope.direction_code is None or row.direction_code == scope.direction_code)
        and (scope.analytic_group_code is None or row.analytic_group_code == scope.analytic_group_code)
    )
```

`current_rows` — результат `queries.current_plan_statement()`, отфильтрованный по
`plan_kind_code`/`indicator_code`/году (см. §5).

## 4. Правило допуска

```python
def tolerance(n_terms: int) -> Decimal:
    return max(Decimal("0.01"), Decimal("0.005") * n_terms)
```

`n_terms` — число элементов `rows` (результат `parse_plan_output`, листовые факты ИСТОЧНИКА),
удовлетворяющих тому же предикату `scope`, что и `registry_sum` выше (см. `research.md §R4`).

## 5. `ReconciliationReport` — результат сверки (ответ эндпоинта)

| Поле | Тип | Описание |
|---|---|---|
| `load_batch_id` | `int` | Проверяемая версия (вход) |
| `param_year` | `int` | Из `load_batch` |
| `param_plan_kind` | `str` | Из `load_batch` |
| `status` | `"match" \| "discrepancies_found"` | Итог: `match`, если построчных расхождений нет,
| | | контрольные суммы либо совпали, либо в допуске, и число строк совпало |
| `row_count` | `RowCountCheck` | §5.1 |
| `row_discrepancies` | `list[RowDiscrepancy]` | §5.2 |
| `aggregate_checks` | `list[AggregateCheck]` | §5.3 — ВСЕ проверенные агрегаты, включая
| | | «в пределах допуска» (FR-008: не молчать об этом) |

### 5.1 `RowCountCheck`

| Поле | Тип |
|---|---|
| `source_count` | `int` — число листовых фактов, найденных в файле |
| `load_batch_row_count` | `int` — `load_batch.row_count` |
| `match` | `bool` |

### 5.2 `RowDiscrepancy` — построчное расхождение (FR-004/FR-005)

| Поле | Тип | Описание |
|---|---|---|
| `kind` | `"missing_in_registry" \| "value_mismatch"` | |
| `sheet` / `row` / `column` | координаты ячейки источника |
| `period`, `direction_code`, `analytic_group_code` | кортеж измерений (без `indicator`/`plan_kind` —
| | | те же для всей сверки). `analytic_group_code` — ИСХОДНАЯ метка из Excel, не код регистра
| | | (перевод в код — только для поиска по регистру, см. research.md R6) |
| `expected` | `Decimal` — значение источника |
| `actual` | `Decimal \| None` — значение регистра (`None` при `missing_in_registry`) |
| `delta` | `Decimal \| None` — `actual - expected`, `None` при `missing_in_registry` |

### 5.3 `AggregateCheck` — проверка контрольной суммы (FR-006/FR-007/FR-008)

| Поле | Тип | Описание |
|---|---|---|
| `label` | `str` | из `SourceAggregate.label` |
| `sheet` / `row` / `column` | координаты агрегатной ячейки источника |
| `scope` | `AggregateScope` | сериализуется как объект с тремя (частично `null`) полями |
| `expected` | `Decimal` | значение агрегата в источнике |
| `actual` | `Decimal` | пересчитанная сумма по текущей версии регистра |
| `delta` | `Decimal` | `actual - expected` |
| `tolerance` | `Decimal` | по формуле §4 |
| `within_tolerance` | `bool` | `abs(delta) <= tolerance` |

Пункт `within_tolerance = false` — единственное, что переводит `status` в `discrepancies_found`
среди агрегатных проверок; `true` попадает в отчёт наравне (FR-008 запрещает тихо опускать).

## 6. Инварианты, проверяемые тестами

| Инвариант | Где проверяется |
|---|---|
| INV-J: сверка не изменяет ни одной строки регистра/журнала/справочников (снимок БД до/после совпадает) | тест эндпоинта, все сценарии, включая отказы |
| INV-K: для файла, совпадающего с текущей версией регистра, `status = "match"`, `row_discrepancies = []`, все `AggregateCheck.within_tolerance = true` | тест эндпоинта, happy-path |
| INV-L: искажение одной ячейки массы даёт РОВНО одно `value_mismatch` с верными координатами/деltой | юнит-тест reconciliation |
| INV-M: удаление одной строки из регистра (симуляция) даёт РОВНО одно `missing_in_registry` | юнит-тест reconciliation |
| INV-N: `tolerance(N)` монотонна по `N` и никогда не ниже `0.01` | юнит-тест формулы допуска |
| INV-O: `N` в допуске считается по источнику, не по регистру (см. R4) — при пропавшей строке регистра допуск агрегата, накрывающего эту строку, не уменьшается | юнит-тест reconciliation |
| INV-P: несопоставленная метка измерения при сверке отклоняет сверку целиком (без частичного отчёта), как при загрузке | тест эндпоинта |
| INV-Q: `load_batch_id`, которого нет в журнале, → `404` до попытки разбора файла | тест эндпоинта |
