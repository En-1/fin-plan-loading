"""Синтетические фикстуры `.xlsx` и seed справочников для тестов «Плана выпуска» (F3/F4).

Реальные образцы (`U:\\ФинПланГод26.xlsx`, `U:\\ФинПланОпер_21.07.xlsx`) НЕ используются и не
коммитятся (specs/002-excel-parsing-plan-output/spec.md, Clarifications Q3) — фикстуры строятся
здесь через `openpyxl.Workbook` и намеренно включают агрегаты (блок «ИТОГ», подытоги, столбец
«Год»), чтобы тесты доказывали их отбрасывание, а не просто отсутствие в «чистом» файле.

Для F4 здесь же лежит канон справочников (`DICT_INDICATORS` / `DICT_PLAN_KINDS` /
`DICT_DIRECTIONS` / `DICT_ANALYTIC_GROUPS` / `DICT_CONTRACT_TYPES` / `DICT_MEASURES` /
`DICT_INDICATOR_MEASURES`) — состояние реальной БД после ВСЕХ миграций (`0002` … `0008`).
Расхождение канона с миграциями ловят `tests/test_migration_0003_directions.py`,
`tests/test_migration_0006_contract_type.py` и `tests/test_migration_0008_mass_fine_measure.py`.

Для показателей и направлений хранятся ДВА канона: `*_AFTER_0003` (состояние до F9.1) и полный.
Так тест миграции `0003` продолжает проверять своё состояние, не зная про `0006`, — иначе он
переставал бы проверять поведение каждый раз, когда справочник пополняется.
"""
from __future__ import annotations

from datetime import date, timedelta
from io import BytesIO

from openpyxl import Workbook
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import (
    AnalyticGroup,
    PlanContractType,
    PlanDirection,
    PlanIndicator,
    PlanIndicatorMeasure,
    PlanKind,
    PlanMeasure,
)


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


def with_basis_label(
    cells: dict[str, object], *, capture_id: int, label_cell: str = "A1"
) -> dict[str, object]:
    """F18: сдвинуть все строки карты на одну вниз и вписать служебную метку батча-основы.

    Метка — `label_cell` (по умолчанию A1 плоских раскладок; для блочной передавайте "B1" —
    столбец A там обязан быть пуст, иначе строка станет заголовком блока). Сдвиг нужен потому,
    что `workbook_bytes` строит файл РАЗРЕЖЕННОЙ картой координат — вставить строку «сверху»
    без перенумерации нельзя. Значения ячеек не меняются.
    """
    from app.planning.layouts import format_basis_label

    shifted: dict[str, object] = {}
    for coordinate, value in cells.items():
        letters = "".join(ch for ch in coordinate if ch.isalpha())
        digits = "".join(ch for ch in coordinate if ch.isdigit())
        shifted[f"{letters}{int(digits) + 1}"] = value
    shifted[label_cell] = format_basis_label(capture_id)
    return shifted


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


#: F11.1: оперативный «План выпуска» — плоская раскладка (research.md R3). П.6/REQ-6 (окно 026,
#: ФД v7 §2): колонка «Направление» обязательна — фикстуры несут сентинел «Итого» («без
#: разбивки», как исторические версии), реальные коды — в отдельных тестах П.6. Логическое
#: содержимое (группы, месяцы, значения) при добавлении колонки НЕ изменилось — те же 2 группы ×
#: 2 месяца, те же значения 100/200/50, поэтому тесты, использующие эти фикстуры как сценарий
#: (не как проверку конкретной механики разбора), продолжают работать без изменений.
def operational_fixture_without_asof_cells(year: int = 2026) -> dict[str, object]:
    """Без строки «На ДД.ММ» — шапка сразу первой строкой."""
    return {
        "A1": "Период", "B1": "Направление", "C1": "Аналитическая группа", "D1": "Масса",
        "A2": date(year, 7, 1), "B2": "Итого", "C2": "Бриллианты", "D2": 100,
        "A3": date(year, 8, 1), "B3": "Итого", "C3": "Бриллианты", "D3": 200,
        "A4": date(year, 7, 1), "B4": "Итого", "C4": "Массовка", "D4": 50,
        "A5": date(year, 8, 1), "B5": "Итого", "C5": "Массовка", "D5": 60,
    }


