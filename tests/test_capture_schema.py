"""Схема регистра выборки (F8.1) — ключи, ограничения и ТИПЫ на реальном диалекте.

Три разных вопроса, и их полезно не смешивать:

1. **Поведение ограничений** — проверяется исполнением на SQLite: `UNIQUE(as_of, grain)`
   реально отвергает вторую версию, FK реально не пускает строку-сироту.
2. **Отсутствие FK на справочник** — проверяется по метаданным: это СОЗНАТЕЛЬНОЕ решение
   (FR-005), и добавить связь «для строгости» позже было бы регрессией, а не улучшением.
3. **Типы на MS SQL** — проверяются компиляцией DDL под mssql-диалект, потому что SQLite
   их не воспроизводит вовсе. Два из них — ловушки, на которые легко наступить молча:
   `UnicodeText` компилируется в устаревший `NTEXT`, а `LargeBinary(16)` — в `IMAGE`
   (длина при этом теряется). И то и другое прошло бы и создание таблицы, и все тесты.
"""
from __future__ import annotations

import io
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import func, insert, inspect, select
from sqlalchemy.dialects import mssql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.schema import CreateTable

from app.capture.csv_reader import CaptureRowReader
from app.capture.models import GRAIN_DETAIL, GRAIN_SUMMARY
from db.models import CaptureBatch, CaptureRow, LoadBatch
from tests.fixtures_capture import gzip_bytes, make_rows, rows_to_csv

SHARED_NOT_NULL = (
    "period",
    "channel",
    "analytic_group_code",
    "analytic_group_name",
    "source_code",
    "contract_type_d",
    "use_flag",
    "qty_pcs",
    "mass_g",
)

DETAIL_NULLABLE = (
    "request_ref",
    "request_name",
    "plan_ref",
    "plan_name",
    "cw_ref",
    "cw_name",
    "nomenclature_ref",
    "plan_type_name",
)


def _batch_values(**overrides) -> dict:
    values = {
        "as_of": datetime(2026, 8, 14, 9, 0, 42, 123456),
        "grain": "summary",
        "fingerprint": "a" * 64,
        "row_count": 1,
        "checksum_qty_pcs": Decimal("1.000"),
        "checksum_mass_g": Decimal("10.500"),
        "status": "accepted",
        "loaded_by": "job@karatov.co",
    }
    values.update(overrides)
    return values


def _row_values(capture_id: int, row_no: int = 1, **overrides) -> dict:
    values = {
        "capture_id": capture_id,
        "row_no": row_no,
        "period": date(2026, 9, 1),
        "channel": "Розница",
        "analytic_group_code": "00001",
        "analytic_group_name": "Бриллианты",
        "source_code": "ФактПлан",
        "contract_type_d": False,
        "use_flag": True,
        "qty_pcs": Decimal("1.000"),
        "mass_g": Decimal("10.500"),
    }
    values.update(overrides)
    return values


# --- метаданные -------------------------------------------------------------


def test_capture_tables_are_a_separate_contour() -> None:
    """Разделение контуров (конституция v1.2.0, принцип I) — префикс `capture_`."""
    assert CaptureBatch.__tablename__ == "capture_batch"
    assert CaptureRow.__tablename__ == "capture_row"


def test_capture_row_primary_key_is_version_and_order() -> None:
    """Кластерный ключ (capture_id, row_no): локальность чтения + порядок строк."""
    assert [c.name for c in CaptureRow.__table__.primary_key.columns] == [
        "capture_id",
        "row_no",
    ]


def test_capture_batch_has_unique_on_as_of_and_grain() -> None:
    """Ключ идемпотентности — пара, а не тройка с отпечатком (research.md R-4)."""
    uniques = {
        tuple(c.name for c in constraint.columns)
        for constraint in CaptureBatch.__table__.constraints
        if constraint.__class__.__name__ == "UniqueConstraint"
    }
    assert ("as_of", "grain") in uniques


def test_capture_row_has_covering_index_for_source_filter() -> None:
    indexes = {ix.name: [c.name for c in ix.columns] for ix in CaptureRow.__table__.indexes}
    assert indexes["ix_capture_row_source"] == ["capture_id", "source_code", "row_no"]


def test_capture_batch_has_index_for_latest_of_grain() -> None:
    indexes = {ix.name: [c.name for c in ix.columns] for ix in CaptureBatch.__table__.indexes}
    assert indexes["ix_capture_batch_grain_as_of"] == ["grain", "as_of"]


