# Phase 1 — Data Model: F9.2 «Раскладки и шаблоны по показателю»

**Feature**: 011-raskladki-po-pokazatelyu | **Date**: 2026-08-20

Схема БД не меняется (F9.1 закрыл всё нужное). Этот документ описывает целевое состояние
**прикладного слоя**: сигнатуры, новые/расширенные объекты payload и промежуточные объявления. Публичный
контракт регистра (`specs/001-registr-plan-vypuska/contracts/register-contract.md`) версию не меняет —
эта фича не трогает состав измерений/ресурсов, только код, который их заполняет.

## 1. `app/planning/measures.py` — новые объявления

```python
# Диапазон меры (правка, не новая структура): маржа принимает отрицательные значения.
MEASURE_RANGE: dict[str, tuple[Decimal, Decimal]] = {
    MASS: (Decimal("0"), _MONEY_MAX),
    REVENUE: (Decimal("0"), _MONEY_MAX),
    MARGIN: (-_MONEY_MAX, _MONEY_MAX),          # ★ было (0, _MONEY_MAX)
    TURNOVER: (Decimal("0"), _TURNOVER_MAX),
}

# ★ НОВОЕ: зеркало «показатель → единственная мера блочной раскладки» (research.md R2).
# Согласованность с plan_indicator_measure — тест на каноне tests/fixtures_planning.py.
BLOCK_LAYOUT_MEASURE: dict[str, str] = {
    "План выпуска": MASS,
    "План остатков": MASS,
    "План оборачиваемости": TURNOVER,
}
```

## 2. `app/planning/layouts.py` (или новый `app/planning/indicators.py`) — раскладка и шаблон

Размещение: рядом с `measures.py`, отдельным модулем `app/planning/indicators.py`, чтобы не раздувать
`layouts.py` (общие константы месяцев/округления) сущностями, которые касаются ИМЕННО выбора раскладки
и шаблона по показателю — они логически ближе к `measures.py` (тоже «объявление по показателю»), но
физически не БД-мера, поэтому отдельно.

```python
Layout = Literal["block", "flat"]

# research.md R4 — частичная функция, только «Годовой».
LAYOUT_BY_INDICATOR: dict[str, Layout] = {
    "План выпуска": "block",
    "План остатков": "block",
    "План оборачиваемости": "block",
    "План продаж": "flat",
}

# research.md R8 — показатель → направления, исключённые из блочного шаблона. «План выпуска»
# СОЗНАТЕЛЬНО не входит: это уже развёрнутый показатель (F7.2) с наблюдаемым поведением
# (шаблон включает все активные направления), которое эта фича не трогает.
TEMPLATE_DIRECTIONS_EXCLUDED: dict[str, frozenset[str]] = {
    "План остатков": frozenset({"ОСП"}),
    "План оборачиваемости": frozenset({"ОСП"}),
}

#: Титульные метки, по которым парсер узнаёт показатель преамбулы (для сверки с параметром,
#: FR-017). Не все показатели обязаны иметь метку — отсутствие в этой таблице не запрещает
#: преамбулу, просто снимает возможность сверки (см. Clarifications Q2 spec.md).
INDICATOR_TITLE_ALIASES: dict[str, str] = {
    "Остатки": "План остатков",
    "ОБ-ть": "План оборачиваемости",
}
```

## 3. `app/planning/models.py` — расширение `BatchMeta`

```python
@dataclass(frozen=True, slots=True)
class BatchMeta:
    param_year: int
    param_plan_kind: str
    source_file: str
    row_count: int
    as_of: date | None = None
    # ★ НОВОЕ (research.md R6): метки пропущенных до первой шапки блока строк преамбулы.
    # Пустой кортеж — штатный случай (нет преамбулы либо раскладка её не предполагает).
    skipped_preamble: tuple[str, ...] = ()
```

`PlanOutputRow` не меняется составом полей — все нужные поля (`contract_type_code`,
`revenue`/`margin`/`turnover_months`) уже добавлены F9.1; эта фича лишь заполняет их из новых
раскладок.

## 4. `app/planning/parser.py` — сигнатура и внутреннее устройство

```python
def parse_plan_output(
    file_bytes: bytes,
    *,
    plan_kind: PlanKind,
    year: int,
    source_file: str,
    indicator: str = layouts.INDICATOR_CODE,   # ★ НОВЫЙ параметр, дефолт = «План выпуска»
) -> tuple[list[PlanOutputRow], BatchMeta]: ...
```

Диспетчеризация (заменяет текущий `if plan_kind == "Годовой": ... elif ... == "Оперативный": ...`):

