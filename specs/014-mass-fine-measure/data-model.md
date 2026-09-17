# Data Model: F11.1 — мера «Масса в чистоте» и плоская форма плана выпуска

Целевые сигнатуры и объекты прикладного слоя. Не код — ориентир для `/speckit-tasks` и
`/speckit-implement`; решения и обоснование — [research.md](research.md).

## 1. Схема (`src/db/models.py`, миграция `0008`)

```python
class PlanOutputFact(Base):
    ...
    mass_g: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    mass_fine_g: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)  # НОВОЕ
    revenue: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    margin: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    turnover_months: Mapped[Decimal | None] = mapped_column(Numeric(9, 2), nullable=True)
```

Позиция колонки — сразу после `mass_g` (читаемость diff'а миграции; порядок колонок контрактом
не является, register-contract §1).

Seed (миграция, не code-seed — см. `research.md` R6):
- `dict_plan_measure`: `code="mass_fine_g"`, `name="Масса в чистоте, г"`, `unit="г"`,
  `is_additive=True`, `is_active=True`.
- `plan_indicator_measure`: `indicator_code="План выпуска"`, `measure_code="mass_fine_g"`.

## 2. `src/app/planning/measures.py`

```python
MASS_FINE = "mass_fine_g"
MEASURE_CODES: tuple[str, ...] = (MASS, REVENUE, MARGIN, TURNOVER, MASS_FINE)
MEASURE_RANGE[MASS_FINE] = (Decimal("0"), _MONEY_MAX)
MEASURE_LABEL[MASS_FINE] = "Масса в чистоте"
# MEASURE_TOLERANCE — без изменений кода, строится comprehension'ом по MEASURE_CODES.

BLOCK_LAYOUT_MEASURE: dict[str, str] = {
    # "План выпуска": MASS,  # УДАЛЕНО — больше не блочный показатель ни в одном виде плана
    "План остатков": MASS,
    "План оборачиваемости": TURNOVER,
}
```

## 3. `src/app/planning/indicators.py`

```python
LAYOUT_BY_INDICATOR: dict[str, Layout] = {
    "План выпуска": "flat",       # было "block"
    "План остатков": "block",
    "План оборачиваемости": "block",
    "План продаж": "flat",
}

#: (показатель) → набор мер, которые несёт его ПЛОСКАЯ раскладка, в порядке колонок шаблона.
#: Частичная функция: показатели без плоской раскладки здесь не объявлены (research.md R1).
FLAT_LAYOUT_MEASURES: dict[str, tuple[str, ...]] = {
    "План продаж": (measures.MASS, measures.REVENUE, measures.MARGIN),
    "План выпуска": (measures.MASS, measures.MASS_FINE),
}
```

`TEMPLATE_DIRECTIONS_EXCLUDED`, `INDICATOR_TITLE_ALIASES` — без изменений (не относятся к
предмету пачки; «План выпуска» не входит ни в одну из этих таблиц и после фичи).

## 4. `src/app/planning/parser.py`

```python
def _parse_flat_annual(
    worksheet: Worksheet, *, year: int, plan_kind: str, indicator: str
) -> list[PlanOutputRow]:
    """Было `_parse_sales`. + indicator; набор мер — `indicators.FLAT_LAYOUT_MEASURES[indicator]`
    вместо `_SALES_MEASURE_CODES`; подписи мерных колонок — `measures.MEASURE_LABEL`. Строка без
    единой заполненной меры показателя — ПРОПУСКАЕТСЯ (не `ParsingError`, research.md R4)."""

def _parse_flat_operational(
    worksheet: Worksheet, *, year: int, plan_kind: str, indicator: str
) -> tuple[list[PlanOutputRow], date | None]:
    """НОВАЯ. Переиспользует обнаружение строки «На ДД.ММ» из сегодняшней `_parse_operational`
    (as_of, опционально). Шапка данных — по подписям (Период, Аналитическая группа + меры
    показателя), БЕЗ подписи «Направление» — `direction_code` каждой строки жёстко
    `_OPERATIONAL_SENTINEL_DIRECTION` (research.md R3). Пропуск пустых строк — тот же критерий,
    что у `_parse_flat_annual`."""
```