def operational_fixture_cells(year: int = 2026) -> dict[str, object]:
    """Оперативная плоская раскладка: 2 группы × 2 месяца, «На 21.07»; Массовка/август
    намеренно отсутствует строкой целиком (PR-EMPTY — эквивалент пустой ячейки блочной формы).

    `year` — параметр, а не часть содержимого файла (как и у блочной формы до F11.1): версии
    покупки/удаления различают загрузки того же файла под разными годами (тесты F8.2/F10).
    """
    return {
        "A1": "На 21.07",
        "A2": "Период", "B2": "Направление", "C2": "Аналитическая группа", "D2": "Масса",
        "A3": date(year, 7, 1), "B3": "Итого", "C3": "Бриллианты", "D3": 100,
        "A4": date(year, 8, 1), "B4": "Итого", "C4": "Бриллианты", "D4": 200,
        "A5": date(year, 7, 1), "B5": "Итого", "C5": "Массовка", "D5": 50,
    }


def operational_fixture_subset_cells(year: int = 2026) -> dict[str, object]:
    """ПОДМНОЖЕСТВО кортежей `operational_fixture_cells()`: только «Бриллианты», 2 месяца (F10).

    Существует ради единственного сценария, который отличает «удаляю мусор» от «меняю
    действующий план»: две версии, у которых кортежи пересекаются ЧАСТИЧНО. Загруженная ПОСЛЕ
    полной версии, она перекрывает 2 её кортежа из 3 — и удаление полной версии тогда убирает
    из «текущего плана» только один кортеж, а два исчезают незаметно. Это форма боевого случая
    (версия-проверка шаблона: 15 строк, из них в плане 5).

    Загруженная ПЕРЕД полной версией, она даёт зеркальный случай: удаление полной версии
    ВЕРНЁТ 2 кортежа к этой, более старой. Такого случая на боевом контуре сейчас нет, но
    контракт обязан его различать, иначе `tuples_reverting` не проверен ничем.
    """
    return {
        "A1": "На 21.07",
        "A2": "Период", "B2": "Направление", "C2": "Аналитическая группа", "D2": "Масса",
        "A3": date(year, 7, 1), "B3": "Итого", "C3": "Бриллианты", "D3": 111,
        "A4": date(year, 8, 1), "B4": "Итого", "C4": "Бриллианты", "D4": 222,
    }


def operational_fixture_invalid_as_of_cells(year: int = 2026) -> dict[str, object]:
    """«На 32.13» — формат метки верный, календарь нет (FR-023: отказ, а не ValueError)."""
    cells = operational_fixture_cells(year)
    cells["A1"] = "На 32.13"
    return cells


# ---------------------------------------------------------------------------
# F4: фикстуры, согласованные со справочниками (канон «ОПТ» после миграции 0003)
# ---------------------------------------------------------------------------


def annual_fixture_canon_cells() -> dict[str, object]:
    """Годовой файл в каноне справочников: ВЭД + «ОПТ заявки» + «ОПТ остатки» + агрегат «ИТОГ».

    Направления «ОПТ …» — те самые, что вводит миграция `0003`: без неё запись упала бы по FK,
    так что фикстура заодно доказывает необходимость миграции.
    """
    cells: dict[str, object] = {}
    cells.update(
        {
            "A3": "ВЭД", "D3": "Январь", "E3": "Февраль", "P3": "Год",
            "A4": "Бриллианты", "D4": 100.005, "E4": 200, "P4": 300,
            "A5": "Обручалка - бескаменка", "D5": 50.1, "E5": 60.24, "P5": 110.34,
            "D6": 150.1, "E6": 260.24, "P6": 410.34,  # подытог: A6 пусто
        }
    )
    cells.update(
        {
            "A8": "ОПТ заявки", "D8": "Январь", "E8": "Февраль", "P8": "Год",
            "A9": "Бриллианты", "D9": 10, "E9": 20, "P9": 30,
            "A10": "Цепи", "D10": 5, "P10": 5,  # E10 пусто — PR-EMPTY
        }
    )
    cells.update(
        {
            "A12": "ОПТ остатки", "D12": "Январь", "E12": "Февраль", "P12": "Год",
            "A13": "Цепи", "D13": 1.234, "E13": 2, "P13": 3.234,
        }
    )
    cells.update(
        {
            "A15": "ИТОГ", "D15": "Январь", "E15": "Февраль", "P15": "Год",
            "A16": "Бриллианты", "D16": 110, "E16": 220, "P16": 330,
        }
    )
    return cells


def annual_fixture_unknown_group_cells() -> dict[str, object]:
    """Метка группы, которой нет в зеркале, — reject-don't-map (FR-008)."""
    cells = annual_fixture_canon_cells()
    cells["A5"] = "Обручальные кольца"  # прежняя метка источника, в справочнике её нет
    return cells


