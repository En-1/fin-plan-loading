"""Размеры параметров для `fast_executemany` публикации захвата (039, FR-003).

Слой `pyodbc` автотестами не исполняется (MS SQL на станции нет), поэтому проверяется
ровно то, что можно проверить без СУБД: список `setinputsizes` строится по ТИПАМ КОЛОНОК
в порядке `?` выражения, а слушатель курсора вызывает его только на своём пути.

Почему это важно: без размеров pyodbc выводит длину строкового/бинарного параметра из
ПЕРВОЙ строки массива — `NULL` в ней даёт «String data, right truncation» на следующих
(бриф 037, В4). SQLAlchemy на этом пути размеры не ставит (research R-3).
"""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pyodbc
import pytest
from sqlalchemy import JSON, Column, MetaData, Table, create_engine, event, insert
from sqlalchemy.dialects import mssql
from sqlalchemy.pool import StaticPool

from app.capture.insert_sizes import (
    bind_capture_param_sizes,
    capture_input_sizes_listener,
    capture_param_sizes,
)
from db.models import CaptureBatch, CaptureRow

#: Число параметров INSERT `capture_row`: все колонки минус IDENTITY `capture_id`.
INSERT_PARAMS = len(CaptureRow.__table__.columns) - 1

# Компиляция INSERT без `capture_id` под диалектом mssql печатает предупреждение о
# первичном ключе без генератора: IDENTITY живёт в миграции, а не в модели. К предмету
# теста отношения не имеет.
pytestmark = pytest.mark.filterwarnings(
    "ignore:Column 'capture_row.capture_id':sqlalchemy.exc.SAWarning"
)


def _row() -> dict[str, Any]:
    """Строка со всеми 28 колонками INSERT. NULL — там, где ловушка pyodbc (В4)."""
    return {
        "analytic_group_code": "00001",
        "analytic_group_name": "Группа 1",
        "channel": None,
        "contract_type_d": False,
        "contractor_ref": None,
        "cost_rub": None,
        "cw_name": None,
        "cw_ref": None,
        "dept_group": None,
        "grain": "summary",
        "mass_fine_g": None,
        "mass_g": Decimal("2.500"),
        "nomenclature_ref": None,
        "period": date(2026, 8, 14),
        "plan_name": None,
        "plan_ref": None,
        "plan_type_name": None,
        "qty_pcs": Decimal("1.000"),
        "request_name": None,
        "request_ref": None,
        "row_no": 1,
        "series_ref": bytes(16),
        "source_code": "ФактПлан",
        "use_flag": True,
        "warehouse_ref": None,
        "warehouse_rest_ref": None,
        "wh_type": None,
        "wh_type_rest": None,
    }


def _compiled_capture_insert():
    """INSERT `capture_row` в той же форме, что собирает движок для executemany."""
    dialect = mssql.pyodbc.dialect()
    row = _row()
    compiled = insert(CaptureRow).values(**{k: row[k] for k in sorted(row)}).compile(
        dialect=dialect
    )
    return compiled, dialect


class _RecordingCursor:
    """Курсор, который помнит аргумент `setinputsizes` (как у pyodbc)."""

    def __init__(self) -> None:
        self.sizes: list[Any] | None = None

    def setinputsizes(self, sizes: list[Any]) -> None:
        self.sizes = sizes


class _BareCursor:
    """Курсор без `setinputsizes` — как у sqlite3: слушатель обязан быть no-op."""


def _context(compiled: Any, *, isinsert: bool = True) -> SimpleNamespace:
    """Какой `context` приходит в `before_cursor_execute`: `isinsert`, `compiled`, `dialect`."""
    dialect = getattr(compiled, "dialect", None) or mssql.pyodbc.dialect()
    return SimpleNamespace(isinsert=isinsert, compiled=compiled, dialect=dialect)


# --- (а) список размеров ---------------------------------------------------------------


def test_sizes_follow_compiled_params_and_column_types() -> None:
    """FR-003: по одному размеру на каждый `?`, порядок — `compiled.params.keys()`."""
    compiled, dialect = _compiled_capture_insert()

    sizes = capture_param_sizes(compiled, dialect)

    keys = list(compiled.params.keys())
    assert len(keys) == INSERT_PARAMS == 28
    # Один размер на каждый маркер параметра выражения (диалект pyodbc рендерит `?`,
    # в скомпилированной строке они ещё именованные).
    assert len(re.findall(r":\w+", compiled.string)) == INSERT_PARAMS
    assert len(sizes) == INSERT_PARAMS
    by_column = dict(zip(keys, sizes, strict=True))

    assert by_column["channel"] == (pyodbc.SQL_WVARCHAR, 30, 0)
    assert by_column["analytic_group_name"] == (pyodbc.SQL_WVARCHAR, 150, 0)
    assert by_column["grain"] == (pyodbc.SQL_WVARCHAR, 10, 0)
    assert by_column["qty_pcs"] == (pyodbc.SQL_DECIMAL, 18, 3)
    assert by_column["cost_rub"] == (pyodbc.SQL_DECIMAL, 18, 2)
    assert by_column["series_ref"] == (pyodbc.SQL_BINARY, 16, 0)
    assert by_column["period"] == pyodbc.SQL_TYPE_DATE
    assert by_column["use_flag"] == pyodbc.SQL_BIT
    assert by_column["row_no"] == pyodbc.SQL_INTEGER
    # Размер — из типа колонки, не из значения первой строки: NULL не влияет.
    assert by_column["contractor_ref"] == (pyodbc.SQL_BINARY, 16, 0)


