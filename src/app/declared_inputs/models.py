"""Доменные типы регистра объявленных входов: константы, ошибки, разбор тела правки.

Модуль знает про разбор и доменные правила, но НЕ про SQLAlchemy/FastAPI: БД —
`writer`/`queries`, HTTP — `app.routers.declared_inputs`.

Правила приёма — data-model.md фичи 019 (§5): порядок отказов детерминирован, любое
нарушение даёт `DeclaredRejectedError` с причиной, пригодной оператору, и НЕ меняет
регистр (транзакционность в `writer`).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

log = logging.getLogger("fin_plan.declared_inputs.models")

# --- происхождение строки (Р-1) ----------------------------------------------------------

ORIGIN_MANUAL = "manual"
ORIGIN_CALCULATED = "calculated"
ORIGINS = (ORIGIN_MANUAL, ORIGIN_CALCULATED)

STATUS_ACCEPTED = "accepted"

#: Пределы колонок — синхронны миграции 0013 (проверяются тестом суждения литералов).
CLIENT_REF_MAX = 64
EXTERNAL_REF_MAX = 400
LOADED_BY_MAX = 255

#: Масса: NUMERIC(18,3) — граммы, 3 знака. Точность — часть контракта мер.
MASS_SCALE = 3

#: Верхняя граница меры: 18 разрядов NUMERIC минус 3 дробных = 15 ЦЕЛЫХ разрядов.
#: Больше — переполнение колонки на INSERT (DataError → 500, а не 422), поэтому
#: граница проверяется при приёме, как нижняя и масштаб (SF-1, класс S1, бэклог 019).
MASS_PRECISION = 18
MASS_INTEGER_DIGITS = MASS_PRECISION - MASS_SCALE

#: `reverts_batch_id` — идентификатор версии, с 1.
ID_MIN = 1


def shortened(value: str, limit: int = 60) -> str:
    """Обрезать для сообщения отказа: причина читается оператором, а не дебажится."""
    if len(value) <= limit:
        return value
    return value[: limit - 1] + "…"


class DeclaredRejectedError(Exception):
    """Дефект содержимого правки: 422, регистр не меняется (аналог CaptureRejectedError)."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class DeclaredStaleBasisError(Exception):
    """Базис сменился: 409, оператор повторяет осознанно на свежих операндах.

    `fresh_operands` — те, на которых следует пересогласовать правку: последний живой
    слепок того же зерна и/или последняя успешная версия той же оси планирования
    (None — свежее по этой оси не находили, т.е. не она причина отказа).
    """

    def __init__(self, message: str, fresh_capture: dict[str, Any] | None, fresh_load_batch: dict[str, Any] | None):
        super().__init__(message)
        self.message = message
        self.fresh_operands = {
            "capture": fresh_capture,
            "load_batch": fresh_load_batch,
        }


class DeclaredClientRefConflictError(Exception):
    """Тот же ключ отправки с другим телом: 409, не тихая замена (принцип III)."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class DeclaredNotFoundError(Exception):
    """Запрошенной версии нет: 404."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass(frozen=True, slots=True)
class DeclaredRowIn:
    """Одна строка правки из тела запроса — после валидации."""

    period: date
    request_period: date
    direction_code: str
    analytic_group_code: str
    mass_g: Decimal
    origin: str
    capture_id: int
    load_batch_id: int
    #: Р-7: ссылка на ВНЕШНЕЕ согласование; 031/П.3 — опционально: пустая строка
    #: валидна (хранение — пустой строкой: колонка NOT NULL, NULL-семантики нет).
    external_ref: str

    @property
    def full_key(self) -> tuple[date, date, str, str]:
        """Полный ключ: кортеж + вторая ось (различает перенос и корректировку)."""
        return (self.period, self.request_period, self.direction_code, self.analytic_group_code)


@dataclass(frozen=True, slots=True)
class DeclaredBody:
    """Тело правки после валидации."""

    client_ref: str
    rows: tuple[DeclaredRowIn, ...]
    reverts_batch_id: int | None = None
    #: 032/П.1: метка формирования — пара (базис, слепок) контекста ЭКРАНА в
    #: момент записи. Опциональна (NULL у пачек до 032), но только ПАРОЙ:
    #: полуметка (одна ссылка без другой) — дефект формы, 422. Строки несут свои
    #: ссылки Р-3 и от метки не зависят: экранная пачка шлёт те же значения, что
    #: строкам, но контракт допускает и расхождение (метка — контекст сессии).
    basis_batch_id: int | None = None
    capture_id: int | None = None


