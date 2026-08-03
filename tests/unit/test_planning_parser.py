"""Тесты парсера «План выпуска» (F3) — только синтетические фикстуры (Clarifications Q3).

specs/002-excel-parsing-plan-output/spec.md: US1 (годовой), US2 (оперативный),
US3 (детерминированный отказ).
"""
from __future__ import annotations

import ast
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.planning.models import AggregateScope, ParsingError
from app.planning.parser import extract_source_aggregates, parse_plan_output
from tests.fixtures_planning import (
    annual_fixture_cells,
    annual_fixture_duplicate_tuple_cells,
    annual_fixture_non_numeric_mass_cells,
    annual_fixture_unrecognized_header_cells,
    annual_fixture_with_empty_cell_cells,
    operational_fixture_cells,
    operational_fixture_invalid_as_of_cells,
    operational_fixture_unrecognized_header_cells,
    operational_fixture_without_asof_cells,
    workbook_bytes,
)

YEAR = 2026


# --------------------------------------------------------------------------- US1: годовой
class TestAnnualHappyPath:
    def _rows(self):
        rows, meta = parse_plan_output(
            workbook_bytes(annual_fixture_cells()),
            plan_kind="Годовой",
            year=YEAR,
            source_file="annual.xlsx",
        )
        return rows, meta

    def test_only_leaf_facts_no_aggregates(self):
        rows, meta = self._rows()
        # 2 реальных блока (ВЭД, Розница) × 2 группы × 3 месяца = 12; блок «ИТОГ» — 0.
        assert len(rows) == 12
        assert meta.row_count == 12
        directions = {row.direction_code for row in rows}
        assert directions == {"ВЭД", "Розница"}
        assert "ИТОГ" not in directions

    def test_period_and_mass_correct(self):
        rows, _ = self._rows()
        target = next(
            r for r in rows if r.direction_code == "ВЭД" and r.analytic_group_code == "Бриллианты"
            and r.period == date(YEAR, 1, 1)
        )
        assert target.mass_g == Decimal("100.00")
        assert target.indicator_code == "План выпуска"
        assert target.plan_kind_code == "Годовой"

    def test_no_year_column_or_subtotal_leaked(self):
        rows, _ = self._rows()
        # Ни одна строка не должна нести "Год"-подобное значение как analytic_group или период.
        assert all(row.analytic_group_code in {"Бриллианты", "Массовка"} for row in rows)


# ----------------------------------------------------------------------- US2: оперативный
class TestOperationalHappyPath:
    def _result(self):
        return parse_plan_output(
            workbook_bytes(operational_fixture_cells()),
            plan_kind="Оперативный",
            year=YEAR,
            source_file="operational.xlsx",
        )

    def test_direction_is_sentinel_itogo(self):
        rows, _ = self._result()
        assert all(row.direction_code == "Итого" for row in rows)

    def test_banner_not_leaked_asof_in_meta(self):
        rows, meta = self._result()
        labels = {row.analytic_group_code for row in rows}
        assert "По заявкам" not in labels
        assert meta.as_of == date(YEAR, 7, 21)

    def test_empty_cell_is_absence_not_zero(self):
        rows, meta = self._result()
        # Бриллианты: июль+август (2 строки); Массовка: только июль (август пуст).
        assert meta.row_count == 3
        massovka_months = {r.period.month for r in rows if r.analytic_group_code == "Массовка"}
        assert massovka_months == {7}