def annual_fixture_case_mismatch_group_cells() -> dict[str, object]:
    """Совпадение с точностью до регистра символов: «Серебро акция» ≠ «Серебро Акция» (Q1)."""
    cells = annual_fixture_canon_cells()
    cells["A5"] = "Серебро акция"
    return cells


def annual_fixture_unknown_direction_cells() -> dict[str, object]:
    """Направление вне справочника — отказ приложения (FK остаётся лишь страховкой)."""
    cells = annual_fixture_canon_cells()
    cells["A8"] = "ОСП заявки"  # значение ДО миграции 0003 — после неё его в справочнике нет
    return cells


def annual_fixture_negative_mass_cells() -> dict[str, object]:
    """Отрицательная масса — число, поэтому парсер её пропускает; ловит запись (INV-2)."""
    cells = annual_fixture_canon_cells()
    cells["D4"] = -100
    return cells


def annual_fixture_astronomic_mass_cells() -> dict[str, object]:
    """Значение, на котором падает сама конвертация в Decimal (≥ 1e26) — отказ парсера.

    Порог не умозрительный: `Decimal(str(1e300)).quantize(Decimal("0.01"))` бросает
    `decimal.InvalidOperation`, то есть без проверки это была бы 500, а не 400.
    """
    cells = annual_fixture_canon_cells()
    cells["D4"] = 1e300
    return cells


def annual_fixture_aggregates_only_cells() -> dict[str, object]:
    """Только блок-агрегат «ИТОГ»: разбор проходит, листовых фактов 0 (FR-019)."""
    return {
        "A3": "ИТОГ", "D3": "Январь", "E3": "Февраль", "P3": "Год",
        "A4": "Бриллианты", "D4": 110, "E4": 220, "P4": 330,
    }


# ---------------------------------------------------------------------------
# F11.1: плоская раскладка «Плана выпуска» (годовая и оперативная) — обе меры (масса, масса в
# чистоте) в одной строке (specs/014-mass-fine-measure/research.md R1-R7). Блочные
# `annual_fixture_*` выше ОСТАЮТСЯ и используются с явным `indicator="План остатков"` — там, где
# тест проверяет блочную МЕХАНИКУ (преамбула, агрегаты, шапка месяцев), а не форму «Плана
# выпуска» (эта фича не трогает блочную раскладку других показателей).
# ---------------------------------------------------------------------------


def flat_output_annual_fixture_cells() -> dict[str, object]:
    """Годовой плоский «План выпуска», в каноне справочников — те же значения ПО СМЫСЛУ, что
    `annual_fixture_canon_cells()` (9 листовых фактов: ВЭД + ОПТ заявки + ОПТ остатки), но без
    блока-агрегата «ИТОГ» — плоская форма агрегатов не несёт вовсе (PR-DROP неприменим).

    Координаты строк данных (для тестов, мутирующих конкретную ячейку):
      2 = (Январь, ВЭД, Бриллианты, масса=100.005, чистота=95)
      3 = (Февраль, ВЭД, Бриллианты, масса=200)
      4 = (Январь, ВЭД, «Обручалка - бескаменка», масса=50.1)
      5 = (Февраль, ВЭД, «Обручалка - бескаменка», масса=60.24)
      6 = (Январь, ОПТ заявки, Бриллианты, масса=10, чистота=8)
      7 = (Февраль, ОПТ заявки, Бриллианты, масса=20)
      8 = (Январь, ОПТ заявки, Цепи, масса=5) — Февраль этой группы намеренно отсутствует
          строкой целиком (PR-EMPTY эквивалент пустой ячейки блочной формы)
      9 = (Январь, ОПТ остатки, Цепи, масса=1.234)
      10 = (Февраль, ОПТ остатки, Цепи, масса=2)
    «Масса в чистоте» заполнена ЧАСТИЧНО (строки 2 и 6) — доказывает, что мера заполняется по
    строке независимо от остальных, не всем файлом разом.
    """
    return {
        "A1": "Период", "B1": "Направление", "C1": "Вид договора", "D1": "Аналитическая группа",
        "E1": "Масса", "F1": "Масса в чистоте",
        "A2": date(2026, 1, 1), "B2": "ВЭД", "D2": "Бриллианты", "E2": 100.005, "F2": 95,
        "A3": date(2026, 2, 1), "B3": "ВЭД", "D3": "Бриллианты", "E3": 200,
        "A4": date(2026, 1, 1), "B4": "ВЭД", "D4": "Обручалка - бескаменка", "E4": 50.1,
        "A5": date(2026, 2, 1), "B5": "ВЭД", "D5": "Обручалка - бескаменка", "E5": 60.24,
        "A6": date(2026, 1, 1), "B6": "ОПТ заявки", "D6": "Бриллианты", "E6": 10, "F6": 8,
        "A7": date(2026, 2, 1), "B7": "ОПТ заявки", "D7": "Бриллианты", "E7": 20,
        "A8": date(2026, 1, 1), "B8": "ОПТ заявки", "D8": "Цепи", "E8": 5,
        "A9": date(2026, 1, 1), "B9": "ОПТ остатки", "D9": "Цепи", "E9": 1.234,
        "A10": date(2026, 2, 1), "B10": "ОПТ остатки", "D10": "Цепи", "E10": 2,
    }