@dataclass(frozen=True, slots=True)
class DeclaredAccepted:
    """Исход приёма: новая версия либо идемпотентный повтор существующей."""

    batch_id: int
    created: bool
    row_count: int
    loaded_at: str
    loaded_by: str
    client_ref: str


def _reject(message: str) -> DeclaredRejectedError:
    return DeclaredRejectedError(message)


def _parse_month(value: Any, field_name: str) -> date:
    """Период: ISO-дата, ПЕРВЫЙ день месяца (месячная сетка планирования)."""
    if not isinstance(value, str) or not value:
        raise _reject(f"{field_name}: ожидается ISO-дата («2026-12-01»), получено {shortened(str(value))!r}")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise _reject(f"{field_name}: не ISO-дата: {shortened(value)!r}") from None
    if parsed.day != 1:
        raise _reject(f"{field_name}: ожидается первый день месяца, получено {value!r}")
    return parsed


def _parse_mass(value: Any) -> Decimal:
    """Масса: не точнее 3 знаков, целых разрядов — по модулю (контракт мер NUMERIC(18,3)).

    Знак НЕ проверяется здесь: правило знака — на уровне строки (030/П.2 →
    033/П.6): корректировка (`period == request_period`) — любой знак, 0 =
    отмена (аддитивная дельта ЕщеЗаяв); перенос — ЗНАКОВАЯ величина (минус =
    обратный перенос X+1 → X), 0 запрещён; корректировка — единственное место,
    где 0 валиден.
    """
    if isinstance(value, bool) or not isinstance(value, str | int | float | Decimal):
        raise _reject(f"mass_g: ожидается число-строкой с 3 знаками, получено {shortened(str(value))!r}")
    try:
        mass = Decimal(str(value))
    except InvalidOperation:
        raise _reject(f"mass_g: не число: {shortened(str(value))!r}") from None
    if not mass.is_finite():
        # NaN/Infinity проходят Decimal(), но не числа меры: NaN ломает сравнение
        # (< кидает InvalidOperation → 500), Infinity тихо проходит проверки
        # (гейт review, Круг 1, S1). Отказ обязан остаться 422.
        raise _reject(
            f"mass_g: ожидается конечное число, получено {shortened(str(value))!r}"
        )
    exponent = mass.as_tuple().exponent
    if isinstance(exponent, int) and -exponent > MASS_SCALE:
        raise _reject(f"mass_g: точность не выше {MASS_SCALE} знаков, получено {mass}")
    # SF-1 (класс S1): верхней границы не было — конечный Decimal с >15 целых разрядов
    # проходил валидацию и переполнял NUMERIC(18,3) на INSERT (DataError → 500).
    # Отказ валидации обязан быть 422, как у нижней границы и масштаба.
    integer_digits = mass.adjusted() + 1 if mass else 0
    if integer_digits > MASS_INTEGER_DIGITS:
        raise _reject(
            f"mass_g: масса не более {MASS_INTEGER_DIGITS} целых разрядов"
            f" (NUMERIC(18,3)), получено {mass}"
        )
    return mass


