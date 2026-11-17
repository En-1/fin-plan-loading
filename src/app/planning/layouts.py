"""Общие константы и хелперы для раскладок регистра плановых показателей.

Раскладка выбирается ПАРАМЕТРАМИ `plan_kind` и (с F9.2) `indicator` вызывающего кода, не
эвристикой по содержимому файла (research.md, specs/002-excel-parsing-plan-output;
specs/011-raskladki-po-pokazatelyu) — здесь только словарь месяцев и мелкие утилиты, общие для
`parser.py`.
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
#:
#: F9.2: `round_mass`/`is_mass_representable`/`MASS_MAX` используются парсером для ВСЕХ мер с
#: 2 знаками (масса, выручка, маржа, оборачиваемость), не только для массы — имя историческое
#: (specs/011/research.md R9). Обе функции проверяют только представимость числа в `Decimal`
#: без переполнения при квантовании и верхнюю границу по модулю — ни то, ни другое не
#: специфично для массы содержательно; `MASS_MAX` дословно равен `measures._MONEY_MAX`. Точный
#: знак/диапазон по каждой мере (например, меньший максимум для оборачиваемости, отрицательная
#: маржа) — по-прежнему проверяет запись через `measures.MEASURE_RANGE`, не эти функции.
MASS_MIN = Decimal("0")
MASS_MAX = Decimal("9999999999999999.99")

ANNUAL_AGGREGATE_DIRECTION = "ИТОГ"

_AS_OF_PATTERN = re.compile(r"[Нн]а\s+(\d{1,2})\.(\d{1,2})")

#: F18: служебная строка батча-основы над шапкой/блоком — «Батч-основа: <capture_id>».
#: Один источник формата для шаблона (пишет) и парсера (читает) — как `_AS_OF_PATTERN`
#: для «На ДД.ММ». Число — только `\d+`: подпись без числа («Батч-основа:») под паттерн
#: НЕ попадает и остаётся посторонней строкой до шапки — отказом, а не пустой меткой.
BASIS_LABEL_PREFIX = "Батч-основа"

_BASIS_PATTERN = re.compile(r"[Бб]атч-основа:\s*(\d+)")


def format_basis_label(capture_id: int) -> str:
    """Служебная строка батча-основы для файла: «Батч-основа: <capture_id>» (PR-BASIS)."""
    return f"{BASIS_LABEL_PREFIX}: {capture_id}"


def parse_basis_label(label: str) -> int | None:
    """«Батч-основа: N» → N; None, если метка не подходит под формат (PR-BASIS).

    Существование слепка здесь НЕ проверяется — парсер чистая функция без БД; валидация
    ссылки на `capture_batch` идёт на приёме загрузки, до записи.
    """
    match = _BASIS_PATTERN.search(label)
    return int(match.group(1)) if match else None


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
