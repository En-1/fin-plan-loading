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
    block_fixture_broken_first_header_cells,
    block_fixture_no_preamble_cells,
    block_fixture_with_preamble_cells,
    flat_output_annual_fixture_cells,
    flat_output_annual_fixture_no_data_rows_cells,
    flat_output_annual_fixture_row_without_measures_cells,
    flat_output_operational_fixture_carryover_cells,
    flat_output_operational_fixture_cells,
    flat_output_operational_fixture_row_without_measures_cells,
    operational_fixture_cells,
    operational_fixture_invalid_as_of_cells,
    operational_fixture_without_asof_cells,
    sales_fixture_cells,
    sales_fixture_duplicate_header_label_cells,
    sales_fixture_itog_row_cells,
    sales_fixture_no_measure_columns_cells,
    sales_fixture_reordered_header_cells,
    sales_fixture_row_without_measures_cells,
    sales_fixture_year_mismatch_cells,
    with_basis_label,
    workbook_bytes,
)

YEAR = 2026


# --------------------------------------------------------------------------- US1: годовой
class TestAnnualHappyPath:
    """Блочная раскладка (research.md R2, specs/014/research.md): проверяется через «План
    остатков» — единственный блочный показатель этой формы, СВОБОДНЫЙ от предмета F11.1.
    «План выпуска» с F11.1 стал плоским — его годовая раскладка проверяется в
    `TestFlatOutputAnnual` ниже, тем же приёмом, каким F9.2 развела показатели по классам."""

    def _rows(self):
        rows, meta = parse_plan_output(
            workbook_bytes(annual_fixture_cells()),
            plan_kind="Годовой",
            year=YEAR,
            source_file="annual.xlsx",
            indicator="План остатков",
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
        assert target.indicator_code == "План остатков"
        assert target.plan_kind_code == "Годовой"

    def test_no_year_column_or_subtotal_leaked(self):
        rows, _ = self._rows()
        # Ни одна строка не должна нести "Год"-подобное значение как analytic_group или период.
        assert all(row.analytic_group_code in {"Бриллианты", "Массовка"} for row in rows)


# ----------------------------------------------------------------------- US2: оперативный (F11.1)
class TestOperationalHappyPath:
    """F11.1: «План выпуска» — единственный показатель с объявленной оперативной раскладкой
    (indicators.py докстринг), и она стала плоской (research.md R3) — блочная форма
    (`_parse_operational`) удалена как недостижимый код (не осталось ни одного индикатора,
    который мог бы в неё попасть)."""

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

    def test_asof_label_parsed_into_meta(self):
        rows, meta = self._result()
        labels = {row.analytic_group_code for row in rows}
        assert "Бриллианты" in labels and "Массовка" in labels
        assert meta.as_of == date(YEAR, 7, 21)

    def test_missing_row_is_absence_not_zero(self):
        rows, meta = self._result()
        # Бриллианты: июль+август (2 строки); Массовка: только июль (август отсутствует строкой).
        assert meta.row_count == 3
        massovka_months = {r.period.month for r in rows if r.analytic_group_code == "Массовка"}
        assert massovka_months == {7}


# --------------------------------------------------------------- US3: детерминированный отказ
class TestDeterministicRejection:
    """Блочные сценарии проверяются через «План остатков» (см. `TestAnnualHappyPath`) —
    «Плана выпуска» с F11.1 в блочной форме больше не существует."""

    def test_rejects_non_numeric_mass(self):
        with pytest.raises(ParsingError) as exc_info:
            parse_plan_output(
                workbook_bytes(annual_fixture_non_numeric_mass_cells()),
                plan_kind="Годовой",
                year=YEAR,
                source_file="broken.xlsx",
                indicator="План остатков",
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
                indicator="План остатков",
            )

    def test_rejects_duplicate_dimension_tuple(self):
        with pytest.raises(ParsingError, match="Повторяющийся кортеж"):
            parse_plan_output(
                workbook_bytes(annual_fixture_duplicate_tuple_cells()),
                plan_kind="Годовой",
                year=YEAR,
                source_file="broken.xlsx",
                indicator="План остатков",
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
        """F11.1: показатель по умолчанию («План выпуска») теперь плоский — сообщение об
        отказе другое, чем у блочной раскладки (см. `test_rejects_empty_workbook_annual_block`
        для блочного показателя)."""
        with pytest.raises(ParsingError, match="не найдена шапка"):
            parse_plan_output(
                workbook_bytes({}),
                plan_kind="Годовой",
                year=YEAR,
                source_file="empty.xlsx",
            )

    def test_rejects_empty_workbook_annual_block(self):
        with pytest.raises(ParsingError, match="ни одного блока-заголовка"):
            parse_plan_output(
                workbook_bytes({}),
                plan_kind="Годовой",
                year=YEAR,
                source_file="empty.xlsx",
                indicator="План остатков",
            )

    def test_rejects_empty_workbook_operational(self):
        with pytest.raises(ParsingError, match="не найдена шапка"):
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
            indicator="План остатков",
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

    Проверяется через «План остатков» (блочный) — «План выпуска» с F11.1 стал плоским и
    агрегатов не несёт вовсе (`test_flat_output_has_no_source_aggregates` ниже).
    """

    def _aggregates(self):
        return extract_source_aggregates(
            workbook_bytes(annual_fixture_cells()),
            plan_kind="Годовой",
            year=YEAR,
            indicator="План остатков",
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
            workbook_bytes(cells), plan_kind="Годовой", year=YEAR, indicator="План остатков"
        )
        subtotal = next(
            a for a in aggregates
            if a.label == "подытог направления" and a.row == 6 and a.column == "D"
        )
        assert subtotal.expected_value == Decimal("150.005")


# --------------------------------------------------------------- F9.2: блочная раскладка по показателю
class TestBlockLayoutByIndicator:
    """specs/011-raskladki-po-pokazatelyu/spec.md US1: преамбула, месяцы в произвольных
    столбцах, мера по показателю."""

    def test_preamble_skipped_and_visible_in_meta(self):
        rows, meta = parse_plan_output(
            workbook_bytes(block_fixture_with_preamble_cells("Остатки")),
            plan_kind="Годовой",
            year=YEAR,
            source_file="ostatki.xlsx",
            indicator="План остатков",
        )
        assert meta.skipped_preamble == ("Остатки",)
        assert len(rows) == 6  # 2 группы × 3 месяца
        assert all(row.mass_g is not None for row in rows)
        assert all(row.turnover_months is None for row in rows)

    def test_measure_routed_to_turnover_for_turnover_indicator(self):
        rows, meta = parse_plan_output(
            workbook_bytes(block_fixture_with_preamble_cells("ОБ-ть")),
            plan_kind="Годовой",
            year=YEAR,
            source_file="obt.xlsx",
            indicator="План оборачиваемости",
        )
        assert meta.skipped_preamble == ("ОБ-ть",)
        assert all(row.turnover_months is not None for row in rows)
        assert all(row.mass_g is None for row in rows)

    def test_no_preamble_gives_empty_skipped_tuple(self):
        rows, meta = parse_plan_output(
            workbook_bytes(block_fixture_no_preamble_cells()),
            plan_kind="Годовой",
            year=YEAR,
            source_file="ostatki.xlsx",
            indicator="План остатков",
        )
        assert meta.skipped_preamble == ()
        assert len(rows) == 6

    def test_months_in_shifted_columns_parse_correctly(self):
        """Месяцы в B..D (не D..F) читаются по подписи, не по букве столбца."""
        rows, _ = parse_plan_output(
            workbook_bytes(block_fixture_no_preamble_cells()),
            plan_kind="Годовой",
            year=YEAR,
            source_file="x.xlsx",
            indicator="План остатков",
        )
        diamonds_jan = next(
            r for r in rows if r.analytic_group_code == "Бриллианты" and r.period.month == 1
        )
        assert diamonds_jan.mass_g == Decimal("100.00")

    def test_preamble_indicator_mismatch_rejected(self):
        """FR-017/Clarifications Q2: титул называет «Остатки», параметр — «Оборачиваемость»."""
        with pytest.raises(ParsingError, match="показатель"):
            parse_plan_output(
                workbook_bytes(block_fixture_with_preamble_cells("Остатки")),
                plan_kind="Годовой",
                year=YEAR,
                source_file="x.xlsx",
                indicator="План оборачиваемости",
            )

    def test_broken_first_header_still_rejected_not_swallowed_as_preamble(self):
        """Регрессия research.md R1: опечатка ПЕРВОГО блока (столбец A заполнен) — отказ, а не
        тихое поглощение как преамбулы."""
        with pytest.raises(ParsingError):
            parse_plan_output(
                workbook_bytes(block_fixture_broken_first_header_cells()),
                plan_kind="Годовой",
                year=YEAR,
                source_file="broken.xlsx",
                indicator="План остатков",
            )

    def test_default_indicator_is_backward_compatible(self):
        """Вызов без `indicator` по-прежнему ведёт себя как «План выпуска» — но с F11.1 это
        плоская раскладка (`TestFlatOutputAnnual`), не блочная: старое поведение (SC-005 F9.2)
        относилось к блочной форме, которой у «Плана выпуска» больше нет (принятая
        односторонняя дверь, specs/014-mass-fine-measure/spec.md Edge Cases)."""
        rows, meta = parse_plan_output(
            workbook_bytes(flat_output_annual_fixture_cells()),
            plan_kind="Годовой",
            year=YEAR,
            source_file="annual.xlsx",
        )
        assert len(rows) == 9
        assert all(row.indicator_code == "План выпуска" for row in rows)
        assert all(row.mass_g is not None for row in rows)
        assert meta.skipped_preamble == ()

    def test_old_block_annual_file_rejected_after_layout_switch(self):
        """Старый блочный годовой файл «Плана выпуска» отклоняется существующим классом ошибки
        (research.md R9) — принятая односторонняя дверь, не новый код ошибки."""
        with pytest.raises(ParsingError, match="без обязательных столбцов"):
            parse_plan_output(
                workbook_bytes(annual_fixture_cells()),
                plan_kind="Годовой",
                year=YEAR,
                source_file="old_block.xlsx",
            )

    def test_unmapped_plan_kind_indicator_combination_rejected(self):
        """FR-020: «Оперативный» + новый показатель — раскладка не объявлена."""
        with pytest.raises(ParsingError, match="не объявлена"):
            parse_plan_output(
                workbook_bytes(block_fixture_no_preamble_cells()),
                plan_kind="Оперативный",
                year=YEAR,
                source_file="x.xlsx",
                indicator="План остатков",
            )


# --------------------------------------------- F11.1: плоская раскладка «Плана выпуска» (годовая)
class TestFlatOutputAnnual:
    """REQ-1/REQ-3/REQ-4: обе меры в одной строке, пропуск пустых строк, формальный критерий
    (не путать со строкой, где не разобрано обязательное измерение)."""

    def _rows(self, cells=None):
        rows, meta = parse_plan_output(
            workbook_bytes(cells if cells is not None else flat_output_annual_fixture_cells()),
            plan_kind="Годовой",
            year=YEAR,
            source_file="output.xlsx",
        )
        return rows, meta

    def test_both_measures_in_one_row(self):
        rows, meta = self._rows()
        assert len(rows) == meta.row_count == 9
        with_fineness = next(r for r in rows if r.mass_fine_g is not None)
        assert with_fineness.mass_g == Decimal("100.01")
        assert with_fineness.mass_fine_g == Decimal("95.00")
        without_fineness = next(
            r for r in rows if r.direction_code == "ВЭД" and r.period == date(2026, 2, 1)
        )
        assert without_fineness.mass_g == Decimal("200.00")
        assert without_fineness.mass_fine_g is None

    def test_row_without_any_measure_is_skipped_not_rejected(self):
        """REQ-4: строка с разобранными измерениями и без единой меры — пропуск, не отказ."""
        rows, meta = self._rows(flat_output_annual_fixture_row_without_measures_cells())
        assert len(rows) == meta.row_count == 9  # 10-я строка (Март) пропущена, не добавлена
        assert not any(r.period == date(2026, 3, 1) for r in rows)

    def test_file_with_no_data_rows_is_rejected(self):
        """REQ-4: если ПОСЛЕ пропуска не осталось ни одной строки — отказ «файл без данных»,
        не пустая версия (data-model.md §8 INV-NEW-2)."""
        with pytest.raises(ParsingError, match="не содержит ни одной строки с данными"):
            self._rows(flat_output_annual_fixture_no_data_rows_cells())

    def test_sentinel_direction_still_rejected_in_flat_annual(self):
        """Обобщение (R2) не снимает PR-DROP: «Итого» — сентинел оперативного плана, не
        значение направления, и в годовой плоской раскладке по-прежнему недопустим."""
        cells = flat_output_annual_fixture_cells()
        cells["B2"] = "Итого"
        with pytest.raises(ParsingError, match="Строка-итог"):
            self._rows(cells)

    def test_year_strictly_required_annual_unchanged(self):
        """П.5 (REQ-5, окно 026): годовая раскладка НЕ перешла на окно {year−1, year} —
        строго `year`, как до фичи (диагноз 30.11 касался только оперативной ветки)."""
        cells = flat_output_annual_fixture_cells()
        cells["A2"] = date(2025, 1, 1)  # 2025 = хвост оперативного окна, для годовой — отказ
        with pytest.raises(ParsingError, match=r"Год данных \(2025\) не совпадает"):
            self._rows(cells)

    def test_extract_source_aggregates_always_empty(self):
        """Плоская раскладка не содержит строк-агрегатов (research.md R9/F1 из /speckit-analyze):
        `extract_source_aggregates` уже устроен так, что любой показатель с `LAYOUT_BY_INDICATOR
        == "flat"` отдаёт `[]` — здесь это закрепляется тестом для «Плана выпуска» отдельно от
        «Плана продаж» (`test_extract_source_aggregates_always_empty_for_sales`)."""
        aggregates = extract_source_aggregates(
            workbook_bytes(flat_output_annual_fixture_cells()), plan_kind="Годовой", year=YEAR
        )
        assert aggregates == []


# ----------------------------------------- F11.1: плоская раскладка «Плана выпуска» (оперативная)
class TestFlatOutputOperational:
    """F11.1 + П.6/REQ-6 (окно 026, ФД v7 §2): колонка «Направление» обязательна — реальный код
    справочника или сентинел «Итого» («без разбивки») из файла; гранулярность регистра не
    меняется."""

    def _rows(self, cells=None):
        return parse_plan_output(
            workbook_bytes(
                cells if cells is not None else flat_output_operational_fixture_cells()
            ),
            plan_kind="Оперативный",
            year=YEAR,
            source_file="output_op.xlsx",
        )

    def test_both_measures_and_sentinel_direction(self):
        rows, meta = self._rows()
        assert len(rows) == meta.row_count == 3
        assert all(r.direction_code == "Итого" for r in rows)
        with_fineness = next(r for r in rows if r.mass_fine_g is not None)
        assert with_fineness.mass_g == Decimal("100.00")
        assert with_fineness.mass_fine_g == Decimal("90.00")

    def test_as_of_label_parsed(self):
        _, meta = self._rows()
        assert meta.as_of == date(YEAR, 7, 21)

    def test_row_without_any_measure_is_skipped_not_rejected(self):
        rows, meta = self._rows(flat_output_operational_fixture_row_without_measures_cells())
        assert len(rows) == meta.row_count == 3
        assert not any(
            r.period == date(2026, 8, 1) and r.analytic_group_code == "Массовка" for r in rows
        )

    # ── П.6 (REQ-6, окно 026, ФД v7 §2): колонка «Направление» — из файла ──

    def test_real_direction_codes_parsed_from_file(self):
        """Файл с разбивкой по направлениям (ВЭД, Розница) — коды берутся из колонки,
        сентинел программно не подставляется: «План прошлый» экрана матчится по коду
        направления (диагноз 30.11 — файл без разбивки оставлял бы его пустым)."""
        rows, _ = self._rows(flat_output_operational_fixture_carryover_cells())
        assert {r.direction_code for r in rows} == {"ВЭД", "Розница"}

    def test_old_four_column_file_without_direction_rejected(self):
        """Файл прежнего 4-колоночного формата (без колонки «Направление») —
        детерминированный отказ с понятным сообщением, не тихий приём с сентинелом."""
        cells = {
            "A1": "Период", "B1": "Аналитическая группа", "C1": "Масса",
            "A2": date(YEAR, 7, 1), "B2": "Бриллианты", "C2": 100,
        }
        with pytest.raises(
            ParsingError, match=r"Шапка плоской раскладки без обязательных столбцов: Направление"
        ):
            self._rows(cells)

    def test_row_without_direction_value_rejected(self):
        """Строка с пустой ячейкой «Направление» — отказ (как у плоской годовой), не тихий
        сентинел: опечатка оператора не должна проходить как «без разбивки»."""
        cells = flat_output_operational_fixture_cells()
        del cells["B3"]  # направление первой строки данных
        with pytest.raises(ParsingError, match=r"Строка плоской раскладки без направления"):
            self._rows(cells)


    # ── П.5 (REQ-5, окно 026): переходящий план — окно {year−1, year} ──

    def test_carryover_tail_and_target_years_accepted(self):
        """Хвост 2025 (декабрь) + начало 2026 (янв–март) при year=2026 — принимается
        («конец N и начало N+1»); месяцы не нормализуются, порядок строк произвольный."""
        rows, meta = self._rows(flat_output_operational_fixture_carryover_cells())
        assert len(rows) == meta.row_count == 4
        assert {r.period.year for r in rows} == {2025, 2026}
        assert {r.period.month for r in rows} == {12, 1, 2, 3}

    def test_only_target_year_accepted(self):
        """Только целевой год — по-прежнему ок: хвост {year−1} разрешён, не обязателен."""
        rows, _ = self._rows()
        assert {r.period.year for r in rows} == {2026}

    def test_years_outside_window_rejected_with_found_list(self):
        """Три года в файле (2024, 2026, 2027) при окне {2025, 2026} — отказ СПИСКОМ
        вне-оконных годов (2024, 2027); строка в окне файл не спасает."""
        cells = flat_output_operational_fixture_cells()
        cells["A3"] = date(2024, 7, 1)
        cells["A4"] = date(2027, 8, 1)
        with pytest.raises(ParsingError, match=r"Годы данных \(2024, 2027\) вне окна"):
            self._rows(cells)

    def test_single_foreign_year_rejected(self):
        """Файл целиком чужого года (2027 при year=2026) — отказ, год назван в сообщении."""
        with pytest.raises(ParsingError, match=r"Годы данных \(2027\) вне окна"):
            self._rows(operational_fixture_cells(year=2027))


# --------------------------------------------------------------- F9.2: плоская раскладка «Продажи»
class TestSalesLayout:
    """specs/011-raskladki-po-pokazatelyu/spec.md US2: период из данных, три меры, вид договора
    из файла."""

    def _rows(self, cells=None):
        return parse_plan_output(
            workbook_bytes(cells if cells is not None else sales_fixture_cells()),
            plan_kind="Годовой",
            year=YEAR,
            source_file="sales.xlsx",
            indicator="План продаж",
        )

    def test_one_row_per_source_row(self):
        rows, meta = self._rows()
        assert len(rows) == 30  # SC-002: фикстура ≥30 строк
        assert meta.row_count == 30

    def test_period_not_normalized_to_first_of_month(self):
        rows, _ = self._rows()
        target = next(
            r for r in rows if r.analytic_group_code == "Бриллианты" and r.direction_code == "ВЭД"
        )
        assert target.period == date(2026, 1, 15)

    def test_measures_from_columns_and_empty_is_none(self):
        rows, _ = self._rows()
        no_revenue = next(r for r in rows if r.mass_g == Decimal("200.00"))
        assert no_revenue.revenue is None
        assert no_revenue.margin == Decimal("40.00")
        no_margin = next(r for r in rows if r.mass_g == Decimal("30.00"))
        assert no_margin.margin is None
        assert no_margin.revenue == Decimal("80.00")

    def test_negative_margin_accepted_structurally(self):
        rows, _ = self._rows()
        negative = next(
            r for r in rows if r.direction_code == "ВЭД" and r.analytic_group_code == "Массовка"
        )
        assert negative.margin == Decimal("-12.50")

    def test_contract_type_from_file_not_none(self):
        rows, _ = self._rows()
        assert {r.contract_type_code for r in rows} == {"С покупателем", "С давальцем"}

    def test_reordered_header_gives_same_result(self):
        rows_default, _ = self._rows()
        rows_reordered, _ = self._rows(sales_fixture_reordered_header_cells())
        keys_default = sorted(
            (r.period, r.direction_code, r.analytic_group_code) for r in rows_default
        )
        keys_reordered = sorted(
            (r.period, r.direction_code, r.analytic_group_code) for r in rows_reordered
        )
        assert keys_default == keys_reordered

    def test_year_mismatch_rejected(self):
        with pytest.raises(ParsingError, match="[Гг]од"):
            self._rows(sales_fixture_year_mismatch_cells())

    def test_extract_source_aggregates_always_empty_for_sales(self):
        aggregates = extract_source_aggregates(
            workbook_bytes(sales_fixture_cells()),
            plan_kind="Годовой",
            year=YEAR,
            indicator="План продаж",
        )
        assert aggregates == []

    def test_header_without_any_measure_column_rejected(self):
        """/speckit-review M1: без единого столбца меры строка данных несла бы ноль значений, и
        сверка такую строку не сравнивала бы вовсе (пустой `measures.measure_values`)."""
        with pytest.raises(ParsingError, match="ни одного столбца меры"):
            self._rows(sales_fixture_no_measure_columns_cells())

    def test_row_without_any_measure_is_skipped_not_rejected(self):
        """F11.1 (spec.md Clarifications): строка с заполненными измерениями, но без единой
        меры, — ПРОПУСК, не отказ (обобщение правила REQ-4 на всю плоскую раскладку, не только
        «План выпуска» — обе используют одну и ту же функцию `_parse_flat_annual`).

        Было (F9.2, /speckit-review M1): такая строка отклоняла всю загрузку. Регресс не в
        отклонении валидных файлов «Плана продаж» (их строки несут меру), а в этом единственном
        крайнем случае — предусмотренное, задокументированное изменение, не находка сверх
        мандата (task-spec 014, предмет 4)."""
        rows, meta = self._rows(sales_fixture_row_without_measures_cells())
        assert meta.row_count == len(rows) == 29  # 30 строк фикстуры минус пропущенная

    def test_duplicate_header_label_rejected(self):
        with pytest.raises(ParsingError, match="повторяющуюся подпись"):
            self._rows(sales_fixture_duplicate_header_label_cells())

    def test_itog_direction_row_rejected(self):
        """Плоская раскладка не содержит строк-агрегатов (contracts §5) — метка сентинела
        оперативной раскладки в столбце «Направление» не может быть листовым фактом продаж."""
        with pytest.raises(ParsingError, match="Строка-итог"):
            self._rows(sales_fixture_itog_row_cells())


# ------------------------------------------- F18: метка батча-основы (PR-BASIS) --------
class TestBatchBasisLabel:
    """Служебная строка «Батч-основа: N» над шапкой/блоком — опциональный атрибут файла,
    переходно (весь живой поток оператора метки не несёт). Распознаётся во ВСЕХ раскладках;
    существование слепка здесь не проверяется — парсер чистая функция (см. `/load`-тесты)."""

    def test_block_layout_consumes_label_not_preamble(self):
        """Блочная: метка — строка преамбулы со столбцом A пустым (в B, как титульная строка);
        потребляется в `BatchMeta.capture_id`, НЕ попадая в `skipped_preamble` (это данные
        происхождения, а не пропущенный шум)."""
        cells = with_basis_label(
            block_fixture_with_preamble_cells(), capture_id=42, label_cell="B1"
        )
        # титульная строка «Остатки» была в B1 — после сдвига она в B2, метка над ней
        rows, meta = parse_plan_output(
            workbook_bytes(cells), plan_kind="Годовой", year=YEAR,
            source_file="b.xlsx", indicator="План остатков",
        )
        assert meta.capture_id == 42
        assert meta.skipped_preamble == ("Остатки",)

    def test_flat_annual_reads_label(self):
        cells = with_basis_label(flat_output_annual_fixture_cells(), capture_id=7)
        rows, meta = parse_plan_output(
            workbook_bytes(cells), plan_kind="Годовой", year=YEAR, source_file="b.xlsx"
        )
        assert meta.capture_id == 7
        assert len(rows) == 9  # строки данных не задеты сдвигом

    def test_flat_operational_reads_label_with_as_of(self):
        """Метка и «На ДД.ММ» в одном файле — обе служебные строки потребляются; как_of
        сохраняет прежнюю семантику (год из параметра)."""
        cells = with_basis_label(flat_output_operational_fixture_cells(), capture_id=7)
        rows, meta = parse_plan_output(
            workbook_bytes(cells), plan_kind="Оперативный", year=YEAR, source_file="b.xlsx"
        )
        assert meta.capture_id == 7
        assert meta.as_of == date(YEAR, 7, 21)

    def test_label_without_number_is_not_a_service_row(self):
        """«Батч-основа:» без числа под паттерн не попадает — посторонняя строка до шапки
        плоской раскладки, отказ (строгое расширение синтаксиса, открытый вопрос №2 брифа)."""
        cells = with_basis_label(flat_output_annual_fixture_cells(), capture_id=7)
        cells["A1"] = "Батч-основа:"
        with pytest.raises(ParsingError):
            parse_plan_output(
                workbook_bytes(cells), plan_kind="Годовой", year=YEAR, source_file="b.xlsx"
            )

    def test_foreign_row_before_flat_header_is_rejected(self):
        """Произвольная строка до шапки плоской годовой — отказ, не молчаливый пропуск
        (молчаливый пропуск расшатывал бы обнаружение ошибок шапки)."""
        cells = with_basis_label(flat_output_annual_fixture_cells(), capture_id=7)
        cells["A1"] = "Прочая шапка"
        with pytest.raises(ParsingError):
            parse_plan_output(
                workbook_bytes(cells), plan_kind="Годовой", year=YEAR, source_file="b.xlsx"
            )

    def test_duplicated_label_is_rejected(self):
        """Две метки батча-основы — неоднозначное происхождение, отказ (не «последняя
        выиграла»): метка определяет ссылку `load_batch.capture_id`, которая закрепляет
        слепок от ретенции — молчаливый выбор здесь стоил бы оператору удаления слепка."""
        cells = with_basis_label(flat_output_annual_fixture_cells(), capture_id=7)
        # A1 = метка 7, шапка на строке 2; вторая метка — между ними не вставить разрежённой
        # картой, поэтому строим честный дубль двумя сдвигами:
        doubled = with_basis_label(cells, capture_id=8)  # A1 = метка 8, A2 = метка 7
        with pytest.raises(ParsingError, match="дважды"):
            parse_plan_output(
                workbook_bytes(doubled), plan_kind="Годовой", year=YEAR, source_file="b.xlsx"
            )

    def test_duplicated_as_of_is_rejected(self):
        """Строгость распространяется и на «На ДД.ММ»: две строки версии — неоднозначность,
        раньше невозможная (читалась ровно одна), теперь цикл служебных строк обязан ловить."""
        cells = {
            "A1": "На 22.07",
            "A2": "На 21.07",
            "A3": "Период", "B3": "Аналитическая группа", "C3": "Масса",
            "A4": date(YEAR, 7, 1), "B4": "Бриллианты", "C4": 100,
        }
        with pytest.raises(ParsingError, match="дважды"):
            parse_plan_output(
                workbook_bytes(cells), plan_kind="Оперативный", year=YEAR, source_file="b.xlsx"
            )

    @pytest.mark.parametrize(
        "cells_factory, plan_kind",
        [
            (flat_output_annual_fixture_cells, "Годовой"),
            (flat_output_operational_fixture_cells, "Оперативный"),
        ],
    )
    def test_no_label_keeps_capture_none(self, cells_factory, plan_kind):
        """Регресс переходности: файл без метки (живой поток оператора) — capture_id None."""
        rows, meta = parse_plan_output(
            workbook_bytes(cells_factory()), plan_kind=plan_kind, year=YEAR, source_file="b.xlsx"
        )
        assert meta.capture_id is None
        assert rows


# --------------------------------------------------------------------------------- Polish
PLANNING_DIR = Path(__file__).resolve().parents[2] / "src" / "app" / "planning"

#: Модули пакета, которым БД нужна по определению (запись — F4). Всё остальное в пакете —
#: «чистое чтение»: к БД не обращается вовсе (SC-004 spec.md 002, Clarifications Q1: ссылочная
#: валидация — за F4). Список задан ОТ ОБРАТНОГО: новый модуль парсера попадёт под проверку
#: автоматически, а не будет молча пропущен из-за незаполненного перечня.
#: `purge.py` (F10) — четвёртый: удаление строк регистра к БД обращается по определению.
# Экранная запись версии (окно 027): `screen_version.py` — write-путь по определению
# (канон `writer.py`), `vitrine.py` — общие запросы чтения (канон `queries.py`);
# оба НЕ знают FastAPI — их проверяет `test_planning_package_has_no_web_imports`.
DB_AWARE_MODULES = frozenset(
    {"writer.py", "queries.py", "reconciliation.py", "purge.py",
     "screen_version.py", "vitrine.py"}
)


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


# ------------------------------------------------------------------------- F9.2: вторые источники
# правды, которые докстринги ОБЕЩАЮТ проверять тестом (measures.py/plan_output.py) — без этих
# тестов расхождение объявления с каноном не падает, оно просто накапливается.


def test_block_layout_measure_matches_indicator_measure_canon():
    """`measures.BLOCK_LAYOUT_MEASURE` — статическое зеркало ПОДМНОЖЕСТВА `plan_indicator_measure`
    (показатели с ровно одной объявленной мерой). Расхождение с каноном означает, что парсер
    положит значение в поле, которое запись потом отклонит как «чужую меру» (research.md R2)."""
    from app.planning import measures
    from tests.fixtures_planning import DICT_INDICATOR_MEASURES

    declared: dict[str, set[str]] = {}
    for indicator, measure in DICT_INDICATOR_MEASURES:
        declared.setdefault(indicator, set()).add(measure)

    for indicator, measure_code in measures.BLOCK_LAYOUT_MEASURE.items():
        assert declared.get(indicator) == {measure_code}, (
            f"{indicator}: BLOCK_LAYOUT_MEASURE={measure_code!r}, "
            f"а канон plan_indicator_measure объявляет {declared.get(indicator)!r}"
        )


def test_indicator_param_literal_matches_indicator_canon():
    """`IndicatorParam` роутера (`Literal` из 4 значений) обязан совпадать с каноном
    `dict_plan_indicator` — иначе опечатка в `Literal` проявилась бы только как 422 на бою."""
    from typing import get_args

    from app.routers.plan_output import IndicatorParam
    from tests.fixtures_planning import DICT_INDICATORS

    assert set(get_args(IndicatorParam)) == {code for code, _ in DICT_INDICATORS}


def test_indicator_filename_slugs_cover_every_indicator():
    """Пятый показатель, добавленный в `IndicatorParam`, но забытый в
    `_INDICATOR_FILENAME_SLUGS`, дал бы необработанный `KeyError` (500) при запросе шаблона
    вместо детерминированного 400 (найдено /speckit-review, S6)."""
    from typing import get_args

    from app.routers.plan_output import _INDICATOR_FILENAME_SLUGS, IndicatorParam

    assert set(get_args(IndicatorParam)) == set(_INDICATOR_FILENAME_SLUGS)


def test_block_layout_measure_covers_every_block_indicator():
    """Пятый БЛОЧНЫЙ показатель, добавленный в `indicators.LAYOUT_BY_INDICATOR`, но забытый в
    `measures.BLOCK_LAYOUT_MEASURE`, дал бы необработанный `KeyError` (500) при разборе вместо
    детерминированного 400 (найдено /speckit-review, S6)."""
    from app.planning import indicators, measures

    block_indicators = {
        indicator for indicator, layout in indicators.LAYOUT_BY_INDICATOR.items()
        if layout == "block"
    }
    assert block_indicators == set(measures.BLOCK_LAYOUT_MEASURE)