def _parse_id(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _reject(f"{field_name}: ожидается целочисленный идентификатор, получено {shortened(str(value))!r}")
    if value < ID_MIN:
        raise _reject(f"{field_name}: идентификатор с {ID_MIN}, получено {value}")
    return value


def _parse_text(value: Any, field_name: str, limit: int, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _reject(f"{field_name}: ожидается строка, получено {shortened(str(value))!r}")
    stripped = value.strip()
    if not stripped:
        # 031/П.3: external_ref опционален — пустая строка (после trim) ВАЛИДНА
        # (фронт с 030 шлёт "" при незаданном основании); остальные текстовые поля
        # непусты по контракту. Отсутствие поля (None) — отказ как раньше.
        if allow_empty:
            return ""
        raise _reject(f"{field_name}: пусто")
    if len(stripped) > limit:
        raise _reject(f"{field_name}: длиннее {limit} символов ({len(stripped)})")
    return stripped


def parse_declared_body(document: Any) -> DeclaredBody:
    """Разобрать и провалидировать тело правки целиком (data-model §5).

    Здесь — ФОРМА и ЗНАЧЕНИЯ полей; существование справочников и операндов, свежесть
    базиса — в `writer` (нужна БД). Дубли полного ключа в пачке — здесь: это дефект
    самой пачки, его видно без БД.
    """
    if not isinstance(document, dict):
        raise _reject(f"ожидался объект, получено {shortened(str(document))!r}")

    client_ref = _parse_text(document.get("client_ref"), "client_ref", CLIENT_REF_MAX)

    reverts_batch_id: int | None = None
    if document.get("reverts_batch_id") is not None:
        reverts_batch_id = _parse_id(document.get("reverts_batch_id"), "reverts_batch_id")

    # 032/П.1: метка формирования — пара (базис, слепок), обе или ни одной:
    # полуметка не имеет смысла (формирование = пара) и отвергается здесь,
    # существование ссылок проверит writer по БД (422 поимённо).
    basis_batch_id: int | None = None
    if document.get("basis_batch_id") is not None:
        basis_batch_id = _parse_id(document.get("basis_batch_id"), "basis_batch_id")
    capture_id: int | None = None
    if document.get("capture_id") is not None:
        capture_id = _parse_id(document.get("capture_id"), "capture_id")
    if (basis_batch_id is None) != (capture_id is None):
        raise _reject(
            "метка формирования — пара (basis_batch_id, capture_id):"
            " пришли обе ссылки или ни одной"
        )

    raw_rows = document.get("rows")
    if not isinstance(raw_rows, list):
        raise _reject(f"rows: ожидается массив, получено {shortened(str(raw_rows))!r}")
    if not raw_rows:
        raise _reject("rows: пустая пачка — версия без строк не несёт свидетельства")

    rows: list[DeclaredRowIn] = []
    seen_keys: dict[tuple[date, date, str, str], int] = {}
    for index, raw in enumerate(raw_rows, start=1):
        if not isinstance(raw, dict):
            raise _reject(f"rows[{index}]: ожидается объект, получено {shortened(str(raw))!r}")
        row = DeclaredRowIn(
            period=_parse_month(raw.get("period"), f"rows[{index}].period"),
            request_period=_parse_month(
                raw.get("request_period"), f"rows[{index}].request_period"
            ),
            direction_code=_parse_text(raw.get("direction_code"), f"rows[{index}].direction_code", 50),
            analytic_group_code=_parse_text(
                raw.get("analytic_group_code"), f"rows[{index}].analytic_group_code", 5
            ),
            mass_g=_parse_mass(raw.get("mass_g")),
            origin=_parse_text(raw.get("origin"), f"rows[{index}].origin", 10),
            capture_id=_parse_id(raw.get("capture_id"), f"rows[{index}].capture_id"),
            load_batch_id=_parse_id(raw.get("load_batch_id"), f"rows[{index}].load_batch_id"),
            external_ref=_parse_text(
                raw.get("external_ref"), f"rows[{index}].external_ref", EXTERNAL_REF_MAX,
                allow_empty=True,
            ),
        )
        if row.origin not in ORIGINS:
            raise _reject(
                f"rows[{index}].origin: допустимы {', '.join(ORIGINS)}, получено {row.origin!r}"
            )
        # Знак (030/П.2 → 033/П.6): корректировка (оси равны) — любой знак,
        # 0 = отмена (аддитивная дельта ЕщеЗаяв = ПП − ЗУ + КМ); перенос —
        # ЗНАКОВАЯ величина (минус = обратный перенос X+1 → X), 0 запрещён —
        # пустой итог не бывает, отмена живёт у корректировки.
        if row.period != row.request_period and row.mass_g == 0:
            raise _reject(
                f"rows[{index}].mass_g: перенос (period != request_period) — знаковая"
                f" масса (минус = обратный перенос), 0 запрещён, получено {row.mass_g}"
            )
        if row.full_key in seen_keys:
            first = seen_keys[row.full_key]
            raise _reject(
                f"rows[{index}]: дубль полного ключа (period, request_period, direction,"
                f" analytic_group) — уже строка {first} этой же пачки"
            )
        seen_keys[row.full_key] = index
        rows.append(row)

    return DeclaredBody(
        client_ref=client_ref,
        rows=tuple(rows),
        reverts_batch_id=reverts_batch_id,
        basis_batch_id=basis_batch_id,
        capture_id=capture_id,
    )
