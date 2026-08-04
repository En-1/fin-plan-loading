"""Шаблон загрузки «План выпуска», построенный из справочников (F7.2).

Чистая функция: принимает уже прочитанные подписи измерений (список строк), не знает ни про
FastAPI, ни про SQLAlchemy — как и `export.py`. Структура листа следует правилам разбора
(`specs/001-registr-plan-vypuska/contracts/parsing-rules.md`), поэтому шаблон, заполненный
массой, гарантированно проходит `parser.parse_plan_output` (см. round-trip тест
`tests/test_plan_output_template.py`) — контракт форм связан с контрактом парсинга, не
самодостаточен.
"""
from __future__ import annotations

from io import BytesIO
from typing import Literal

from openpyxl import Workbook

from app.planning.layouts import MONTHS

PlanKind = Literal["Годовой", "Оперативный"]

#: Названия месяцев по номеру — тот же справочник, что использует парсер (`layouts.MONTHS`).
MONTH_NAMES: tuple[str, ...] = tuple(sorted(MONTHS, key=MONTHS.get))


def _write_month_header(sheet, row_idx: int, *, start_col: int = 2) -> None:
    for offset, month_name in enumerate(MONTH_NAMES):
        sheet.cell(row=row_idx, column=start_col + offset, value=month_name)


def _build_annual(directions: list[str], analytic_groups: list[str]) -> Workbook:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "План выпуска"

    row_idx = 1
    for direction in directions:
        sheet.cell(row=row_idx, column=1, value=direction)
        _write_month_header(sheet, row_idx)
        row_idx += 1
        for group in analytic_groups:
            sheet.cell(row=row_idx, column=1, value=group)
            row_idx += 1
        # Пустая строка-разделитель ОБЯЗАТЕЛЬНА: заголовок следующего блока парсер распознаёт
        # только после пустой строки (`parser._parse_annual`, `expecting_header`).
        row_idx += 1
    return workbook


def _build_operational(analytic_groups: list[str]) -> Workbook:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "План выпуска"

    # Столбец A шапки пуст — направление в оперативной раскладке не указывается (сентинел
    # «Итого» подставляется парсером, не файлом).
    _write_month_header(sheet, 1)
    row_idx = 2
    for group in analytic_groups:
        sheet.cell(row=row_idx, column=1, value=group)
        row_idx += 1
    return workbook


def build_plan_template(
    plan_kind: PlanKind, *, directions: list[str], analytic_groups: list[str]
) -> bytes:
    """Собрать пустой `.xlsx`-шаблон для заполнения массой.

    `directions` игнорируется для `Оперативный` (раскладка без направления). Пустые списки —
    штатный случай (справочник пока не заполнен): шаблон формируется без строк данных, не отказом.
    """
    if plan_kind == "Годовой":
        workbook = _build_annual(directions, analytic_groups)
    else:
        workbook = _build_operational(analytic_groups)

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