def test_unknown_type_is_refused_by_name() -> None:
    """Неизвестный тип — TypeError с именем типа, а не молчаливый «подходящий» размер."""
    dialect = mssql.pyodbc.dialect()
    probe = Table("probe", MetaData(), Column("payload", JSON()))
    compiled = insert(probe).values(payload="{}").compile(dialect=dialect)

    with pytest.raises(TypeError, match="JSON"):
        capture_param_sizes(compiled, dialect)


def test_string_without_length_is_refused() -> None:
    """NVARCHAR(max) не имеет размера колонки — угадывать его нельзя."""
    dialect = mssql.pyodbc.dialect()
    probe = Table("probe", MetaData(), Column("note", mssql.NVARCHAR(None)))
    compiled = insert(probe).values(note="x").compile(dialect=dialect)

    with pytest.raises(TypeError, match="NVARCHAR"):
        capture_param_sizes(compiled, dialect)


# --- (б) слушатель курсора ---------------------------------------------------------------


def test_listener_sets_sizes_on_capture_row_executemany() -> None:
    compiled, dialect = _compiled_capture_insert()
    cursor = _RecordingCursor()

    capture_input_sizes_listener(None, cursor, str(compiled), None, _context(compiled), True)

    assert cursor.sizes is not None
    assert cursor.sizes == capture_param_sizes(compiled, dialect)
    assert len(cursor.sizes) == INSERT_PARAMS


def test_listener_sizes_the_statement_the_engine_really_builds() -> None:
    """Движок компилирует executemany-вставку по отсортированным ключам строк (`engine/base.py`).

    Именно в этой форме приходит `context.compiled`: без `values()`, с `column_keys` и
    `for_executemany=True`. Таблица в выражении — аннотированная копия `capture_row`, поэтому
    слушатель обязан сравнивать её по равенству, а не по `is`.
    """
    dialect = mssql.pyodbc.dialect()
    keys = sorted(_row())
    compiled = insert(CaptureRow).compile(dialect=dialect, column_keys=keys, for_executemany=True)
    # Состав ключей — отсортированные ключи строк; порядок маркеров — порядок колонок таблицы.
    assert set(compiled.params) == set(keys)
    assert list(compiled.params) == [c.key for c in CaptureRow.__table__.columns if c.key in keys]
    assert getattr(compiled.statement, "table", None) is not CaptureRow.__table__
    cursor = _RecordingCursor()

    capture_input_sizes_listener(None, cursor, compiled.string, None, _context(compiled), True)

    assert cursor.sizes is not None
    assert len(cursor.sizes) == INSERT_PARAMS
    by_column = dict(zip(compiled.params, cursor.sizes, strict=True))
    assert by_column["channel"] == (pyodbc.SQL_WVARCHAR, 30, 0)
    assert by_column["series_ref"] == (pyodbc.SQL_BINARY, 16, 0)


def test_listener_is_silent_for_single_execute() -> None:
    compiled, _ = _compiled_capture_insert()
    cursor = _RecordingCursor()

    capture_input_sizes_listener(None, cursor, str(compiled), None, _context(compiled), False)

    assert cursor.sizes is None


def test_listener_is_silent_for_another_table() -> None:
    dialect = mssql.pyodbc.dialect()
    compiled = insert(CaptureBatch).values(grain="summary").compile(dialect=dialect)
    cursor = _RecordingCursor()

    capture_input_sizes_listener(None, cursor, str(compiled), None, _context(compiled), True)

    assert cursor.sizes is None


def test_listener_is_silent_without_compiled_or_cursor_support() -> None:
    compiled, _ = _compiled_capture_insert()
    # exec_driver_sql: context.compiled is None; не-INSERT: isinsert=False; sqlite3-курсор.
    capture_input_sizes_listener(None, _BareCursor(), "SELECT 1", None, _context(None), False)
    capture_input_sizes_listener(None, _RecordingCursor(), str(compiled), None, _context(compiled, isinsert=False), True)
    capture_input_sizes_listener(None, _BareCursor(), str(compiled), None, _context(compiled), True)


def test_bind_registers_listener_on_engine() -> None:
    """`bind_capture_param_sizes` регистрирует именно этот обработчик на движке."""
    engine = create_engine("sqlite://", poolclass=StaticPool)

    bind_capture_param_sizes(engine)

    assert event.contains(engine, "before_cursor_execute", capture_input_sizes_listener)
    engine.dispose()
