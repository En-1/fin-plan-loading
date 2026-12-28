"""Размеры параметров для `fast_executemany` публикации захвата (F21, FR-003).

Зачем этот модуль существует. На синхронном движке `mssql+pyodbc` с `fast_executemany=True`
порция строк уходит ОДНИМ `cursor.executemany` — и именно на этом пути SQLAlchemy НЕ вызывает
`cursor.setinputsizes()`: в документации диалекта — «setinputsizes() is used for all statement
executions, except for cursor.executemany() calls when fast_executemany=True». Без размеров pyodbc
выводит длину строкового и бинарного параметра из ПЕРВОЙ строки массива. Если в ней `NULL`
или короткая строка, следующие строки обрезаются с «String data, right truncation» (бриф 037,
В4) — и это не дефект данных: `channel`, `contractor_ref` и др. nullable по контракту.

Что делает. Слушатель `before_cursor_execute` (привязывается к движку захвата только на
положении `fast_executemany`, `db.session.get_capture_engine`) на каждом `executemany`-INSERT
в `capture_row` вызывает `cursor.setinputsizes(...)` списком, построенным по ТИПАМ КОЛОНОК в
порядке `?` выражения. Длины, точность и масштаб — из метаданных таблицы, не из значений:
корректные данные длиннее колонки не бывают (ридер проверяет длины строк, `csv_reader.py`).
Порядок `?` — `compiled.params.keys()`: движок компилирует executemany-вставку по
отсортированным ключам параметров (`engine/base.py`, `keys = sorted(distilled_parameters[0])`),
и `positiontup` следует тому же порядку. Курсоры без `setinputsizes` (SQLite в тестах) и
выражения не-`capture_row` пропускаются — там слушатель no-op.

Чего здесь нет. Патчей SQLAlchemy и обёртки курсора нет (запрещено брифом): размеры ставятся
публичным событием, а не подменой внутренностей. Таблица типов — research R-3; тип вне таблицы
или без размера — `TypeError`, а не «подходящий по адресу» размер. Слой `pyodbc` автотестами
не исполняется (MS SQL на станции нет) — доказательство на бою.
"""
from __future__ import annotations

from typing import Any

import pyodbc
from sqlalchemy import BINARY, VARBINARY, LargeBinary, event
from sqlalchemy.engine import Dialect, Engine
from sqlalchemy.sql import sqltypes
from sqlalchemy.sql.compiler import SQLCompiler
from sqlalchemy.sql.type_api import TypeEngine

from db.models import CaptureRow

#: Один элемент `setinputsizes`: тип ODBC; для строк и binary — `(тип, длина, 0)`,
#: для DECIMAL — `(тип, точность, масштаб)`.
InputSize = int | tuple[int, int, int]

#: Бинарные типы, которые приходят в `dialect_impl` под mssql (`BINARY(16)` из варианта
#: `_ref_type()`) и под SQLite (`LargeBinary`). Их общий базовый класс приватен, поэтому
#: перечислены публичные.
_BINARY_TYPES = (LargeBinary, BINARY, VARBINARY)

_CAPTURE_TABLE = CaptureRow.__table__


def _column_size(impl: TypeEngine[Any]) -> InputSize:
    """Диалектная реализация типа колонки → размер для pyodbc. Таблица — research R-3.

    Порядок проверок принципиален: `Boolean`/`Numeric`/`Date` — до `Integer`, чтобы BIT,
    DECIMAL и DATE не попали в «целое», а `BigInteger` — до `Integer`, иначе BIGINT получил
    бы размер INT и тихо обрезался. Всё, чего в таблице нет, — `TypeError` с именем типа.
    """
    if isinstance(impl, sqltypes.Boolean):
        return pyodbc.SQL_BIT
    if isinstance(impl, sqltypes.Numeric):
        if impl.precision is None or impl.scale is None:
            raise TypeError(
                f"DECIMAL без точности или масштаба — размер не выводится: {type(impl).__name__}"
            )
        return (pyodbc.SQL_DECIMAL, impl.precision, impl.scale)
    if isinstance(impl, sqltypes.Date):
        return pyodbc.SQL_TYPE_DATE
    if isinstance(impl, _BINARY_TYPES):
        if impl.length is None:
            raise TypeError(f"Бинарный тип без длины — размер не выводится: {type(impl).__name__}")
        return (pyodbc.SQL_BINARY, impl.length, 0)
    if isinstance(impl, sqltypes.String):
        if impl.length is None:
            raise TypeError(
                f"Строка без длины (NVARCHAR(max)?) — размер не выводится: {type(impl).__name__}"
            )
        return (pyodbc.SQL_WVARCHAR, impl.length, 0)
    if isinstance(impl, sqltypes.BigInteger):
        return pyodbc.SQL_BIGINT
    if isinstance(impl, sqltypes.Integer):
        return pyodbc.SQL_INTEGER
    raise TypeError(f"Тип колонки вне таблицы размеров setinputsizes: {type(impl).__name__}")


def capture_param_sizes(compiled: SQLCompiler, dialect: Dialect) -> list[InputSize]:
    """Размеры параметров INSERT `capture_row` — по типам колонок, в порядке `?`.

    Порядок — `compiled.params.keys()`: движок компилирует executemany-вставку по
    отсортированным ключам словарей строк, а `compiled.binds[name].type` несёт тип колонки.
    Значения (в том числе `NULL` первой строки) не участвуют — в этом весь смысл.
    """
    return [
        _column_size(compiled.binds[name].type.dialect_impl(dialect)) for name in compiled.params
    ]


def capture_input_sizes_listener(
    conn: Any,
    cursor: Any,
    statement: str,
    parameters: Any,
    context: Any,
    executemany: bool,
) -> None:
    """`before_cursor_execute`: поставить размеры только на своём пути.

    Условия: `executemany`, INSERT, таблица выражения — `capture_row`, у курсора есть
    `setinputsizes`. Всё остальное — no-op: одиночные `execute` (там размеры ставит сам
    SQLAlchemy), вставки других таблиц, сырой SQL без `compiled`, курсоры SQLite.
    """
    if not executemany:
        return
    compiled = getattr(context, "compiled", None)
    if compiled is None or not context.isinsert:
        return
    # Сравнение по равенству, а не по `is`: ORM-`insert(CaptureRow)` несёт аннотированную
    # копию таблицы (`AnnotatedTable`), равную оригиналу по имени, схеме и метаданным.
    if getattr(compiled.statement, "table", None) != _CAPTURE_TABLE:
        return
    if not hasattr(cursor, "setinputsizes"):
        return
    cursor.setinputsizes(capture_param_sizes(compiled, context.dialect))


def bind_capture_param_sizes(engine: Engine) -> None:
    """Привязать слушатель размеров к синхронному движку захвата."""
    event.listen(engine, "before_cursor_execute", capture_input_sizes_listener, retval=False)
