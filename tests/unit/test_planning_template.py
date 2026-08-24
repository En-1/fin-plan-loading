"""Шаблон по показателю (F7.2 + F9.2) — структура и round-trip шаблон → заполнение → разбор.

specs/011-raskladki-po-pokazatelyu/spec.md US3: блочный шаблон без «ОСП» для двух НОВЫХ показателей
(«План выпуска» — уже развёрнутый, не тронут), плоский шаблон для «Плана продаж», round-trip на
всех четырёх показателях.
"""
from __future__ import annotations

from datetime import date
from io import BytesIO

import pytest
from openpyxl import load_workbook

from app.planning.parser import parse_plan_output
from app.planning.template import build_plan_template
from tests.fixtures_planning import DICT_ANALYTIC_GROUPS, DICT_DIRECTIONS

YEAR = 2026

#: Тот же фильтр, что уже применяет роутер сегодня (сентинел «Итого» — не блок шаблона).
_DIRECTIONS = [name for _, name in DICT_DIRECTIONS if name != "Итого"]
_GROUPS = [name for _, name in DICT_ANALYTIC_GROUPS]


def _open(content: bytes):
    return load_workbook(BytesIO(content))


def _save(workbook) -> bytes:
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


@pytest.mark.parametrize("indicator", ["План остатков", "План оборачиваемости"])
def test_block_template_excludes_osp_for_new_indicators(indicator: str) -> None:
    """«ОСП» исключён из шаблонов двух НОВЫХ показателей (research.md R8) — ни один их образец
    его не содержит."""
    content = build_plan_template(
        "Годовой", indicator=indicator, directions=_DIRECTIONS, analytic_groups=_GROUPS
    )
    sheet = _open(content).active
    direction_labels = {
        cell.value
        for row in sheet.iter_rows(min_col=1, max_col=1)
        for cell in row
        if isinstance(cell.value, str)
    }
    assert "ОСП" not in direction_labels
    assert "ВЭД" in direction_labels  # фильтр не выкинул остальные направления


def test_block_template_for_plan_vypuska_still_includes_osp() -> None:
    """«План выпуска» — уже развёрнутый показатель (F7.2): эта фича не меняет состав направлений
    его шаблона (regression guard рядом с `tests/test_plan_output_template.py::
    test_template_annual_structure_matches_active_dictionaries`)."""
    content = build_plan_template(
        "Годовой", indicator="План выпуска", directions=_DIRECTIONS, analytic_groups=_GROUPS
    )
    sheet = _open(content).active
    direction_labels = {
        cell.value
        for row in sheet.iter_rows(min_col=1, max_col=1)
        for cell in row
        if isinstance(cell.value, str)
    }
    assert "ОСП" in direction_labels


def test_sales_template_has_expected_flat_headers() -> None:
    content = build_plan_template(
        "Годовой", indicator="План продаж", directions=_DIRECTIONS, analytic_groups=_GROUPS
    )
    sheet = _open(content).active
    headers = [cell.value for cell in next(sheet.iter_rows(min_row=1, max_row=1))]
    assert headers == [
        "Период",
        "Направление",
        "Вид договора",
        "Аналитическая группа",
        "Масса",
        "Выручка",
        "Маржа",
    ]
    # Плоская раскладка не строится блоками по направлению — второй строки с направлением нет.
    assert sheet.max_row == 1


@pytest.mark.parametrize(
    "indicator", ["План выпуска", "План остатков", "План оборачиваемости", "План продаж"]
)
def test_filled_template_round_trips_through_parser(indicator: str) -> None:
    content = build_plan_template(
        "Годовой", indicator=indicator, directions=_DIRECTIONS, analytic_groups=_GROUPS
    )
    workbook = _open(content)
    sheet = workbook.active

    if indicator == "План продаж":
        sheet.append([date(YEAR, 1, 15), "ВЭД", "С покупателем", "Бриллианты", 100, 250, 25])
        sheet.append([date(YEAR, 2, 10), "Розница", "С давальцем", "Массовка", 50, 120, -5])
    else:
        # Строка 1 — первый блок-направление + месяцы; строка 2 — первая группа блока.
        sheet["B2"] = 111.11
        sheet["C2"] = 222.22

    rows, meta = parse_plan_output(
        _save(workbook),
        plan_kind="Годовой",
        year=YEAR,
        source_file="template-filled.xlsx",
        indicator=indicator,
    )

    assert rows
    assert meta.skipped_preamble == ()
    assert all(row.indicator_code == indicator for row in rows)