def flat_output_annual_fixture_row_without_measures_cells() -> dict[str, object]:
    """Строка с заполненными измерениями, но БЕЗ единой меры — пропуск, не отказ (REQ-4,
    research.md R4). Добавляет 11-ю строку данных (Март, ВЭД, Бриллианты) без массы/чистоты —
    итоговый payload остаётся 9 фактами, эта строка в него не попадает."""
    cells = flat_output_annual_fixture_cells()
    cells["A11"] = date(2026, 3, 1)
    cells["B11"] = "ВЭД"
    cells["D11"] = "Бриллианты"
    return cells


def flat_output_annual_fixture_no_data_rows_cells() -> dict[str, object]:
    """Файл, где ВСЕ строки без единой меры — после пропуска не остаётся ни одной строки с
    данными (REQ-4, research.md R4, data-model.md §8 INV-NEW-2) — отказ, не пустая версия."""
    return {
        "A1": "Период", "B1": "Направление", "C1": "Вид договора", "D1": "Аналитическая группа",
        "E1": "Масса", "F1": "Масса в чистоте",
        "A2": date(2026, 1, 1), "B2": "ВЭД", "D2": "Бриллианты",
        "A3": date(2026, 2, 1), "B3": "ВЭД", "D3": "Бриллианты",
    }


def flat_output_annual_fixture_fineness_exceeds_mass_cells() -> dict[str, object]:
    """`mass_fine_g > mass_g` в строке 2 (REQ-5) — детерминированный отказ на записи."""
    cells = flat_output_annual_fixture_cells()
    cells["F2"] = 150  # масса в строке 2 = 100.005 < 150
    return cells


def flat_output_annual_fixture_fineness_without_mass_cells() -> dict[str, object]:
    """`mass_fine_g` заполнена, `mass_g` — нет, в одной строке (REQ-5): чистота без массы для
    «Плана выпуска» не определена (действующее заключение, раздел 10.1)."""
    cells = flat_output_annual_fixture_cells()
    del cells["E3"]
    cells["F3"] = 50
    return cells


def flat_output_operational_fixture_cells() -> dict[str, object]:
    """Оперативный плоский «План выпуска»: те же 2 группы × 2 месяца, что
    `operational_fixture_cells()`, обе меры; направление — сентинел «Итого» из файла
    (П.6/REQ-6: колонка обязательна, «Итого» = «без разбивки»)."""
    return {
        "A1": "На 21.07",
        "A2": "Период", "B2": "Направление", "C2": "Аналитическая группа",
        "D2": "Масса", "E2": "Масса в чистоте",
        "A3": date(2026, 7, 1), "B3": "Итого", "C3": "Бриллианты", "D3": 100, "E3": 90,
        "A4": date(2026, 8, 1), "B4": "Итого", "C4": "Бриллианты", "D4": 200,
        "A5": date(2026, 7, 1), "B5": "Итого", "C5": "Массовка", "D5": 50,
    }


def flat_output_operational_fixture_row_without_measures_cells() -> dict[str, object]:
    """Строка с группой и периодом, но без единой меры — пропуск, не отказ (REQ-4)."""
    cells = flat_output_operational_fixture_cells()
    cells["A6"] = date(2026, 8, 1)
    cells["B6"] = "Итого"
    cells["C6"] = "Массовка"
    return cells


