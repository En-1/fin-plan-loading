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


def test_flat_output_annual_template_prefills_cartesian_product() -> None:
    """F11.1: «План выпуска» больше не блочный (research.md R9 — принятая односторонняя дверь,
    заменяет `test_block_template_for_plan_vypuska_still_includes_osp`) — годовой шаблон
    предзаполняет период/направление/группу декартовым произведением, оставляя обе меры пустыми
    (действующее заключение F11, раздел 10.4)."""
    content = build_plan_template(
        "Годовой",
        indicator="План выпуска",
        directions=_DIRECTIONS,
        analytic_groups=_GROUPS,
        year=YEAR,
    )
    sheet = _open(content).active
    headers = [cell.value for cell in next(sheet.iter_rows(min_row=1, max_row=1))]
    assert headers == [
        "Период",
        "Направление",
        "Вид договора",
        "Аналитическая группа",
        "Масса",
        "Масса в чистоте",
    ]
    assert sheet.max_row - 1 == len(_DIRECTIONS) * len(_GROUPS) * 12
    first_data_row = next(sheet.iter_rows(min_row=2, max_row=2))
    period, direction, contract_type, group, mass, fineness = (c.value for c in first_data_row)
    period_date = period.date() if hasattr(period, "date") else period
    assert period_date == date(YEAR, 1, 1)
    assert direction in _DIRECTIONS
    assert contract_type is None
    assert group in _GROUPS
    assert mass is None and fineness is None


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
        "Годовой",
        indicator=indicator,
        directions=_DIRECTIONS,
        analytic_groups=_GROUPS,
        year=YEAR,
    )
    workbook = _open(content)
    sheet = workbook.active

    if indicator == "План продаж":
        sheet.append([date(YEAR, 1, 15), "ВЭД", "С покупателем", "Бриллианты", 100, 250, 25])
        sheet.append([date(YEAR, 2, 10), "Розница", "С давальцем", "Массовка", 50, 120, -5])
    elif indicator == "План выпуска":
        # F11.1: ключевые колонки УЖЕ предзаполнены декартовым произведением (строка 2 — первая
        # комбинация направление/группа/январь); оператор вносит только значения мер.
        sheet["E2"] = 111.11
        sheet["F2"] = 95.00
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
    assert meta.capture_id is None  # F18: без метки — NULL (переходность)
    assert all(row.indicator_code == indicator for row in rows)


def test_operational_output_template_round_trips_with_direction_column() -> None:
    """F11.1 + П.6/REQ-6 (окно 026, ФД v7 §2): оперативный «План выпуска» — плоский, колонка
    «Направление» по образцу плоской годовой: 5 колонок, предзаполнение реальными кодами
    справочника (сентинел «Итого» шаблон не предлагает — оператор вносит вручную)."""
    content = build_plan_template(
        "Оперативный",
        indicator="План выпуска",
        directions=_DIRECTIONS,
        analytic_groups=_GROUPS,
        year=YEAR,
    )
    workbook = _open(content)
    sheet = workbook.active
    headers = [cell.value for cell in next(sheet.iter_rows(min_row=1, max_row=1))]
    assert headers == ["Период", "Направление", "Аналитическая группа", "Масса", "Масса в чистоте"]
    assert sheet.max_row - 1 == len(_DIRECTIONS) * len(_GROUPS) * 12

    sheet["D2"] = 111.11
    rows, meta = parse_plan_output(
        _save(workbook),
        plan_kind="Оперативный",
        year=YEAR,
        source_file="template-operational-filled.xlsx",
    )
    assert len(rows) == 1
    assert rows[0].direction_code == _DIRECTIONS[0]  # реальный код, не программный сентинел
    assert meta.as_of is None


# ------------------------------------------- F18: метка батча-основы (PR-BASIS) --------
CAPTURE_ID = 42


@pytest.mark.parametrize(
    "indicator", ["План выпуска", "План остатков", "План оборачиваемости", "План продаж"]
)
def test_template_with_basis_label_round_trips_through_parser(indicator: str) -> None:
    """REQ-1: шаблон с меткой -> заполнение -> парсер возвращает метку (годовые раскладки)."""
    content = build_plan_template(
        "Годовой",
        indicator=indicator,
        directions=_DIRECTIONS,
        analytic_groups=_GROUPS,
        year=YEAR,
        capture_id=CAPTURE_ID,
    )
    workbook = _open(content)
    sheet = workbook.active

    if indicator == "План продаж":
        sheet.append([date(YEAR, 1, 15), "ВЭД", "С покупателем", "Бриллианты", 100, 250, 25])
    elif indicator == "План выпуска":
        sheet["E3"] = 111.11
        sheet["F3"] = 95.00
    else:
        sheet["B3"] = 111.11

    rows, meta = parse_plan_output(
        _save(workbook),
        plan_kind="Годовой",
        year=YEAR,
        source_file="template-basis.xlsx",
        indicator=indicator,
    )
    assert rows
    assert meta.capture_id == CAPTURE_ID


def test_operational_template_with_basis_label_round_trips() -> None:
    content = build_plan_template(
        "Оперативный",
        indicator="План выпуска",
        directions=_DIRECTIONS,
        analytic_groups=_GROUPS,
        year=YEAR,
        capture_id=CAPTURE_ID,
    )
    workbook = _open(content)
    sheet = workbook.active
    sheet["D3"] = 111.11
    rows, meta = parse_plan_output(
        _save(workbook),
        plan_kind="Оперативный",
        year=YEAR,
        source_file="template-basis-operational.xlsx",
    )
    assert len(rows) == 1
    assert meta.capture_id == CAPTURE_ID


@pytest.mark.parametrize(
    "indicator, cell",
    [
        ("План остатков", "B1"),  # блочная: столбец A пуст, метка в B (как титульная строка)
        ("План оборачиваемости", "B1"),
        ("План выпуска", "A1"),
        ("План продаж", "A1"),
    ],
)
def test_basis_label_position_per_layout(indicator: str, cell: str) -> None:
    """Структура: метка — первая строка листа; в блочной раскладке обязательно в столбце B —
    строка с заполненным столбцом A парсер разбирает как заголовок блока и откажет."""
    content = build_plan_template(
        "Годовой",
        indicator=indicator,
        directions=_DIRECTIONS,
        analytic_groups=_GROUPS,
        year=YEAR,
        capture_id=CAPTURE_ID,
    )
    sheet = _open(content).active
    assert sheet[cell].value == f"Батч-основа: {CAPTURE_ID}"
    if cell == "B1":
        assert sheet["A1"].value is None


def test_template_without_capture_id_has_no_label_row() -> None:
    """Регресс: без параметра первой строкой остаётся шапка/блок — служебной строки нет."""
    for plan_kind, indicator in [("Годовой", "План выпуска"), ("Оперативный", "План выпуска")]:
        content = build_plan_template(
            plan_kind, indicator=indicator, directions=_DIRECTIONS,
            analytic_groups=_GROUPS, year=YEAR,
        )
        sheet = _open(content).active
        first_row = [c.value for c in next(sheet.iter_rows(min_row=1, max_row=1))]
        assert all("Батч-основа" not in str(v) for v in first_row if v is not None)
