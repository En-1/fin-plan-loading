"""Payload-контракт парсера «План выпуска» (F3).

Это НЕ модель БД (та — src/db/models.py, реализована в F2) — это объекты, которыми парсер
обменивается с вызывающим кодом (F4). Пакет не импортирует SQLAlchemy/FastAPI (см. plan.md).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class PlanOutputRow:
    """Один листовой факт: масса по кортежу 5 измерений.

    Ссылочная валидация `*_code` по справочникам БД сюда не входит (Clarifications Q1,
    specs/002-excel-parsing-plan-output/spec.md) — коды передаются как есть из файла.
    """

    period: date
    indicator_code: str
    plan_kind_code: str
    direction_code: str
    analytic_group_code: str
    mass_g: Decimal


@dataclass(frozen=True, slots=True)
class BatchMeta:
    """Метаданные загрузки — вход для будущей записи в `load_batch` (F4), не запись сама по себе."""

    param_year: int
    param_plan_kind: str
    source_file: str
    row_count: int
    as_of: date | None = None


@dataclass(eq=False)
class ParsingError(Exception):
    """Детерминированный отказ парсинга: понятная причина + координаты, где применимо.

    Не frozen/slots: наследование от `Exception` требует обычного `__init__`, чтобы
    `BaseException.args` заполнялся корректно (см. `__post_init__`). `eq=False` —
    как у обычных исключений: сравнение и хеш по identity, а не по содержимому полей.
    """

    message: str
    sheet: str | None = None
    row: int | None = None
    column: str | None = None

    def __post_init__(self) -> None:
        super().__init__(str(self))

    def __str__(self) -> str:
        location = []
        if self.sheet:
            location.append(f"лист «{self.sheet}»")
        if self.row is not None:
            location.append(f"строка {self.row}")
        if self.column:
            location.append(f"столбец {self.column}")
        suffix = f" ({', '.join(location)})" if location else ""
        return f"{self.message}{suffix}"
