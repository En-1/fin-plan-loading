"""Синтетические фикстуры `.xlsx` для тестов парсера «План выпуска» (F3).

Реальные образцы (`U:\\ФинПланГод26.xlsx`, `U:\\ФинПланОпер_21.07.xlsx`) НЕ используются и не
коммитятся (specs/002-excel-parsing-plan-output/spec.md, Clarifications Q3) — фикстуры строятся
здесь через `openpyxl.Workbook` и намеренно включают агрегаты (блок «ИТОГ», подытоги, столбец
«Год»), чтобы тесты доказывали их отбрасывание, а не просто отсутствие в «чистом» файле.
"""
from __future__ import annotations

from io import BytesIO

from openpyxl import Workbook


def workbook_bytes(cells: dict[str, object], sheet_name: str = "Лист1") -> bytes:
    """Собрать `.xlsx` из разреженной карты {координата: значение}."""
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = sheet_name
    for coordinate, value in cells.items():
        worksheet[coordinate] = value
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def annual_fixture_cells() -> dict[str, object]:
    """Годовая раскладка: блок ВЭД + блок «ИТОГ» (агрегат) + блок Розница.

    Каждый блок — 2 группы × 3 месяца + строка-подытог (пустой столбец A) + столбец «Год».
    Ожидаемый payload: 2 блока × 2 группы × 3 месяца = 12 строк (блок «ИТОГ» — 0 строк).
    """
    cells: dict[str, object] = {}
    cells.update(
        {
            "A3": "ВЭД", "D3": "Январь", "E3": "Февраль", "F3": "Март", "P3": "Год",
            "A4": "Бриллианты", "D4": 100, "E4": 200, "F4": 300, "P4": 600,
            "A5": "Массовка", "D5": 50, "E5": 60, "F5": 70, "P5": 180,
            "D6": 150, "E6": 260, "F6": 370, "P6": 780,  # подытог: A6 пусто
        }
    )
    cells.update(
        {
            "A8": "ИТОГ", "D8": "Январь", "E8": "Февраль", "F8": "Март", "P8": "Год",
            "A9": "Бриллианты", "D9": 100, "E9": 200, "F9": 300, "P9": 600,
            "A10": "Массовка", "D10": 50, "E10": 60, "F10": 70, "P10": 180,
            "D11": 150, "E11": 260, "F11": 370, "P11": 780,  # подытог: A11 пусто
        }
    )
    cells.update(
        {
            "A13": "Розница", "D13": "Январь", "E13": "Февраль", "F13": "Март", "P13": "Год",
            "A14": "Бриллианты", "D14": 10, "E14": 20, "F14": 30, "P14": 60,
            "A15": "Массовка", "D15": 5, "E15": 6, "F15": 7, "P15": 18,
            "D16": 15, "E16": 26, "F16": 37, "P16": 78,  # подытог: A16 пусто
        }
    )
    return cells


def annual_fixture_with_empty_cell_cells() -> dict[str, object]:
    """Один блок, одна группа; ячейка марта намеренно пустая (не 0) — PR-EMPTY."""
    return {
        "A3": "ВЭД", "D3": "Январь", "E3": "Февраль", "F3": "Март",
        "A4": "Бриллианты", "D4": 100, "E4": 200,  # F4 отсутствует — пересечение без строки
    }


def annual_fixture_non_numeric_mass_cells() -> dict[str, object]:
    cells = annual_fixture_cells()
    cells["D4"] = "не число"
    return cells


def annual_fixture_unrecognized_header_cells() -> dict[str, object]:
    cells = annual_fixture_cells()
    cells["F3"] = "Мартobre"  # опечатка/нераспознанный месяц
    return cells


def annual_fixture_duplicate_tuple_cells() -> dict[str, object]:
    """Один и тот же блок «ВЭД» повторён дважды — дубль кортежа измерений."""
    cells: dict[str, object] = {}
    cells.update(
        {
            "A3": "ВЭД", "D3": "Январь", "E3": "Февраль",
            "A4": "Бриллианты", "D4": 100, "E4": 200,
        }
    )
    cells.update(
        {
            "A7": "ВЭД", "D7": "Январь", "E7": "Февраль",
            "A8": "Бриллианты", "D8": 999, "E8": 999,  # другое значение — всё равно дубль
        }
    )
    return cells


def operational_fixture_without_asof_cells() -> dict[str, object]:
    """Без строки «На ДД.ММ» — данные группы идут сразу после шапки месяцев."""
    return {
        "B1": "Июль", "C1": "Август",
        "A2": "Бриллианты", "B2": 100, "C2": 200,
        "A3": "Массовка", "B3": 50, "C3": 60,
    }


def operational_fixture_cells() -> dict[str, object]:
    """Оперативная раскладка: 2 группы × 2 месяца, баннер «По заявкам», «На 21.07»."""
    return {
        "B1": "Июль", "C1": "Август",
        "A2": "На 21.07", "B2": "По заявкам", "C2": "По заявкам",
        "A3": "Бриллианты", "B3": 100, "C3": 200,
        "A4": "Массовка", "B4": 50,  # C4 пусто — пересечение без строки (PR-EMPTY)
    }


def operational_fixture_unrecognized_header_cells() -> dict[str, object]:
    cells = operational_fixture_cells()
    cells["C1"] = "Сентбярь"  # реальная опечатка встречена в образце (research.md)
    return cells