def test_capture_row_has_no_foreign_key_to_analytic_group_mirror() -> None:
    """FR-005: связь неизменяемого факта с изменяемым справочником запрещена намеренно.

    Переименование группы или пометка её удалённой задним числом обесценили бы старые
    захваты — это разрушило бы саму цель регистра (воспроизводимость прогонов).
    """
    referred = {fk.column.table.name for fk in CaptureRow.__table__.foreign_keys}
    assert referred == {"capture_batch"}
    assert "dict_analytic_group" not in referred


def test_shared_columns_are_mandatory_and_detail_columns_are_not() -> None:
    """Одна форма строки на обе гранулярности (решение clarify)."""
    columns = CaptureRow.__table__.c
    for name in SHARED_NOT_NULL:
        assert not columns[name].nullable, f"{name} обязателен для обеих гранулярностей"
    for name in DETAIL_NULLABLE:
        assert columns[name].nullable, f"{name} есть только у недельной гранулярности"


def test_grain_is_not_duplicated_into_rows() -> None:
    """`grain` определяется версией; 150 тыс. копий дали бы лишь возможность рассинхрона."""
    assert "grain" not in CaptureRow.__table__.c


def test_summary_rows_have_reference_columns_absent_not_empty() -> None:
    """Пустое значение и пустая ссылка — два РАЗНЫХ смысла, и их нельзя смешивать.

    Отсутствие значения означает «этого измерения нет на суточной гранулярности».
    Пустая ссылка недельной строки — `0x00…00` (конвенция 1С), и она означает «измерение
    есть, значение пустое». Требование редакции 3 ТЗ; у нас оно держится разбором, а не
    `CHECK`-ограничением — см. `data-model.md` §2.3.
    """
    reader = CaptureRowReader(
        io.BytesIO(gzip_bytes(rows_to_csv(make_rows(3, GRAIN_SUMMARY), GRAIN_SUMMARY))),
        GRAIN_SUMMARY,
    )
    rows = [row for chunk in reader.chunks() for row in chunk]

    assert rows
    for row in rows:
        for column in DETAIL_NULLABLE:
            assert row[column] is None, f"{column} у суточной строки обязан отсутствовать"


def test_detail_rows_never_carry_absent_references() -> None:
    """У недельной строки ссылка всегда есть: пустая — 16 нулевых байт, но не отсутствие."""
    reader = CaptureRowReader(
        io.BytesIO(gzip_bytes(rows_to_csv(make_rows(9, GRAIN_DETAIL), GRAIN_DETAIL))),
        GRAIN_DETAIL,
    )
    rows = [row for chunk in reader.chunks() for row in chunk]

    empty_refs = 0
    for row in rows:
        for column in ("request_ref", "plan_ref", "cw_ref", "nomenclature_ref"):
            assert row[column] is not None, f"{column} недельной строки не может отсутствовать"
            assert len(row[column]) == 16
            empty_refs += row[column] == b"\x00" * 16
    assert empty_refs, "фикстура обязана содержать хотя бы одну пустую ссылку"


def test_two_grains_never_share_a_version() -> None:
    """Почему смешение гранулярностей у нас невозможно структурно.

    `grain` — свойство ВЕРСИИ, а чтение по контракту всегда ограничено одним `capture_id`.
    Значит выборка, в которой суточные и недельные строки лежали бы вперемешку, не может
    возникнуть в принципе — и опасность «фильтр по `0x00…00` молча смешает гранулярности»,
    ради которой ТЗ предлагает `CHECK`, к этой схеме не относится.
    """
    assert "grain" in CaptureBatch.__table__.c
    assert "grain" not in CaptureRow.__table__.c
    assert [fk.column.name for fk in CaptureRow.__table__.c["capture_id"].foreign_keys] == [
        "capture_id"
    ]


def test_load_batch_gained_two_optional_fields_only() -> None:
    """MINOR к контракту регистра плана: добавление полей, ничего существующего не тронуто."""
    columns = LoadBatch.__table__.c
    assert columns["capture_id"].nullable
    assert columns["mapping_version"].nullable
    assert {fk.column.table.name for fk in columns["capture_id"].foreign_keys} == {
        "capture_batch"
    }
    # Существующие поля выходного контура — с прежней обязательностью.
    for name in ("loaded_by", "source_file", "param_year", "param_plan_kind", "row_count"):
        assert not columns[name].nullable


# --- типы на реальном диалекте ---------------------------------------------


def _mssql_ddl(table) -> str:
    return str(CreateTable(table).compile(dialect=mssql.dialect()))


def test_as_of_keeps_microseconds_on_mssql() -> None:
    """`as_of` — идентичность версии; секундной точности не хватает (09:00:42.123456)."""
    assert "as_of DATETIME2(6)" in _mssql_ddl(CaptureBatch.__table__)