```python
if plan_kind == "Оперативный":
    if indicator != layouts.INDICATOR_CODE:
        raise ParsingError(f"Раскладка не объявлена для (Оперативный, {indicator!r})")
    rows, as_of = _parse_operational(worksheet, year=year, plan_kind=plan_kind)
    skipped: tuple[str, ...] = ()
elif plan_kind == "Годовой":
    layout = indicators.LAYOUT_BY_INDICATOR.get(indicator)
    if layout == "block":
        rows, skipped = _parse_annual(worksheet, year=year, plan_kind=plan_kind, indicator=indicator)
        as_of = None
    elif layout == "flat":
        rows = _parse_sales(worksheet, year=year, plan_kind=plan_kind, indicator=indicator)
        as_of = None
        skipped = ()
    else:
        raise ParsingError(f"Раскладка не объявлена для (Годовой, {indicator!r})")
else:
    raise ParsingError(f"Неизвестный вид плана: {plan_kind!r}")
```

`_parse_annual` расширяется параметром `indicator`:
- строки ДО первого успешно распознанного заголовка собираются в `skipped: list[str]` вместо
  немедленного `ParsingError` (research.md R1); если распознанная преамбульная строка текстом
  совпадает с `indicators.INDICATOR_TITLE_ALIASES` и её значение — показатель, отличный от параметра
  `indicator`, — немедленный `ParsingError` (FR-017/Clarifications Q2), иначе строка просто копится;
- значение ячейки кладётся в поле `measures.BLOCK_LAYOUT_MEASURE[indicator]` вместо жёстко
  зашитого `mass_g` (research.md R2);
- `_register_unique`/агрегатная логика (`_extract_annual_aggregates`) не меняются — они уже общие для
  любых числовых значений блока, независимо от того, в какую меру они лягут.

`_parse_sales` (новая функция, research.md R3) — отдельно, без переиспользования `_parse_operational`.

`extract_source_aggregates` получает параметр `indicator`; возвращает `[]`, если
`indicators.LAYOUT_BY_INDICATOR.get(indicator) == "flat"` (FR-012), иначе поведение не меняется
(`_extract_annual_aggregates` уже общая по мере — она читает числа, не зная, в какую меру они попадут).

## 5. `app/planning/writer.py` — `WritePayload.negative_margin_rows`

```python
@dataclass(frozen=True, slots=True)
class WritePayload:
    batch: dict[str, Any]
    facts: list[dict[str, Any]] = field(default_factory=list)
    defaults_applied: int = 0
    # ★ НОВОЕ (research.md R6): число строк, где мера margin < 0 — не претензия (диапазон уже
    # допускает отрицательное значение, R9), а факт для аудита (Clarifications Q3).
    negative_margin_rows: int = 0
```

`build_write_payload` считает `negative_margin_rows` в том же проходе, где уже вызывается
`measures.measure_values(row)` для проверки диапазона/точности — дополнительного прохода по строкам не
требуется. `write_plan_version` логирует значение, если оно `> 0`, тем же способом, что и
`defaults_applied` (см. writer.py, существующий `if payload.defaults_applied: log.info(...)`).

## 6. `app/planning/reconciliation.py` — обобщение на меру и показатель (research.md R7)

```python
@dataclass(frozen=True, slots=True)
class RegistryRow:
    period: date
    direction_code: str
    analytic_group_code: str
    contract_type_code: str
    mass_g: Decimal | None
    revenue: Decimal | None
    margin: Decimal | None
    turnover_months: Decimal | None
```

- `fetch_current_registry_rows` читает все четыре меры (не только `mass_g`) и принимает `indicator_code`
  параметром вместо жёстко зашитого `layouts.INDICATOR_CODE`; проверка «масса не пуста, раз она
  объявлена показателю» (существующий инвариант) обобщается на «мера, объявленная показателю
  (`measures.BLOCK_LAYOUT_MEASURE` для блочных, полный список для продаж), не пуста».
- `build_registry_index`/`compare_leaf_rows` сравнивают меры, присутствующие в строке ИСТОЧНИКА
  (`measures.measure_values(row)`), с соответствующими полями `RegistryRow`, а не жёстко `mass_g`.
  `RowDiscrepancy` получает новое поле `measure_code: str` — без него два независимых расхождения
  одной строки «Плана продаж» (например, по массе и по марже) были бы неотличимы друг от друга.
- `compute_aggregate_checks` для блочных показателей суммирует
  `getattr(row, measures.BLOCK_LAYOUT_MEASURE[indicator])`; допуск —
  `tolerance(n_terms, measure_code=measures.BLOCK_LAYOUT_MEASURE[indicator])`.
- `run_reconciliation`: после `fetch_load_batch_or_404` — новый запрос `SELECT DISTINCT
  indicator_code FROM plan_output_fact WHERE load_batch_id = :id`; ровно одно значение → используется
  как `indicator` для `parse_plan_output`/`extract_source_aggregates`/`fetch_current_registry_rows`;
  ноль или больше одного значения → `ReconciliationRejectedError` («версия ссылается на
  несогласованный набор показателей», сигнал рассинхрона, не штатный случай).
