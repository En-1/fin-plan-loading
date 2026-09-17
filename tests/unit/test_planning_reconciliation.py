"""Сверка загруженного плана с источником (F5) — чистая логика, без HTTP.

specs/004-sverka-s-istochnikom/spec.md: US1 (построчно), US2 (контрольные суммы), US3 (число строк).
Инварианты INV-J…INV-Q — data-model.md §6. `fetch_current_registry_rows`/`fetch_load_batch_or_404`
проверяются отдельно (нужна БД) — здесь только чистые функции сравнения/допуска на фикстурах,
переиспользующих `DIMENSIONS` из `test_planning_writer.py` (тот же канон справочников, без БД).
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app.planning.measures import DEFAULT_CONTRACT_TYPE
from app.planning.models import AggregateScope, PlanOutputRow, SourceAggregate
from app.planning.parser import extract_source_aggregates, parse_plan_output
from app.planning.reconciliation import (
    ReconciliationNotFoundError,
    ReconciliationRejectedError,
    RegistryRow,
    build_registry_index,
    check_row_count,
    compare_leaf_rows,
    compute_aggregate_checks,
    fetch_current_registry_rows,
    fetch_load_batch_or_404,
    tolerance,
    validate_dimensions,
)
from app.planning.writer import write_plan_version
from tests.fixtures_planning import annual_fixture_canon_cells, workbook_bytes
from tests.unit.test_planning_writer import DIMENSIONS

YEAR = 2026

#: Аггрегатно-сверочные тесты (блочная механика — подытоги, «ИТОГ», допуск) идут через «План
#: остатков»: «План выпуска» с F11.1 (specs/014-mass-fine-measure) стал плоским и агрегатов
#: (extract_source_aggregates) не несёт — тот же приём, что в test_planning_writer.py/
#: test_planning_parser.py (_OSTATKI).
_OSTATKI = "План остатков"


def _source() -> tuple[list, list]:
    rows, _meta = parse_plan_output(
        workbook_bytes(annual_fixture_canon_cells()),
        plan_kind="Годовой",
        year=YEAR,
        source_file="f.xlsx",
        indicator=_OSTATKI,
    )
    aggregates = extract_source_aggregates(
        workbook_bytes(annual_fixture_canon_cells()),
        plan_kind="Годовой",
        year=YEAR,
        indicator=_OSTATKI,
    )
    return rows, aggregates


def _perfect_registry_rows(rows) -> list[RegistryRow]:
    """Регистр, идеально согласованный с источником — база для внесения искажений в тестах."""
    group_index = DIMENSIONS.analytic_group
    return [
        RegistryRow(
            period=row.period,
            direction_code=row.direction_code,
            analytic_group_code=group_index[row.analytic_group_code],
            # Блочная раскладка вида договора не несёт: и запись, и сверка подставляют один
            # и тот же дефолт — иначе сверка искала бы строку по другому ключу, чем записанный.
            contract_type_code=DEFAULT_CONTRACT_TYPE,
            mass_g=row.mass_g,
            # «План остатков» несёт ровно одну меру — остальные у него не объявлены.
            revenue=None,
            margin=None,
            turnover_months=None,
        )
        for row in rows
    ]

# --- FR-007/INV-N: формула допуска -------------------------------------------


def test_tolerance_minimum_for_small_n():
    assert tolerance(0) == Decimal("0.01")
    assert tolerance(1) == Decimal("0.01")
    assert tolerance(2) == Decimal("0.01")


def test_tolerance_scales_with_n():
    assert tolerance(3) == Decimal("0.015")
    assert tolerance(420) == Decimal("2.10")


def test_tolerance_monotonic():
    values = [tolerance(n) for n in range(0, 1000, 7)]
    assert values == sorted(values)


# --- FR-014: ссылочная целостность измерений при сверке ----------------------


def test_validate_dimensions_rejects_unknown_group():
    rows, aggregates = _source()
    bad_rows = [replace(rows[0], analytic_group_code="Обручальные кольца"), *rows[1:]]
    with pytest.raises(ReconciliationRejectedError, match="Сверка отклонена целиком"):
        validate_dimensions(bad_rows, aggregates, DIMENSIONS)


def test_validate_dimensions_accepts_known_labels():
    rows, aggregates = _source()
    validate_dimensions(rows, aggregates, DIMENSIONS)  # не должно бросать


# --- US1 (FR-003/004/005): построчная сверка ---------------------------------


def test_compare_leaf_rows_perfect_match_has_no_discrepancies():
    rows, _ = _source()
    registry_index = build_registry_index(_perfect_registry_rows(rows))
    assert compare_leaf_rows(rows, registry_index, DIMENSIONS.analytic_group) == []


def test_compare_leaf_rows_value_mismatch_pinpoints_exact_cell():
    """INV-L: искажение ОДНОЙ строки регистра — ровно одно расхождение, верная дельта."""
    rows, _ = _source()
    registry_rows = _perfect_registry_rows(rows)
    target = next(r for r in registry_rows if r.direction_code == "ВЭД")
    distorted = [
        replace(r, mass_g=r.mass_g + Decimal("0.50")) if r is target else r for r in registry_rows
    ]
    registry_index = build_registry_index(distorted)

    discrepancies = compare_leaf_rows(rows, registry_index, DIMENSIONS.analytic_group)

    assert len(discrepancies) == 1
    d = discrepancies[0]
    assert d.kind == "value_mismatch"
    assert d.direction_code == "ВЭД"
    assert d.measure_code == "mass_g"
    assert d.delta == Decimal("0.50")
    assert d.sheet == "Лист1"
    assert d.row is not None and d.column is not None


def test_compare_leaf_rows_missing_row_reported():
    """INV-M: строка источника без пары в регистре — `missing_in_registry`, `actual`/`delta` пусты."""
    rows, _ = _source()
    registry_rows = _perfect_registry_rows(rows)
    target = next(r for r in registry_rows if r.direction_code == "ОПТ остатки")
    without_target = [r for r in registry_rows if r is not target]
    registry_index = build_registry_index(without_target)

    discrepancies = compare_leaf_rows(rows, registry_index, DIMENSIONS.analytic_group)

    assert len(discrepancies) == 1
    d = discrepancies[0]
    assert d.kind == "missing_in_registry"
    assert d.direction_code == "ОПТ остатки"
    assert d.actual is None
    assert d.delta is None


def test_compare_leaf_rows_ignores_extra_registry_rows():
    """Граница из plan.md (решение 4): строка регистра без пары в источнике — не расхождение."""
    rows, _ = _source()
    registry_rows = _perfect_registry_rows(rows)
    extra = RegistryRow(
        period=date(YEAR, 1, 1),
        direction_code="Казахстан",
        analytic_group_code="00006",
        contract_type_code=DEFAULT_CONTRACT_TYPE,
        mass_g=Decimal("999.99"),
        revenue=None,
        margin=None,
        turnover_months=None,
    )
    registry_index = build_registry_index([*registry_rows, extra])

    assert compare_leaf_rows(rows, registry_index, DIMENSIONS.analytic_group) == []


# --- US2 (FR-006/007/008): контрольные суммы ---------------------------------


def test_compute_aggregate_checks_all_within_tolerance_on_real_fixture():
    """Реалистичный годовой файл: 11 контрольных сумм, ВСЕ в пределах допуска (роадмап F5:
    расхождение ~0.03 г на грандтотале при допуске ≥2.10 — здесь фикстура меньше, но тот же эффект.
    """
    rows, aggregates = _source()
    registry_rows = _perfect_registry_rows(rows)

    checks = compute_aggregate_checks(
        aggregates, rows, registry_rows, DIMENSIONS.analytic_group, indicator=_OSTATKI
    )

    assert len(checks) == 11
    assert all(c.within_tolerance for c in checks)
    # FR-008: проверки «в пределах допуска» ПРИСУТСТВУЮТ в отчёте, не молчаливо опущены.
    assert any(c.delta != 0 for c in checks)  # реальное округление даёт ненулевые, но малые дельты


def test_compute_aggregate_checks_missing_direction_exceeds_tolerance():
    """Пропавшее из регистра направление целиком → подытог/грандтотал этого направления вне допуска."""
    rows, aggregates = _source()
    registry_rows = [r for r in _perfect_registry_rows(rows) if r.direction_code != "ВЭД"]

    checks = compute_aggregate_checks(
        aggregates, rows, registry_rows, DIMENSIONS.analytic_group, indicator=_OSTATKI
    )

    vad_subtotal_year = next(
        c for c in checks if c.label == "подытог направления (Год)" and c.scope.direction_code == "ВЭД"
    )
    assert not vad_subtotal_year.within_tolerance
    assert vad_subtotal_year.actual == Decimal("0")

    # Направление ОПТ заявки не тронуто — его проверки остаются в допуске.
    opt_checks = [c for c in checks if c.scope.direction_code == "ОПТ заявки"]
    assert opt_checks and all(c.within_tolerance for c in opt_checks)


def test_compute_aggregate_checks_n_terms_from_source_not_registry():
    """INV-O: допуск считается по источнику — пропажа строк регистра не уменьшает N/допуск."""
    rows, aggregates = _source()
    full_registry = _perfect_registry_rows(rows)
    reduced_registry = [r for r in full_registry if r.direction_code != "ВЭД"]

    checks_full = compute_aggregate_checks(
        aggregates, rows, full_registry, DIMENSIONS.analytic_group, indicator=_OSTATKI
    )
    checks_reduced = compute_aggregate_checks(
        aggregates, rows, reduced_registry, DIMENSIONS.analytic_group, indicator=_OSTATKI
    )

    def _tolerance_of(checks, label, direction):
        return next(
            c.tolerance for c in checks if c.label == label and c.scope.direction_code == direction
        )

    tol_full = _tolerance_of(checks_full, "подытог направления (Год)", "ВЭД")
    tol_reduced = _tolerance_of(checks_reduced, "подытог направления (Год)", "ВЭД")
    assert tol_full == tol_reduced  # тот же N (из source_rows), допуск не «подстроился»


def test_compute_aggregate_checks_itog_block_scope_wildcards_direction():
    """Блок «ИТОГ» (см. data-model.md §3): группа зафиксирована, направление — нет (сумма по всем)."""
    rows, aggregates = _source()
    registry_rows = _perfect_registry_rows(rows)
    checks = compute_aggregate_checks(
        aggregates, rows, registry_rows, DIMENSIONS.analytic_group, indicator=_OSTATKI
    )

    itog_checks = [c for c in checks if c.label in {"блок ИТОГ", "блок ИТОГ (Год)"}]
    assert itog_checks
    assert all(c.scope.direction_code is None for c in itog_checks)
    assert all(c.scope.analytic_group_code is not None for c in itog_checks)


# --- US3 (FR-009): число строк -----------------------------------------------


class _FakeBatch:
    def __init__(self, row_count: int) -> None:
        self.row_count = row_count


def test_check_row_count_match():
    check = check_row_count(9, _FakeBatch(9))
    assert check.match is True
    assert check.source_count == check.load_batch_row_count == 9


def test_check_row_count_mismatch():
    check = check_row_count(10, _FakeBatch(9))
    assert check.match is False
    assert check.source_count == 10
    assert check.load_batch_row_count == 9


# --- AggregateScope — сериализуемость (для report_to_jsonable) --------------


def test_aggregate_scope_defaults_are_all_none():
    assert AggregateScope() == AggregateScope(
        period=None, direction_code=None, analytic_group_code=None
    )


# --- fetch_load_batch_or_404 / fetch_current_registry_rows (нужна БД) --------


async def test_fetch_load_batch_or_404_raises_for_unknown_id(planning_sessionmaker):
    async with planning_sessionmaker() as session:
        with pytest.raises(ReconciliationNotFoundError, match="999"):
            await fetch_load_batch_or_404(session, 999)


async def test_fetch_load_batch_or_404_returns_batch(planning_sessionmaker):
    rows, meta = parse_plan_output(
        workbook_bytes(annual_fixture_canon_cells()),
        plan_kind="Годовой",
        year=YEAR,
        source_file="f.xlsx",
        indicator=_OSTATKI,
    )
    async with planning_sessionmaker() as session:
        result = await write_plan_version(session, rows, meta, loaded_by="tester@karatov.co")
        batch = await fetch_load_batch_or_404(session, result.load_batch_id)
        assert batch.id == result.load_batch_id
        assert batch.param_year == YEAR
        assert batch.param_plan_kind == "Годовой"


async def test_fetch_current_registry_rows_filters_by_plan_kind_and_year(planning_sessionmaker):
    rows, meta = parse_plan_output(
        workbook_bytes(annual_fixture_canon_cells()),
        plan_kind="Годовой",
        year=YEAR,
        source_file="f.xlsx",
        indicator=_OSTATKI,
    )
    async with planning_sessionmaker() as session:
        await write_plan_version(session, rows, meta, loaded_by="tester@karatov.co")

        allowed_measures = frozenset({"mass_g"})
        registry_rows = await fetch_current_registry_rows(
            session,
            plan_kind_code="Годовой",
            year=YEAR,
            indicator_code=_OSTATKI,
            allowed_measures=allowed_measures,
        )
        assert len(registry_rows) == len(rows) == 9

        assert await fetch_current_registry_rows(
            session,
            plan_kind_code="Оперативный",
            year=YEAR,
            indicator_code=_OSTATKI,
            allowed_measures=allowed_measures,
        ) == []
        assert await fetch_current_registry_rows(
            session,
            plan_kind_code="Годовой",
            year=YEAR + 1,
            indicator_code=_OSTATKI,
            allowed_measures=allowed_measures,
        ) == []

# ---------------------------------------------------------------------------
# F9.1 — допуск по мере и шестое измерение в ключах сверки
# ---------------------------------------------------------------------------


def test_tolerance_defaults_to_mass_rule() -> None:
    """Прежнее правило массы не изменилось: `max(0.01, 0.005 × N)`."""
    assert tolerance(1) == Decimal("0.01")
    assert tolerance(100) == Decimal("0.500")


@pytest.mark.parametrize(
    "measure_code", ["mass_g", "revenue", "margin", "turnover_months"]
)
def test_tolerance_is_declared_per_measure(measure_code: str) -> None:
    """Допуск берётся по мере. Сегодня числа СОВПАДАЮТ у всех четырёх — и это не совпадение
    задним числом: `0.005` есть половина шага округления до 2 знаков, а шаг у граммов, рублей и
    месяцев одинаков. Раздельное объявление нужно затем, чтобы смена точности одной меры не
    поменяла молча допуск остальных."""
    assert tolerance(100, measure_code) == Decimal("0.500")
    assert tolerance(1, measure_code) == Decimal("0.01")


def test_tolerance_of_unknown_measure_fails_loudly() -> None:
    """Опечатка в коде меры — падение, а не молчаливый допуск массы по умолчанию."""
    with pytest.raises(KeyError):
        tolerance(10, "mass_kg")


def test_registry_index_separates_contract_types() -> None:
    """Без вида договора в ключе вторая строка ПЕРЕЗАПИСАЛА бы первую в словаре, и сверка
    сравнивала бы источник не с тем, с чем думает."""
    rows, _ = _source()
    base = _perfect_registry_rows(rows)[:1]
    other = replace(base[0], contract_type_code="С давальцем", mass_g=Decimal("777.00"))

    index = build_registry_index([*base, other])

    assert len(index) == 2
    assert index[
        (
            base[0].period,
            base[0].direction_code,
            base[0].analytic_group_code,
            DEFAULT_CONTRACT_TYPE,
        )
    ] == {"mass_g": base[0].mass_g}
    assert index[
        (
            base[0].period,
            base[0].direction_code,
            base[0].analytic_group_code,
            "С давальцем",
        )
    ] == {"mass_g": Decimal("777.00")}


def test_source_row_without_contract_type_matches_the_default_key() -> None:
    """Источник без разреза сверяется с тем же дефолтом, под которым строка записана."""
    rows, _ = _source()
    registry_index = build_registry_index(_perfect_registry_rows(rows))

    assert compare_leaf_rows(rows, registry_index, DIMENSIONS.analytic_group) == []


def test_row_written_under_another_contract_type_is_reported_as_missing() -> None:
    """Строка регистра под другим видом договора — НЕ пара строке источника.

    Иначе сверка «нашла» бы план по давальцу вместо плана по покупателю и промолчала.
    """
    rows, _ = _source()
    moved = [
        replace(row, contract_type_code="С давальцем")
        for row in _perfect_registry_rows(rows)
    ]
    registry_index = build_registry_index(moved)

    discrepancies = compare_leaf_rows(rows, registry_index, DIMENSIONS.analytic_group)

    assert discrepancies
    assert {d.kind for d in discrepancies} == {"missing_in_registry"}


# ---------------------------------------------------------------------------
# F9.2 — сверка обобщена на меру/показатель (specs/011-raskladki-po-pokazatelyu)
# ---------------------------------------------------------------------------


def test_compute_aggregate_checks_sums_turnover_not_mass() -> None:
    """Показатель «План оборачиваемости»: контрольная сумма считается по `turnover_months`, а не
    по массе — «Год»/подытог этой меры является суммой месяцев (не средним), см.
    contracts/reconciliation-by-measure.md §3.
    """
    source_rows = [
        PlanOutputRow(
            period=date(YEAR, 1, 1),
            indicator_code="План оборачиваемости",
            plan_kind_code="Годовой",
            direction_code="ВЭД",
            analytic_group_code="Бриллианты",
            turnover_months=Decimal("0.50"),
        ),
        PlanOutputRow(
            period=date(YEAR, 2, 1),
            indicator_code="План оборачиваемости",
            plan_kind_code="Годовой",
            direction_code="ВЭД",
            analytic_group_code="Бриллианты",
            turnover_months=Decimal("0.50"),
        ),
    ]
    registry_rows = [
        RegistryRow(
            period=row.period,
            direction_code=row.direction_code,
            analytic_group_code="00001",
            contract_type_code=DEFAULT_CONTRACT_TYPE,
            mass_g=None,
            revenue=None,
            margin=None,
            turnover_months=row.turnover_months,
        )
        for row in source_rows
    ]
    aggregates = [
        SourceAggregate(
            sheet="Лист1",
            row=5,
            column="P",
            scope=AggregateScope(direction_code="ВЭД", analytic_group_code="Бриллианты"),
            expected_value=Decimal("1.00"),  # «Год» = сумма 0.5 + 0.5, не среднее
            label="столбец Год",
        )
    ]

    checks = compute_aggregate_checks(
        aggregates,
        source_rows,
        registry_rows,
        {"Бриллианты": "00001"},
        indicator="План оборачиваемости",
    )

    assert len(checks) == 1
    assert checks[0].actual == Decimal("1.00")
    assert checks[0].within_tolerance


def test_compute_aggregate_checks_empty_for_indicator_without_block_measure() -> None:
    """«План продаж» не объявляет единственную блочную меру — контрольных сумм нет, даже если
    `aggregates` почему-то не пуст (защита от рассинхрона; штатно `extract_source_aggregates`
    и так возвращает `[]` для этого показателя, FR-012).
    """
    stray_aggregate = SourceAggregate(
        sheet="Лист1",
        row=1,
        column="A",
        scope=AggregateScope(),
        expected_value=Decimal("1"),
        label="аномалия",
    )

    assert compute_aggregate_checks([], [], [], {}, indicator="План продаж") == []
    assert (
        compute_aggregate_checks([stray_aggregate], [], [], {}, indicator="План продаж") == []
    )


# ---------------------------------------------------------------------------
# F11.1 — «План выпуска» стал плоским: контрольные суммы исчезают (обнаружено /speckit-analyze,
# см. spec.md → Assumptions «Обнаруженное следствие»), построчная сверка несёт новую меру.
# ---------------------------------------------------------------------------


def test_flat_output_has_no_aggregate_checks() -> None:
    """Годовой «План выпуска» (плоская раскладка) не даёт агрегатов — `extract_source_aggregates`
    уже устроен так для любого показателя с `LAYOUT_BY_INDICATOR == "flat"` (F9.2 механизм,
    contracts/reconciliation-by-measure.md §3). До F11.1 «План выпуска» был ЕДИНСТВЕННЫМ плоским
    показателем с настоящими агрегатами («Год»/подытог) — эта фича снимает то покрытие, которое
    реально работало; построчная сверка и число строк не ослабляются (см. тест ниже)."""
    from tests.fixtures_planning import flat_output_annual_fixture_cells

    rows, _meta = parse_plan_output(
        workbook_bytes(flat_output_annual_fixture_cells()), plan_kind="Годовой", year=YEAR,
        source_file="f.xlsx",
    )
    aggregates = extract_source_aggregates(
        workbook_bytes(flat_output_annual_fixture_cells()), plan_kind="Годовой", year=YEAR
    )
    assert aggregates == []
    checks = compute_aggregate_checks(aggregates, rows, [], {}, indicator="План выпуска")
    assert checks == []


def test_flat_output_row_comparison_covers_mass_fine_g() -> None:
    """Построчная сверка сравнивает `mass_fine_g` наравне с `mass_g` без правки кода —
    `measures.measure_values(row)` уже общий по `MEASURE_CODES` (расхождение по новой мере
    обнаруживается, не игнорируется молча)."""
    from tests.fixtures_planning import flat_output_annual_fixture_cells

    rows, _meta = parse_plan_output(
        workbook_bytes(flat_output_annual_fixture_cells()), plan_kind="Годовой", year=YEAR,
        source_file="f.xlsx",
    )
    group_index = DIMENSIONS.analytic_group
    registry_rows = [
        RegistryRow(
            period=row.period,
            direction_code=row.direction_code,
            analytic_group_code=group_index[row.analytic_group_code],
            contract_type_code=DEFAULT_CONTRACT_TYPE,
            mass_g=row.mass_g,
            revenue=None,
            margin=None,
            turnover_months=None,
            mass_fine_g=(
                row.mass_fine_g + Decimal("1.00")
                if row.mass_fine_g is not None
                else row.mass_fine_g
            ),
        )
        for row in rows
    ]
    registry_index = build_registry_index(registry_rows)
    discrepancies = compare_leaf_rows(rows, registry_index, group_index)
    mismatched = [d for d in discrepancies if d.measure_code == "mass_fine_g"]
    assert mismatched, "расхождение по mass_fine_g обязано обнаруживаться сверкой"
