"""Общие константы и хелперы для обеих раскладок (годовой/оперативный).

Раскладка выбирается ПАРАМЕТРОМ `plan_kind` вызывающего кода, не эвристикой по содержимому файла
(research.md, specs/002-excel-parsing-plan-output) — здесь только словарь месяцев и мелкие утилиты,
общие для `parser.py`.
"""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from numbers import Number

INDICATOR_CODE = "План выпуска"

MONTHS: dict[str, int] = {
    "Январь": 1,
    "Февраль": 2,
    "Март": 3,
    "Апрель": 4,
    "Май": 5,
    "Июнь": 6,
    "Июль": 7,
    "Август": 8,
    "Сентябрь": 9,
    "Октябрь": 10,
    "Ноябрь": 11,
    "Декабрь": 12,
}

YEAR_COLUMN_LABEL = "Год"

#: Границы ресурса `mass_g` (DECIMAL(18,2) в регистре). Ноль допустим — явно указанный ноль
#: это значение; отрицательная масса — нет (INV-2 контракта регистра). Живут здесь, а не в
#: `writer`, потому что нужны обеим сторонам: парсер отсекает величину, при которой падает
#: сама конвертация в Decimal, writer — знаковую/диапазонную проверку перед записью.
MASS_MIN = Decimal("0")
MASS_MAX = Decimal("9999999999999999.99")

ANNUAL_AGGREGATE_DIRECTION = "ИТОГ"

_AS_OF_PATTERN = re.compile(r"[Нн]а\s+(\d{1,2})\.(\d{1,2})")


def round_mass(value: object) -> Decimal:
    """Округление массы до 2 знаков (PR-ROUND) — гасит float-шум Excel-арифметики."""
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def is_number(value: object) -> bool:
    return isinstance(value, Number) and not isinstance(value, bool)


def is_mass_representable(value: object) -> bool:
    """Влезает ли значение ячейки в диапазон ресурса — проверка ДО квантования.

    `round_mass` на величинах порядка 1e26 и выше бросает `decimal.InvalidOperation`
    (не хватает точности контекста), то есть отказ ушёл бы мимо контракта. Здесь же
    отсекаются `inf`/`NaN`: сравнивать их с границей нельзя — `Decimal` бросил бы
    `InvalidOperation` уже на самом сравнении.
    """
    try:
        magnitude = abs(Decimal(str(value)))
    except (InvalidOperation, ValueError):
        return False
    return magnitude.is_finite() and magnitude <= MASS_MAX


def parse_as_of_label(label: str, year: int) -> tuple[int, int] | None:
    """Разобрать «На ДД.ММ» → (день, месяц); None, если метка не подходит под формат."""
    match = _AS_OF_PATTERN.search(label)
    if not match:
        return None
    day, month = int(match.group(1)), int(match.group(2))
    return day, month
