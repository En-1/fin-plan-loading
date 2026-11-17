"""`build_batches_workbook` — выгрузка регистра в `.xlsx` (F7.1; динамические колонки мер F9.3).

Юнит-уровень (без БД/роутера) — покрывает то, что интеграционные тесты `/batches/export`
(`tests/test_plan_output_batches.py`) не изолируют: устойчивость самой функции к колонке меры,
которой нет в строке.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from io import BytesIO

from openpyxl import load_workbook

from app.planning.export import build_batches_workbook

_BASE_ROW: dict[str, object] = {
    "load_batch_id": 1,
    "loaded_at": datetime(2026, 1, 1, 12, 0, 0),
    "period": date(2026, 1, 1),
    "indicator_name": "План выпуска",
    "plan_kind_code": "Годовой",
    "direction_code": "ВЭД",
    "analytic_group_code": "00001",
    "analytic_group_name": "Бриллианты",
    "contract_type_code": "С покупателем",
    "mass_g": Decimal("100.00"),
}


def test_measure_column_absent_from_row_does_not_raise() -> None:
    """Найдено /speckit-review, S1: `measure_columns` приходит из `dict_plan_measure` (данные), а
    не из фиксированного перечня полей строки — колонка, добавленная в справочник без синхронной
    правки `queries.fetch_batch_rows`, обязана дать пустую ячейку, не `KeyError`/500."""
    measure_columns = [{"code": "mass_g", "name": "Масса, г"}, {"code": "revenue", "name": "Выручка"}]
    row = dict(_BASE_ROW)  # без ключа "revenue" — имитирует рассинхрон схемы/справочника

    content = build_batches_workbook([row], measure_columns, sheet_title="План выпуска")

    sheet = load_workbook(BytesIO(content)).active
    data_row = next(sheet.iter_rows(min_row=2, max_row=2, values_only=True))
    assert data_row[-2] == 100.0  # "mass_g" присутствует
    assert data_row[-1] is None  # "revenue" отсутствует в строке — пустая ячейка, не отказ


def test_sheet_title_and_header_reflect_arguments() -> None:
    measure_columns = [{"code": "mass_g", "name": "Масса, г"}]
    content = build_batches_workbook([dict(_BASE_ROW)], measure_columns, sheet_title="План продаж")

    sheet = load_workbook(BytesIO(content)).active
    assert sheet.title == "План продаж"
    header = [cell.value for cell in sheet[1]]
    assert header[-2:] == ["Вид договора", "Масса, г"]


def test_basis_column_sits_next_to_version_and_carries_capture_id() -> None:
    """F18/REQ-2: столбец «Батч-основа» — сразу после «Версия»; значение из `row["capture_id"]`;
    версии без связи (NULL) — пустая ячейка, не 0 (NULL-семантика проекта)."""
    measure_columns = [{"code": "mass_g", "name": "Масса, г"}]
    with_basis = {**_BASE_ROW, "capture_id": 7}
    without_basis = dict(_BASE_ROW)  # capture_id отсутствует -> .get -> пустая ячейка

    content = build_batches_workbook(
        [with_basis, without_basis], measure_columns, sheet_title="План выпуска"
    )

    sheet = load_workbook(BytesIO(content)).active
    header = [cell.value for cell in sheet[1]]
    assert header[:3] == ["Версия", "Батч-основа", "Дата загрузки"]
    rows = list(sheet.iter_rows(min_row=2, max_row=3, values_only=True))
    assert rows[0][1] == 7
    assert rows[1][1] is None


def test_empty_rows_produce_header_only() -> None:
    content = build_batches_workbook([], [], sheet_title="Планы")
    sheet = load_workbook(BytesIO(content)).active
    assert sheet.max_row == 1  # только шапка