def flat_output_operational_fixture_carryover_cells() -> dict[str, object]:
    """Переходящий оперативный файл (П.5/REQ-5, окно 026): хвост {year−1} (декабрь 2025) +
    начало {year} (январь–март 2026) — принимается при year=2026, окно {2025, 2026}.
    Направление — реальные коды (П.6/REQ-6): файл с разбивкой, как живой базис."""
    return {
        "A1": "На 31.12",
        "A2": "Период", "B2": "Направление", "C2": "Аналитическая группа",
        "D2": "Масса", "E2": "Масса в чистоте",
        "A3": date(2025, 12, 1), "B3": "ВЭД", "C3": "Бриллианты", "D3": 100, "E3": 90,
        "A4": date(2026, 1, 1), "B4": "ВЭД", "C4": "Бриллианты", "D4": 200,
        "A5": date(2026, 2, 1), "B5": "Розница", "C5": "Массовка", "D5": 50,
        "A6": date(2026, 3, 1), "B6": "Розница", "C6": "Массовка", "D6": 60,
    }


# ---------------------------------------------------------------------------
# F9.2: блочная раскладка «Остатки»/«Оборачиваемость» (преамбула, месяцы в B..D) и плоская
# раскладка «Плана продаж» (specs/011-raskladki-po-pokazatelyu).
# ---------------------------------------------------------------------------


def block_fixture_with_preamble_cells(title: str = "Остатки") -> dict[str, object]:
    """Блочная раскладка: титульная строка (только столбец B, столбец A пуст) перед первым
    блоком; месяцы стоят в `B..D`, а не в `D..F` — воспроизводит сдвиг `B..M` реального образца
    остатков/оборачиваемости в меньшем масштабе (парсер читает по подписи, не по букве столбца).
    Один блок «ВЭД», 2 группы × 3 месяца — ожидаемый payload: 6 строк.
    """
    return {
        "B1": title,
        "A3": "ВЭД", "B3": "Январь", "C3": "Февраль", "D3": "Март",
        "A4": "Бриллианты", "B4": 100, "C4": 200, "D4": 300,
        "A5": "Массовка", "B5": 50, "C5": 60, "D5": 70,
    }


def block_fixture_no_preamble_cells() -> dict[str, object]:
    """Тот же блок, без титульной строки — для сравнения «с преамбулой / без» (регрессия)."""
    return {
        "A1": "ВЭД", "B1": "Январь", "C1": "Февраль", "D1": "Март",
        "A2": "Бриллианты", "B2": 100, "C2": 200, "D2": 300,
        "A3": "Массовка", "B3": 50, "C3": 60, "D3": 70,
    }


def block_fixture_broken_first_header_cells() -> dict[str, object]:
    """Первый блок сломан опечаткой в шапке (столбец A ЗАПОЛНЕН — не преамбула по критерию R1),
    второй блок корректен. Регрессия: опечатка первого блока обязана отклонить файл целиком, а
    не быть тихо принятой за преамбулу (research.md R1, Rationale).
    """
    cells: dict[str, object] = {
        "A3": "ВЭД", "B3": "Январь", "C3": "Мартobre",
        "A4": "Бриллианты", "B4": 100, "C4": 200,
    }
    cells.update(
        {
            "A8": "Розница", "B8": "Январь", "C8": "Февраль",
            "A9": "Бриллианты", "B9": 10, "C9": 20,
        }
    )
    return cells


#: Шапка плоской раскладки «Плана продаж» (F9.2) — порядок столбцов такой же, что и в контракте;
#: `sales_fixture_reordered_header_cells` ниже доказывает, что порядок не имеет значения.
_SALES_HEADER_ROW: dict[str, object] = {
    "A1": "Период",
    "B1": "Направление",
    "C1": "Вид договора",
    "D1": "Аналитическая группа",
    "E1": "Масса",
    "F1": "Выручка",
    "G1": "Маржа",
}

#: (период, направление, вид договора, группа, масса, выручка, маржа) — `None` = пустая ячейка.
#: Четыре первые строки — именованные сценарии (оба вида договора, отрицательная и пустые меры),
#: на них ссылаются тесты по точным значениям массы; остальные — заполнение объёма до ≥30 строк
#: (spec.md SC-002), с уникальным периодом у каждой (шаг 7 дней), чтобы кортеж измерений не
#: повторился ни с именованными строками, ни между собой (`_register_unique`, PR-REJECT).
_SALES_NAMED_ROWS: tuple[tuple, ...] = (
    (date(2026, 1, 15), "ВЭД", "С покупателем", "Бриллианты", 100, 250, 25),
    (date(2026, 2, 10), "ВЭД", "С давальцем", "Массовка", 50, 120, -12.5),
    (date(2026, 3, 5), "Розница", "С покупателем", "Бриллианты", 200, None, 40),
    (date(2026, 4, 20), "Розница", "С покупателем", "Массовка", 30, 80, None),
    # Дата ПОСЛЕ 1 декабря — регрессия верхней границы окна сверки
    # (`reconciliation.fetch_current_registry_rows`): `period <= date(year, 12, 1)` молча
    # вырезал бы эту строку из сверки (найдено /speckit-verify, third round), при том что
    # блочные раскладки всегда несут день=01, и граница была написана в расчёте на них.
    (date(2026, 12, 15), "Е-ком", "С покупателем", "Цепи", 400, 900, 90),
)