# --------------------------------------------------------------- US3: детерминированный отказ
class TestDeterministicRejection:
    def test_rejects_non_numeric_mass(self):
        with pytest.raises(ParsingError) as exc_info:
            parse_plan_output(
                workbook_bytes(annual_fixture_non_numeric_mass_cells()),
                plan_kind="Годовой",
                year=YEAR,
                source_file="broken.xlsx",
            )
        error = exc_info.value
        assert error.sheet is not None
        assert error.column == "D"
        # Регрессия: строка ошибки должна быть РЕАЛЬНЫМ номером строки Excel (D4 —
        # строка 4), а не смещённой на worksheet.min_row (блок начинается с row 3).
        assert error.row == 4

    def test_rejects_unrecognized_month_header_annual(self):
        with pytest.raises(ParsingError):
            parse_plan_output(
                workbook_bytes(annual_fixture_unrecognized_header_cells()),
                plan_kind="Годовой",
                year=YEAR,
                source_file="broken.xlsx",
            )

    def test_rejects_unrecognized_month_header_operational(self):
        with pytest.raises(ParsingError):
            parse_plan_output(
                workbook_bytes(operational_fixture_unrecognized_header_cells()),
                plan_kind="Оперативный",
                year=YEAR,
                source_file="broken.xlsx",
            )

    def test_rejects_duplicate_dimension_tuple(self):
        with pytest.raises(ParsingError, match="Повторяющийся кортеж"):
            parse_plan_output(
                workbook_bytes(annual_fixture_duplicate_tuple_cells()),
                plan_kind="Годовой",
                year=YEAR,
                source_file="broken.xlsx",
            )

    def test_rejects_invalid_as_of_date(self):
        """«На 32.13»: форма метки верна, календарь — нет.

        Регрессия F4 (FR-023 specs/003-zapis-plana-v-registr): раньше `date()` бросал
        `ValueError` мимо контракта отказа — наружу ушла бы 500 вместо 400.
        """
        with pytest.raises(ParsingError, match="Некорректная дата версии"):
            parse_plan_output(
                workbook_bytes(operational_fixture_invalid_as_of_cells()),
                plan_kind="Оперативный",
                year=YEAR,
                source_file="broken.xlsx",
            )

    def test_rejects_empty_workbook_annual(self):
        with pytest.raises(ParsingError, match="ни одного блока-заголовка"):
            parse_plan_output(
                workbook_bytes({}),
                plan_kind="Годовой",
                year=YEAR,
                source_file="empty.xlsx",
            )

    def test_rejects_empty_workbook_operational(self):
        with pytest.raises(ParsingError, match="не найдена шапка месяцев"):
            parse_plan_output(
                workbook_bytes({}),
                plan_kind="Оперативный",
                year=YEAR,
                source_file="empty.xlsx",
            )

    def test_rejects_non_xlsx_bytes(self):
        """Не zip-файл (пустые байты/битая загрузка/не тот формат) — ParsingError, не сырое
        исключение openpyxl/zipfile."""
        with pytest.raises(ParsingError, match="не является корректным .xlsx"):
            parse_plan_output(
                b"this is not a zip file at all",
                plan_kind="Годовой",
                year=YEAR,
                source_file="garbage.xlsx",
            )

    def test_empty_cell_produces_no_row_not_zero(self):
        rows, meta = parse_plan_output(
            workbook_bytes(annual_fixture_with_empty_cell_cells()),
            plan_kind="Годовой",
            year=YEAR,
            source_file="annual.xlsx",
        )
        assert meta.row_count == 2  # Январь, Февраль — Март пуст, не 0
        assert all(row.mass_g != Decimal("0.00") for row in rows)
        months = {row.period.month for row in rows}
        assert months == {1, 2}

    def test_operational_without_asof_row_still_parses_data(self):
        """Строка «На ДД.ММ» опциональна: без неё первая строка данных не «съедается»."""
        rows, meta = parse_plan_output(
            workbook_bytes(operational_fixture_without_asof_cells()),
            plan_kind="Оперативный",
            year=YEAR,
            source_file="no_asof.xlsx",
        )
        assert meta.as_of is None
        labels = {row.analytic_group_code for row in rows}
        assert labels == {"Бриллианты", "Массовка"}
        assert meta.row_count == 4  # 2 группы × 2 месяца