- Для показателя «План продаж» `aggregate_checks` всегда `[]` (агрегатов в источнике нет, R3/FR-012) —
  это явно описано в контракте сверки (`contracts/reconciliation-by-measure.md`), не оставлено как
  подразумеваемое поведение.

## 7. `app/planning/template.py` — шаблон по показателю

```python
def build_plan_template(
    plan_kind: PlanKind,
    *,
    directions: list[str],
    analytic_groups: list[str],
    indicator: str = "План выпуска",              # ★ НОВЫЙ параметр, дефолт — обратная совместимость
) -> bytes: ...
```

- Для `indicators.LAYOUT_BY_INDICATOR[indicator] == "block"`: `_build_annual`, но `directions`
  предварительно отфильтрован от `indicators.TEMPLATE_DIRECTIONS_EXCLUDED.get(indicator, frozenset())`
  — фильтрация делается ДО вызова `_build_annual` (в `build_plan_template`, не внутри
  `_build_annual`), чтобы функция построения листа осталась в неведении о показателе.
- Для `indicator == "План продаж"`: новая `_build_sales(indicator)` — плоский лист только с
  шапкой «Период | Направление | Вид договора | Аналитическая группа | Масса | Выручка | Маржа»
  (без строк-подсказок: раскладка без структуры «блок = направление», перечислять примеры
  направлений/групп заранее не нужно — оператор сам заполняет каждую строку).
- Для `plan_kind == "Оперативный"`: поведение не меняется (`indicator` игнорируется, как и сегодня;
  единственная известная оперативная раскладка — план выпуска).

## 8. `app/routers/plan_output.py` — параметр `indicator`

- `IndicatorParam = Literal["План выпуска", "План остатков", "План оборачиваемости", "План продаж"]`
  (research.md R5).
- `POST /load`: `indicator: IndicatorParam = Form(default="План выпуска", description=...)`, передаётся
  в `parse_plan_output(..., indicator=indicator)`; при непустом `meta.skipped_preamble` —
  `log.info("Пропущены строки преамбулы перед первой шапкой блока: %s", meta.skipped_preamble)`.
- `GET /template`: `indicator: IndicatorParam = Query(default="План выпуска", description=...)` —
  дефолт по ТОЙ ЖЕ причине, что и на `/load` (обратная совместимость: существующий фронтенд вызывает
  `/template` без показателя, и его правка — F9.3, не эта фича); передаётся в
  `build_plan_template(..., indicator=indicator)`. Имя файла для «Плана выпуска» НЕ меняется
  (`shablon-godovoy.xlsx`/`shablon-operativny.xlsx` — контракт v1,
  `specs/007-shablony-i-filtry/contracts/template-endpoint-v1.md`); для трёх новых показателей
  добавляется слаг (`_INDICATOR_FILENAME_SLUGS`), у которых прежнего имени и не существовало.
- JSON-тело ответа `/load` не меняется составом полей (см. research.md R6 — оба новых факта живут в
  логе, не в ответе).

## 9. Соответствие требованиям spec

| FR | Где закрыто |
|---|---|
| FR-001 | §8 (`indicator` параметром, дефолт «План выпуска») |
| FR-002, FR-020 | §2 `LAYOUT_BY_INDICATOR`, §4 диспетчеризация с явным отказом (research.md R4) |
| FR-003 | §3 `BatchMeta.skipped_preamble`, §4 сбор преамбулы (research.md R1/R6) |
| FR-004 | без изменений кода — уже верно (шапка читается по подписи) |
| FR-005 | §1 `BLOCK_LAYOUT_MEASURE`, §4 запись в нужное поле (research.md R2) |
| FR-006…FR-010 | §4 `_parse_sales` (research.md R3) |
| FR-011 | §4 (блочная раскладка не задаёт `contract_type_code`, как и сегодня) |
| FR-012 | §4 `extract_source_aggregates` (флаг `flat`) |
| FR-013 | §6 (допуск по мере через `BLOCK_LAYOUT_MEASURE`, контракт `reconciliation-by-measure.md`) |
| FR-014 | §2 `TEMPLATE_DIRECTIONS_EXCLUDED`, §7 (research.md R8) |
| FR-015, FR-016 | §7 |
| FR-017 | §2 `INDICATOR_TITLE_ALIASES`, §4 (сверка титула с параметром) |
| FR-018 | §4 (парсер по-прежнему без БД/HTTP; ссылочная валидация — вне парсера) |
| FR-019 | тесты — синтетические фикстуры (`tests/fixtures_planning.py`, расширение) |
| FR-021 | §1 `MEASURE_RANGE[MARGIN]`, §5 `WritePayload.negative_margin_rows` + лог (research.md R6/R9) |
| FR-022 | `writer._measure_problems` (ослабление INV-5 для многомерных показателей, Clarifications Q6) |