_SALES_FILLER_ROWS: tuple[tuple, ...] = tuple(
    (
        date(2026, 1, 1) + timedelta(days=i * 7),
        ("ВЭД", "Розница", "Е-ком")[i % 3],
        ("С покупателем", "С давальцем")[i % 2],
        ("Бриллианты", "Массовка", "Цепи")[i % 3],
        1000 + i,
        2000 + i,
        100 + i,
    )
    for i in range(25)
)

_SALES_DATA_ROWS: tuple[tuple, ...] = _SALES_NAMED_ROWS + _SALES_FILLER_ROWS


def sales_fixture_cells() -> dict[str, object]:
    """Плоская раскладка «Плана продаж»: 30 строк (spec.md SC-002), оба вида договора,
    отрицательная маржа (строка 2), пустая выручка (строка 3), пустая маржа (строка 4) —
    PR-EMPTY на всех трёх мерах; остальные 26 строк — заполнение объёма, все три меры заданы.
    """
    cells: dict[str, object] = dict(_SALES_HEADER_ROW)
    for offset, (period, direction, contract, group, mass, revenue, margin) in enumerate(
        _SALES_DATA_ROWS, start=2
    ):
        cells[f"A{offset}"] = period
        cells[f"B{offset}"] = direction
        cells[f"C{offset}"] = contract
        cells[f"D{offset}"] = group
        if mass is not None:
            cells[f"E{offset}"] = mass
        if revenue is not None:
            cells[f"F{offset}"] = revenue
        if margin is not None:
            cells[f"G{offset}"] = margin
    return cells


#: Та же семантика, что `_SALES_HEADER_ROW`, но столбцы физически переставлены — доказывает, что
#: шапка плоской раскладки читается по подписи, а не по букве столбца (research.md R3).
_SALES_HEADER_ROW_REORDERED: dict[str, str] = {
    "period": "C",
    "direction": "D",
    "contract_type": "G",
    "analytic_group": "A",
    "mass": "B",
    "revenue": "E",
    "margin": "F",
}


def sales_fixture_reordered_header_cells() -> dict[str, object]:
    """Тот же набор строк, что `sales_fixture_cells`, но столбцы шапки переставлены."""
    labels = {
        _SALES_HEADER_ROW_REORDERED["analytic_group"]: "Аналитическая группа",
        _SALES_HEADER_ROW_REORDERED["mass"]: "Масса",
        _SALES_HEADER_ROW_REORDERED["period"]: "Период",
        _SALES_HEADER_ROW_REORDERED["direction"]: "Направление",
        _SALES_HEADER_ROW_REORDERED["revenue"]: "Выручка",
        _SALES_HEADER_ROW_REORDERED["margin"]: "Маржа",
        _SALES_HEADER_ROW_REORDERED["contract_type"]: "Вид договора",
    }
    cells: dict[str, object] = {f"{col}1": label for col, label in labels.items()}
    for offset, (period, direction, contract, group, mass, revenue, margin) in enumerate(
        _SALES_DATA_ROWS, start=2
    ):
        cells[f"{_SALES_HEADER_ROW_REORDERED['period']}{offset}"] = period
        cells[f"{_SALES_HEADER_ROW_REORDERED['direction']}{offset}"] = direction
        cells[f"{_SALES_HEADER_ROW_REORDERED['contract_type']}{offset}"] = contract
        cells[f"{_SALES_HEADER_ROW_REORDERED['analytic_group']}{offset}"] = group
        if mass is not None:
            cells[f"{_SALES_HEADER_ROW_REORDERED['mass']}{offset}"] = mass
        if revenue is not None:
            cells[f"{_SALES_HEADER_ROW_REORDERED['revenue']}{offset}"] = revenue
        if margin is not None:
            cells[f"{_SALES_HEADER_ROW_REORDERED['margin']}{offset}"] = margin
    return cells


def sales_fixture_year_mismatch_cells() -> dict[str, object]:
    """Одна строка датирована другим годом — PR-SALES-YEAR (FR-008)."""
    cells = sales_fixture_cells()
    cells["A3"] = date(2027, 3, 5)
    return cells