# ------------------------------------------------------ F5: отбрасываемые агрегаты источника
class TestExtractSourceAggregates:
    """`extract_source_aggregates` (F5) — то, что `_parse_annual` отбрасывает (PR-DROP),
    собранное с координатами и scope. specs/004-sverka-s-istochnikom/data-model.md §1–2.
    """

    def _aggregates(self):
        return extract_source_aggregates(
            workbook_bytes(annual_fixture_cells()), plan_kind="Годовой", year=YEAR
        )

    def test_operational_plan_kind_has_no_aggregates(self):
        """Оперативная раскладка не содержит агрегатов по контракту (parsing-rules.md §2)."""
        aggregates = extract_source_aggregates(
            workbook_bytes(operational_fixture_cells()), plan_kind="Оперативный", year=YEAR
        )
        assert aggregates == []

    def test_total_count_matches_expected_shape(self):
        """2 обычных подытога + блок «ИТОГ» (2 группы + подытог) + «Год» на 4 листовых строках:
        (2+2)×4 (подытог: 3 месяца + Год) + (2 группы × 4 + 1 подытог × 4) = 24 (см. research.md).
        """
        assert len(self._aggregates()) == 24

    def test_direction_subtotal_scope_and_value(self):
        """Подытог блока ВЭД (строка 6): направление фиксировано, группа — нет."""
        subtotals = [a for a in self._aggregates() if a.label == "подытог направления"]
        assert {a.scope.direction_code for a in subtotals} == {"ВЭД", "Розница"}
        jan_vad = next(
            a for a in subtotals if a.scope.direction_code == "ВЭД"
            and a.scope.period == date(YEAR, 1, 1)
        )
        assert jan_vad.expected_value == Decimal("150")
        assert jan_vad.scope.analytic_group_code is None
        assert jan_vad.sheet == "Лист1"
        assert jan_vad.row == 6
        assert jan_vad.column == "D"

    def test_direction_subtotal_year_column(self):
        year_subtotals = [a for a in self._aggregates() if a.label == "подытог направления (Год)"]
        assert len(year_subtotals) == 2
        vad_year = next(a for a in year_subtotals if a.scope.direction_code == "ВЭД")
        assert vad_year.expected_value == Decimal("780")
        assert vad_year.scope.period is None
        assert vad_year.column == "P"

    def test_itog_block_group_scope_wildcards_direction(self):
        """Строка группы в блоке «ИТОГ» (label=группа): направление НЕ фиксировано."""
        itog_rows = [a for a in self._aggregates() if a.label == "блок ИТОГ"]
        assert len(itog_rows) == 6  # 2 группы × 3 месяца
        diamonds_jan = next(
            a for a in itog_rows
            if a.scope.analytic_group_code == "Бриллианты" and a.scope.period == date(YEAR, 1, 1)
        )
        assert diamonds_jan.expected_value == Decimal("100")
        assert diamonds_jan.scope.direction_code is None
        assert diamonds_jan.row == 9

    def test_itog_subtotal_is_grand_total_all_wildcards(self):
        """Подытог блока «ИТОГ» (строка 11, label пуст) — грандтотал: все три поля scope пусты."""
        grand_totals = [a for a in self._aggregates() if a.label == "грандтотал"]
        assert len(grand_totals) == 3  # 3 месяца
        jan = next(a for a in grand_totals if a.expected_value == Decimal("150"))
        assert jan.scope == AggregateScope(period=date(YEAR, 1, 1))  # месяц фиксирован
        assert jan.row == 11

        grand_total_year = next(
            a for a in self._aggregates() if a.label == "грандтотал (Год)"
        )
        assert grand_total_year.expected_value == Decimal("780")
        assert grand_total_year.scope == AggregateScope()

    def test_year_column_on_leaf_row_scope_fixes_direction_and_group(self):
        """Столбец «Год» на обычной листовой строке: направление И группа зафиксированы."""
        year_leaf = [a for a in self._aggregates() if a.label == "столбец Год"]
        assert len(year_leaf) == 4  # 2 блока × 2 группы
        diamonds_vad = next(
            a for a in year_leaf
            if a.scope.direction_code == "ВЭД" and a.scope.analytic_group_code == "Бриллианты"
        )
        assert diamonds_vad.expected_value == Decimal("600")
        assert diamonds_vad.scope.period is None
        assert diamonds_vad.row == 4
        assert diamonds_vad.column == "P"

    def test_expected_value_not_rounded_to_two_places(self):
        """`expected_value` — значение ячейки как есть, БЕЗ `round_mass` (в отличие от листовых
        фактов): контракт data-model.md §1 требует не вносить лишнюю погрешность в эталон.
        """
        cells = annual_fixture_cells()
        cells["D6"] = 150.005  # подытог с третьим знаком — Excel так считает, не мы
        aggregates = extract_source_aggregates(
            workbook_bytes(cells), plan_kind="Годовой", year=YEAR
        )
        subtotal = next(
            a for a in aggregates
            if a.label == "подытог направления" and a.row == 6 and a.column == "D"
        )
        assert subtotal.expected_value == Decimal("150.005")


# --------------------------------------------------------------------------------- Polish
PLANNING_DIR = Path(__file__).resolve().parents[2] / "src" / "app" / "planning"

#: Модули пакета, которым БД нужна по определению (запись — F4). Всё остальное в пакете —
#: «чистое чтение»: к БД не обращается вовсе (SC-004 spec.md 002, Clarifications Q1: ссылочная
#: валидация — за F4). Список задан ОТ ОБРАТНОГО: новый модуль парсера попадёт под проверку
#: автоматически, а не будет молча пропущен из-за незаполненного перечня.
DB_AWARE_MODULES = frozenset({"writer.py", "queries.py", "reconciliation.py"})


def _imported_roots(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules = [node.module]
        else:
            continue
        roots.update(module.split(".")[0] for module in modules)
    return roots


def test_parser_modules_do_not_touch_web_or_db():
    """SC-004 (spec.md 002): парсер — чистое чтение, без FastAPI и без SQLAlchemy."""
    checked = [p for p in PLANNING_DIR.glob("*.py") if p.name not in DB_AWARE_MODULES]
    assert checked, "не найдено ни одного модуля парсера — проверка потеряла смысл"
    for py_file in checked:
        roots = _imported_roots(py_file)
        assert not roots & {"fastapi", "sqlalchemy"}, f"{py_file.name}: запрещённый импорт"


def test_planning_package_has_no_web_imports():
    """Пакет планирования целиком не импортирует FastAPI (раскладка CLAUDE.md, принцип VI).

    Проверка расширена в F4: пакет пополнился модулями записи (`writer.py`, `queries.py`),
    которым SQLAlchemy нужен по определению, — но веб-фреймворк остаётся вне пакета: HTTP
    живёт только в `app/routers/plan_output.py`, что и позволяет тестировать запись без HTTP.
    """
    for py_file in PLANNING_DIR.glob("*.py"):
        assert "fastapi" not in _imported_roots(py_file), f"{py_file}: запрещённый импорт fastapi"