def test_documents_are_nvarchar_max_not_legacy_ntext() -> None:
    """Регрессия: `UnicodeText` дал бы NTEXT — устаревший тип, который нельзя сравнивать."""
    ddl = _mssql_ddl(CaptureBatch.__table__)
    assert "unknown_group_codes NVARCHAR(max)" in ddl
    assert "source_diagnostics NVARCHAR(max)" in ddl
    assert "NTEXT" not in ddl


def test_reference_columns_are_binary_16_not_legacy_image() -> None:
    """Регрессия: `LargeBinary(16)` дал бы IMAGE, и длина 16 молча потерялась бы."""
    ddl = _mssql_ddl(CaptureRow.__table__)
    for column in ("request_ref", "plan_ref", "cw_ref", "nomenclature_ref"):
        assert f"{column} BINARY(16)" in ddl
    assert "IMAGE" not in ddl


def test_measures_keep_three_decimal_places() -> None:
    """Вход из 1С — 3 знака (у выхода 2); точность мер входа задана контрактом §4.1."""
    ddl = _mssql_ddl(CaptureRow.__table__)
    assert "qty_pcs NUMERIC(18, 3)" in ddl
    assert "mass_g NUMERIC(18, 3)" in ddl


def test_checksums_have_headroom_for_150k_summands() -> None:
    assert "checksum_qty_pcs NUMERIC(28, 3)" in _mssql_ddl(CaptureBatch.__table__)


# --- поведение ограничений --------------------------------------------------


async def test_tables_are_created_by_metadata(db_sessionmaker) -> None:
    async with db_sessionmaker() as session:
        connection = await session.connection()
        names = await connection.run_sync(lambda c: inspect(c).get_table_names())
    assert {"capture_batch", "capture_row"} <= set(names)


async def test_second_version_on_same_moment_and_grain_is_rejected(db_sessionmaker) -> None:
    """Несущая гарантия идемпотентности — на уровне СУБД, а не порядка операций в коде."""
    async with db_sessionmaker() as session:
        await session.execute(insert(CaptureBatch), _batch_values())
        await session.commit()

    async with db_sessionmaker() as session:
        with pytest.raises(IntegrityError):
            # Другое содержимое (другой отпечаток) на тот же момент и гранулярность.
            await session.execute(insert(CaptureBatch), _batch_values(fingerprint="b" * 64))
            await session.commit()


async def test_same_moment_with_other_grain_is_allowed(db_sessionmaker) -> None:
    """Суточная и недельная версии на один момент — законно и не должно конфликтовать."""
    async with db_sessionmaker() as session:
        await session.execute(insert(CaptureBatch), _batch_values())
        await session.execute(insert(CaptureBatch), _batch_values(grain="detail"))
        await session.commit()
        total = await session.scalar(select(func.count()).select_from(CaptureBatch))
    assert total == 2


async def test_same_fingerprint_on_another_moment_is_allowed(db_sessionmaker) -> None:
    """Отпечаток НЕ уникален глобально: BI могла не измениться за сутки."""
    async with db_sessionmaker() as session:
        await session.execute(insert(CaptureBatch), _batch_values())
        await session.execute(
            insert(CaptureBatch),
            _batch_values(as_of=datetime(2026, 8, 15, 9, 0, 42, 123456)),
        )
        await session.commit()


async def test_row_cannot_reference_missing_version(db_sessionmaker) -> None:
    """Строк-сирот не бывает (в тестах включён PRAGMA foreign_keys=ON)."""
    async with db_sessionmaker() as session:
        with pytest.raises(IntegrityError):
            await session.execute(insert(CaptureRow), _row_values(capture_id=999))
            await session.commit()


async def test_row_with_unknown_analytic_group_is_accepted(db_sessionmaker) -> None:
    """FR-016: неизвестный код группы принимается — отказ означал бы «зеркало устарело»."""
    async with db_sessionmaker() as session:
        await session.execute(insert(CaptureBatch), _batch_values())
        await session.commit()
        capture_id = await session.scalar(select(CaptureBatch.capture_id))
        await session.execute(
            insert(CaptureRow),
            _row_values(capture_id, analytic_group_code="99999", analytic_group_name="Новая"),
        )
        await session.commit()
        stored = await session.scalar(select(CaptureRow.analytic_group_code))
    assert stored == "99999"


async def test_row_numbers_are_unique_within_version(db_sessionmaker) -> None:
    async with db_sessionmaker() as session:
        await session.execute(insert(CaptureBatch), _batch_values())
        await session.commit()
        capture_id = await session.scalar(select(CaptureBatch.capture_id))
        await session.execute(insert(CaptureRow), _row_values(capture_id, row_no=1))
        await session.commit()
        with pytest.raises(IntegrityError):
            await session.execute(insert(CaptureRow), _row_values(capture_id, row_no=1))
            await session.commit()