Диспетчер `parse_plan_output` (сегодня строки ~76-91): ветка `plan_kind == "Оперативный"`
вызывает `_parse_flat_operational`, когда `indicator == "План выпуска"` (единственный показатель
с объявленной оперативной раскладкой — без изменений этого факта, `indicators.py` докстринг);
ветка `plan_kind == "Годовой"` смотрит `LAYOUT_BY_INDICATOR[indicator]`: `"flat"` →
`_parse_flat_annual`, `"block"` → `_parse_annual` (без изменений).

Общий хелпер, вынесенный из сегодняшней `_parse_sales` для переиспользования обеими функциями
(R2/R3): чтение мерных ячеек строки по `indicators.FLAT_LAYOUT_MEASURES[indicator]` → `dict[str,
Decimal]` + пропуск строки без ни одной меры. Имя и точная сигнатура — на усмотрение
`/speckit-implement`, лишь бы не дублировать цикл в обеих функциях.

## 5. `src/app/planning/template.py`

```python
def _build_flat_annual(
    plan_kind: str, indicator: str, directions: list[str], analytic_groups: list[str], year: int
) -> bytes:
    """Заменяет `_build_sales` для сохранения имени, ЛИБО становится общей функцией для обоих
    показателей (см. Structure Decision в plan.md) — читает `FLAT_LAYOUT_MEASURES[indicator]` для
    заголовков мер. Для «Плана продаж» поведение НЕ меняется (пустая шапка, без перебора
    комбинаций — regression FR-007). Для «Плана выпуска» — предзаполняет декартово произведение
    (направление × группа × месяц), см. research.md R7."""

def _build_flat_operational(
    indicator: str, analytic_groups: list[str], year: int
) -> bytes:
    """НОВАЯ, только для «Плана выпуска» (единственный оперативный показатель). Перебирает
    (группа × месяц), без колонки направления; сохраняет опциональную строку «На ДД.ММ»."""
```

`build_plan_template` (диспетчер, сегодня ~90-135): та же логика веток, что у парсера —
`plan_kind == "Оперативный"` → `_build_flat_operational` (только «План выпуска»); `"Годовой"` →
по `LAYOUT_BY_INDICATOR[indicator]`.

## 6. `src/app/planning/writer.py`

```python
# Рядом с _measure_problems (writer.py:186-232), тот же список `problems`, тот же батч-проход
# (writer.py:302-320) — research.md R5/R10.
def _fineness_problems(row: PlanOutputRow) -> list[str]:
    """Пусто, если row.indicator_code != 'План выпуска' или row.mass_fine_g is None.
    Иначе: row.mass_g is None → проблема «чистота без массы»;
    иначе не (0 <= row.mass_fine_g <= row.mass_g) → проблема с обеими границами в сообщении."""
```

`WritePayload` — без новых полей (в отличие от F9.2 `negative_margin_rows`, здесь не нужен новый
факт для аудита: отказ детерминирован и не проходит запись вовсе, аудировать нечего сверх уже
существующего отказа целиком).

## 7. Тестовые каноны (`tests/fixtures_planning.py`)

`DICT_INDICATOR_MEASURES` (или эквивалентный полный канон, см. explorer-отчёт: строки 517,
538-540) — пара `("План выпуска", "mass_fine_g")` добавляется. Канон исключения колонок для
теста схемы миграции (`test_schema_plan_output.py`) — `mass_fine_g` регистрируется как «пришла
миграцией `0008`» по образцу `rows_purged_at`/`0007` (`docs/pitfalls.md`).

## 8. Ключевые инварианты (для критериев приёмки `tasks.md`)

- INV-NEW-1: `plan_output_fact.mass_fine_g` заполнена ⟹ `mass_g` в той же строке заполнена И
  `0 ≤ mass_fine_g ≤ mass_g` (обеспечивается `writer._fineness_problems`, R5).
- INV-NEW-2: строка плоской раскладки без единой заполненной меры показателя не порождает факт
  и не считается ошибкой (обеспечивается парсером, R4); файл, где таких строк 100%, — ошибка
  «файл без данных».
- INV-NEW-3 (регресс): показатели «План остатков», «План оборачиваемости» не видят
  `mass_fine_g` нигде (не в `FLAT_LAYOUT_MEASURES`, не в блочных объявлениях) — их поведение не
  меняется предметом этого окна.