def sales_fixture_no_measure_columns_cells() -> dict[str, object]:
    """Шапка без единого столбца меры — структурный отказ (найдено /speckit-review, M1):
    без этой проверки каждая строка данных была бы фактом без единого числа, а сверка такую
    строку не сравнивала бы вовсе (`measures.measure_values(row)` пуст)."""
    cells = sales_fixture_cells()
    for coord in ("E1", "F1", "G1"):
        del cells[coord]
    return cells


def sales_fixture_row_without_measures_cells() -> dict[str, object]:
    """Шапка в порядке, но ОДНА строка данных не несёт ни одной меры — та же находка M1, но на
    уровне строки, а не шапки целиком."""
    cells = sales_fixture_cells()
    for coord in ("E3", "F3", "G3"):
        cells.pop(coord, None)
    return cells


def sales_fixture_duplicate_header_label_cells() -> dict[str, object]:
    """Два столбца с одинаковой распознанной подписью «Масса» — правка источника, не оставившая
    понятно, какой из них актуален (найдено /speckit-review, S3)."""
    cells = sales_fixture_cells()
    cells["H1"] = "Масса"
    return cells


def sales_fixture_itog_row_cells() -> dict[str, object]:
    """Строка с меткой направления «Итого» (сентинел оперативной раскладки) — у плоской раскладки
    продаж нет понятия строки-агрегата, и `reject-don't-map` её не ловит, т.к. «Итого» — валидный
    код `dict_plan_direction` (найдено /speckit-review, S2)."""
    cells = sales_fixture_cells()
    cells["B3"] = "Итого"
    return cells


def sales_fixture_same_tuple_different_contract_type_cells() -> dict[str, object]:
    """Два ряда с ОДИНАКОВЫМ (период, направление, группа), различающиеся только видом договора —
    воспроизводит версию 12 боевого контура (F9.3, task-spec «Зачем это нужно»): 240 строк
    «С давальцем» / 360 «С покупателем» на пересекающихся сочетаниях прочих измерений. Дефект,
    который эта фикстура ловит: выгрузка/таблица без колонки «Вид договора» показывает эти два
    факта как один дубль (масса 400 г «с давальцем» и 0 г «с покупателем» — тот же контраст, что в
    замере на бою).
    """
    cells: dict[str, object] = dict(_SALES_HEADER_ROW)
    cells["A2"] = date(2026, 5, 1)
    cells["B2"] = "ВЭД"
    cells["C2"] = "С давальцем"
    cells["D2"] = "Бриллианты"
    cells["E2"] = 400
    cells["F2"] = 1000
    cells["G2"] = 100
    cells["A3"] = date(2026, 5, 1)
    cells["B3"] = "ВЭД"
    cells["C3"] = "С покупателем"
    cells["D3"] = "Бриллианты"
    cells["E3"] = 0
    cells["F3"] = 500
    cells["G3"] = 50
    return cells


# --- Справочники: состояние реальной БД после миграций 0002 + 0003 ----------

#: Показатели до F9.1 — канон для теста миграции 0003.
DICT_INDICATORS_AFTER_0003: tuple[tuple[str, str], ...] = (("План выпуска", "План выпуска"),)

#: Показатели после 0006 (+3 значения, F9.1).
DICT_INDICATORS: tuple[tuple[str, str], ...] = DICT_INDICATORS_AFTER_0003 + (
    ("План остатков", "План остатков"),
    ("План оборачиваемости", "План оборачиваемости"),
    ("План продаж", "План продаж"),
)

DICT_PLAN_KINDS: tuple[tuple[str, str], ...] = (
    ("Годовой", "Годовой"),
    ("Оперативный", "Оперативный"),
)

#: Канон направлений: «ОПТ заявки»/«ОПТ остатки» вместо «ОСП заявки»/«Остатки ОСП» (0003).
DICT_DIRECTIONS_AFTER_0003: tuple[tuple[str, str], ...] = (
    ("ВЭД", "ВЭД"),
    ("Сети", "Сети"),
    ("ОПТ заявки", "ОПТ заявки"),
    ("ОПТ остатки", "ОПТ остатки"),
    ("Розница", "Розница"),
    ("Е-ком", "Е-ком"),
    ("Казахстан", "Казахстан"),
    ("Итого", "Итого"),
)

