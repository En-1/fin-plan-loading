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

from app.planning.models import ParsingError
from app.planning.parser import parse_plan_output
from tests.fixtures_planning import (
    annual_fixture_cells,
    annual_fixture_duplicate_tuple_cells,
    annual_fixture_non_numeric_mass_cells,
    annual_fixture_unrecognized_header_cells,
    annual_fixture_with_empty_cell_cells,
    operational_fixture_cells,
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


# --------------------------------------------------------------------------------- Polish
def test_planning_package_has_no_web_imports():
    """SC-004 (spec.md): пакет планирования не импортирует FastAPI/SQLAlchemy."""
    planning_dir = Path(__file__).resolve().parents[2] / "src" / "app" / "planning"
    forbidden_roots = {"fastapi", "sqlalchemy"}

    for py_file in planning_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            else:
                continue
            for module in modules:
                root = module.split(".")[0]
                assert root not in forbidden_roots, f"{py_file}: запрещённый импорт {module}"
