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

    `sheet`/`row`/`column` — координаты ячейки-источника; опциональны (по умолчанию `None`) и не
    входят в запись (F4 `writer.build_write_payload` их не читает) — нужны ИСКЛЮЧИТЕЛЬНО для
    отчёта о расхождениях сверки (F5, FR-004/FR-005 specs/004-sverka-s-istochnikom/spec.md).
    """

    period: date
    indicator_code: str
    plan_kind_code: str
    direction_code: str
    analytic_group_code: str
    mass_g: Decimal
    sheet: str | None = None
    row: int | None = None
    column: str | None = None


@dataclass(frozen=True, slots=True)
class BatchMeta:
    """Метаданные загрузки — вход для будущей записи в `load_batch` (F4), не запись сама по себе."""

    param_year: int
    param_plan_kind: str
    source_file: str
    row_count: int
    as_of: date | None = None


@dataclass(frozen=True, slots=True)
class AggregateScope:
    """Какие измерения зафиксированы у контрольной суммы (F5); отсутствующее (`None`) — сумма по
    всем значениям этого измерения в рамках года/вида плана данной сверки.

    `indicator_code`/`plan_kind_code` в scope не входят — они общие для всей сверки (см.
    specs/004-sverka-s-istochnikom/data-model.md §2).
    """

    period: date | None = None
    direction_code: str | None = None
    analytic_group_code: str | None = None


@dataclass(frozen=True, slots=True)
class SourceAggregate:
    """Отбрасываемая агрегатная ячейка источника («ИТОГ», подытог, столбец «Год») — F5.

    Не запись БД: чистый payload-объект, как `PlanOutputRow`. `expected_value` — значение ячейки
    БЕЗ округления до 2 знаков (в отличие от `round_mass`): дополнительное округление внесло бы
    погрешность в эталон, с которым сравнивается сумма регистра (specs/004.../research.md §R2).
    """

    sheet: str
    row: int
    column: str
    scope: AggregateScope
    expected_value: Decimal
    label: str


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