#: После 0006 справочник направлений становится из девяти. ⚠️ «ОСП» — НЕ возврат канона,
#: уведённого миграцией 0003 в «ОПТ *», а отдельное девятое направление (F9.1).
#: 028/П.2 (миграция 0019): «Выставка» уводит канон дальше — «после 0006» закреплён
#: отдельной константой (грабля «тест, сверяющий справочник ЦЕЛИКОМ, краснеет от
#: следующей миграции»; канон 0003/0006/0019 — по своей ревизии).
DICT_DIRECTIONS_AFTER_0006: tuple[tuple[str, str], ...] = (
    DICT_DIRECTIONS_AFTER_0003 + (("ОСП", "ОСП"),)
)

#: Текущий канон — состояние после ПОСЛЕДНЕЙ миграции (0019, 028/П.2): «Выставка».
DICT_DIRECTIONS: tuple[tuple[str, str], ...] = (
    DICT_DIRECTIONS_AFTER_0006 + (("Выставка", "Выставка"),)
)

#: Вид договора — шестое измерение (0006). Значение по умолчанию — «С покупателем».
DICT_CONTRACT_TYPES: tuple[tuple[str, str], ...] = (
    ("С давальцем", "С давальцем"),
    ("С покупателем", "С покупателем"),
)

#: Меры регистра (0006 + 0008 «mass_fine_g», F11.1): код = имя колонки, единица, аддитивность.
DICT_MEASURES: tuple[tuple[str, str, str, bool], ...] = (
    ("mass_g", "Масса, г", "грамм", True),
    ("revenue", "Выручка", "рубль", True),
    ("margin", "Маржа", "рубль", True),
    ("turnover_months", "Оборачиваемость, мес", "месяц", False),
    ("mass_fine_g", "Масса в чистоте, г", "грамм", True),
)

#: Объявление «показатель → допустимые меры» (0006 + 0008, F11.1).
DICT_INDICATOR_MEASURES: tuple[tuple[str, str], ...] = (
    ("План выпуска", "mass_g"),
    ("План выпуска", "mass_fine_g"),
    ("План остатков", "mass_g"),
    ("План оборачиваемости", "turnover_months"),
    ("План продаж", "mass_g"),
    ("План продаж", "revenue"),
    ("План продаж", "margin"),
)

#: Состояние ДО F11.1 (только 0006) — для тестов миграции 0006, которые не должны знать про
#: 0008: тест миграции N не обязан краснеть от каждой следующей миграции (docs/pitfalls.md).
DICT_MEASURES_AFTER_0006: tuple[tuple[str, str, str, bool], ...] = tuple(
    row for row in DICT_MEASURES if row[0] != "mass_fine_g"
)
DICT_INDICATOR_MEASURES_AFTER_0006: tuple[tuple[str, str], ...] = tuple(
    pair for pair in DICT_INDICATOR_MEASURES if pair != ("План выпуска", "mass_fine_g")
)

#: Зеркало `Справочники.АналитическиеГруппы` — снимок источника из миграции 0002.
DICT_ANALYTIC_GROUPS: tuple[tuple[str, str], ...] = (
    ("00001", "Бриллианты"),
    ("00002", "Массовка"),
    ("00003", "Обручалка - бескаменка"),
    ("00004", "Обручальные кольца с брил"),
    ("00005", "Цепи"),
    ("00006", "Серебро"),
    ("00007", "Серебро цепи"),
    ("00008", "_Комплектующие"),
    ("00009", "Услуги"),
    ("00010", "Серебро Акция"),
)


async def seed_dictionaries(session: AsyncSession) -> None:
    """Засеять справочники и объявление мер так, как их оставляют миграции 0002 … 0008."""
    session.add_all(
        [PlanIndicator(code=code, name=name) for code, name in DICT_INDICATORS]
        + [PlanKind(code=code, name=name) for code, name in DICT_PLAN_KINDS]
        + [PlanDirection(code=code, name=name) for code, name in DICT_DIRECTIONS]
        + [AnalyticGroup(code=code, name=name) for code, name in DICT_ANALYTIC_GROUPS]
        + [PlanContractType(code=code, name=name) for code, name in DICT_CONTRACT_TYPES]
        + [
            PlanMeasure(code=code, name=name, unit=unit, is_additive=additive)
            for code, name, unit, additive in DICT_MEASURES
        ]
    )
    # Связка ссылается на показатели и меры — flush ДО её вставки, иначе FK на SQLite с
    # включёнными foreign_keys упадёт на порядке.
    await session.flush()
    session.add_all(
        [
            PlanIndicatorMeasure(indicator_code=indicator, measure_code=measure)
            for indicator, measure in DICT_INDICATOR_MEASURES
        ]
    )
    await session.commit()
