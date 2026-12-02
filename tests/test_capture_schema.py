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
from app.capture.models import GRAIN_BALANCES, GRAIN_DETAIL, GRAIN_SALES, GRAIN_SUMMARY
from db.models import CaptureBatch, CaptureRow, LoadBatch
from tests.fixtures_capture import gzip_bytes, make_rows, rows_to_csv

SHARED_NOT_NULL = (
    "period",
    "source_code",
    "contract_type_d",
    "use_flag",
    "qty_pcs",
    "mass_g",
)

#: Колонки измерений, обязательные у `summary`/`detail` и NULL у `balances` (F17): измерений
#: нет на гранулярности (контракт владельца §4.4). Nullability снимает миграция 0011,
#: заполненность у прежних зерн держит расширенная ветвь CHECK-инварианта.
ANALYTIC_COLUMNS_NULLABLE = (
    "channel",
    "analytic_group_code",
    "analytic_group_name",
)

#: Колонки зерна `balances` (F17): nullable в таблице (строк других зерн они не касаются),
#: форма balances-строки — NULL/NOT NULL по CHECK.
BALANCES_COLUMNS = (
    "series_ref",
    "warehouse_ref",
    "warehouse_rest_ref",
    "wh_type",
    "wh_type_rest",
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
        "grain": "summary",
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
    """Одна форма строки на все гранулярности (решение clarify F8.1; F17 — три колонки
    измерений стали nullable: у `balances` их нет на гранулярности, а заполненность у
    `summary`/`detail` держит CHECK-инвариант, а не NOT NULL колонок)."""
    columns = CaptureRow.__table__.c
    for name in SHARED_NOT_NULL:
        assert not columns[name].nullable, f"{name} обязателен для всех гранулярностей"
    for name in DETAIL_NULLABLE:
        assert columns[name].nullable, f"{name} есть только у недельной гранулярности"
    for name in ANALYTIC_COLUMNS_NULLABLE:
        assert columns[name].nullable, f"{name} nullable с F17 (balances: измерения нет)"
    for name in BALANCES_COLUMNS:
        assert columns[name].nullable, f"{name} — колонка зерна balances, NULL у других зерн"


def test_grain_is_denormalized_into_rows_and_protected_by_composite_fk() -> None:
    """F8.3, вариант A: `grain` ТЕПЕРЬ дублируется в строке — но защищён от рассинхрона.

    Решение F8.1 «не дублировать» пересмотрено постановкой заказчика: до F8.3 соответствие
    строки гранулярности версии держалось ИСКЛЮЧИТЕЛЬНО формой транспорта одного клиента, а
    не самой БД. Копия легальна ровно потому, что рассинхрон с оригиналом невозможен по
    конструкции — составной внешний ключ ссылается на пару `(capture_id, grain)` родителя.
    """
    assert "grain" in CaptureRow.__table__.c
    assert not CaptureRow.__table__.c["grain"].nullable
    fk_columns = {
        tuple(col.name for col in constraint.columns): tuple(
            fk.column.name for fk in constraint.elements
        )
        for constraint in CaptureRow.__table__.foreign_key_constraints
    }
    assert fk_columns[("capture_id", "grain")] == ("capture_id", "grain")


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

    `grain` — свойство ВЕРСИИ (первоисточник), а чтение по контракту всегда ограничено одним
    `capture_id`. Значит выборка, в которой суточные и недельные строки лежали бы вперемешку,
    не может возникнуть в принципе. Копия `grain` в строке (F8.3) не создаёт второго
    источника истины — она может быть только тем же значением, что у родителя, по конструкции
    составного FK, а не порядком чтения.
    """
    assert "grain" in CaptureBatch.__table__.c
    assert "grain" in CaptureRow.__table__.c
    fk_columns = {
        tuple(col.name for col in constraint.columns): tuple(
            fk.column.name for fk in constraint.elements
        )
        for constraint in CaptureRow.__table__.foreign_key_constraints
    }
    assert set(fk_columns) == {("capture_id", "grain")}, (
        "одноколоночный FK на capture_id ЗАМЕНЁН составным (F8.3) — второго FK на "
        "capture_id остаться не должно, иначе он дублировал бы ту же гарантию впустую"
    )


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


def test_mass_fine_g_is_nullable_numeric_18_3() -> None:
    """F8.4: `mass_fine_g` симметрична `mass_g` по типу, но nullable — бэкфилла нет (ADR-0006)."""
    ddl = _mssql_ddl(CaptureRow.__table__)
    assert "mass_fine_g NUMERIC(18, 3)" in ddl
    assert CaptureRow.__table__.c["mass_fine_g"].nullable


def test_checksum_mass_fine_g_is_nullable_numeric_28_3_on_batch_and_purge_item() -> None:
    """F8.4: контрольная сумма — nullable на обеих таблицах, где она есть (версия и аудит)."""
    from db.models import CapturePurgeItem

    batch_ddl = _mssql_ddl(CaptureBatch.__table__)
    item_ddl = _mssql_ddl(CapturePurgeItem.__table__)
    assert "checksum_mass_fine_g NUMERIC(28, 3)" in batch_ddl
    assert "checksum_mass_fine_g NUMERIC(28, 3)" in item_ddl
    assert CaptureBatch.__table__.c["checksum_mass_fine_g"].nullable
    assert CapturePurgeItem.__table__.c["checksum_mass_fine_g"].nullable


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


# --- инвариант гранулярности: CHECK + составной FK (F8.3) -------------------------------


def _detail_ref_values() -> dict:
    """Все четыре ссылки заполнены — форма недельной строки (пустая ссылка — 16 нулей, не NULL)."""
    empty = bytes(16)
    return {
        "request_ref": empty,
        "plan_ref": empty,
        "cw_ref": empty,
        "nomenclature_ref": empty,
    }


def _balances_row_values(**overrides) -> dict:
    """Корректная форма строки `balances` (F17): измерений нет, ссылки заполнены.

    `wh_type_rest` опущен — NULL законен по построению источника («Пути» без получателя);
    `wh_type` может быть опущен тем же образом с F17.1 (ТЗ §13).
    """
    values = {
        "period": date(2026, 11, 12),
        "channel": None,
        "analytic_group_code": None,
        "analytic_group_name": None,
        "source_code": "Ост",
        "contract_type_d": False,
        "use_flag": True,
        "qty_pcs": Decimal("2.000"),
        "mass_g": Decimal("0.000"),
        "mass_fine_g": None,
        "request_ref": None,
        "request_name": None,
        "plan_ref": None,
        "plan_name": None,
        "cw_ref": None,
        "cw_name": None,
        "nomenclature_ref": bytes.fromhex("83e100155d04190f11ebbe2fd29746c5"),
        "plan_type_name": None,
        "series_ref": bytes.fromhex("83e100155d04190f11ebca0b50e4fa03"),
        "warehouse_ref": bytes.fromhex("98c83cecef5d465211f14619095e34d8"),
        "warehouse_rest_ref": bytes(16),
        "wh_type": "Оптовое подразделение",
    }
    values.update(overrides)
    return values


async def _seed_balances_version(db_sessionmaker) -> int:
    async with db_sessionmaker() as session:
        await session.execute(insert(CaptureBatch), _batch_values(grain=GRAIN_BALANCES))
        await session.commit()
        return await session.scalar(select(CaptureBatch.capture_id))


async def test_summary_row_with_filled_reference_is_rejected(db_sessionmaker) -> None:
    """REQ-2/FR-006: `summary`-строка с заполненной ссылкой отклоняется CHECK-ограничением.

    Пустая ссылка недельной строки (`0x00…00`) и «этого измерения нет» суточной строки —
    разные состояния; смешение их сделало бы фильтр по пустой ссылке неразличающим
    гранулярности (см. `f8-3-capture-nullability.review.md`, обновление 2026-08-25).
    """
    async with db_sessionmaker() as session:
        await session.execute(insert(CaptureBatch), _batch_values(grain="summary"))
        await session.commit()
        capture_id = await session.scalar(select(CaptureBatch.capture_id))
        with pytest.raises(IntegrityError):
            await session.execute(
                insert(CaptureRow),
                _row_values(capture_id, grain="summary", request_ref=bytes(16)),
            )
            await session.commit()


async def test_detail_row_with_empty_reference_is_rejected(db_sessionmaker) -> None:
    """REQ-2/FR-007: `detail`-строка с незаполненной ссылкой отклоняется CHECK-ограничением."""
    async with db_sessionmaker() as session:
        await session.execute(insert(CaptureBatch), _batch_values(grain="detail"))
        await session.commit()
        capture_id = await session.scalar(select(CaptureBatch.capture_id))
        values = _row_values(capture_id, grain="detail", **_detail_ref_values())
        values["plan_ref"] = None  # ровно одной незаполненной ссылки достаточно для отказа
        with pytest.raises(IntegrityError):
            await session.execute(insert(CaptureRow), values)
            await session.commit()


async def test_well_formed_rows_of_both_grains_are_accepted(db_sessionmaker) -> None:
    """Ограничение не сужает штатный контракт приёма — обе корректные формы проходят."""
    async with db_sessionmaker() as session:
        await session.execute(insert(CaptureBatch), _batch_values(grain="summary"))
        await session.execute(
            insert(CaptureBatch),
            _batch_values(grain="detail", as_of=datetime(2026, 8, 15, 9, 0, 42, 123456)),
        )
        await session.commit()
        summary_id, detail_id = (
            await session.scalars(select(CaptureBatch.capture_id).order_by(CaptureBatch.capture_id))
        ).all()
        await session.execute(insert(CaptureRow), _row_values(summary_id, grain="summary"))
        await session.execute(
            insert(CaptureRow),
            _row_values(detail_id, grain="detail", **_detail_ref_values()),
        )
        await session.commit()
        total = await session.scalar(select(func.count()).select_from(CaptureRow))
    assert total == 2


async def test_row_grain_diverging_from_its_version_is_rejected(db_sessionmaker) -> None:
    """Составной FK: копия `grain` не может разойтись с гранулярностью версии-родителя.

    Строка с `grain`, отсутствующим в паре `(capture_id, grain)` родителя, — строка-сирота
    для составного FK, даже если `capture_id` сам по себе существует.
    """
    async with db_sessionmaker() as session:
        await session.execute(insert(CaptureBatch), _batch_values(grain="summary"))
        await session.commit()
        capture_id = await session.scalar(select(CaptureBatch.capture_id))
        # Форма строки соответствует `detail` (CHECK её бы пропустил) — падение обязано быть
        # от составного FK, а не от CHECK, иначе тест не изолирует то, что проверяет.
        with pytest.raises(IntegrityError):
            await session.execute(
                insert(CaptureRow),
                _row_values(capture_id, grain="detail", **_detail_ref_values()),
            )
            await session.commit()


# --- инвариант формы balances (F17) ------------------------------------------------------


async def test_well_formed_balances_row_is_accepted(db_sessionmaker) -> None:
    """Штатная форма balances проходит: измерения NULL, ссылки и `wh_type` заполнены."""
    capture_id = await _seed_balances_version(db_sessionmaker)
    async with db_sessionmaker() as session:
        await session.execute(
            insert(CaptureRow),
            _row_values(capture_id, grain=GRAIN_BALANCES, **_balances_row_values()),
        )
        await session.commit()
        total = await session.scalar(select(func.count()).select_from(CaptureRow))
    assert total == 1


async def test_balances_row_with_filled_channel_is_rejected(db_sessionmaker) -> None:
    """`channel` у balances — NULL, а не сентинел: измерения нет на гранулярности (§4.4);
    заполненное значение — битое содержимое источника (§6.2 ТЗ), CHECK его отвергает."""
    capture_id = await _seed_balances_version(db_sessionmaker)
    async with db_sessionmaker() as session:
        with pytest.raises(IntegrityError):
            await session.execute(
                insert(CaptureRow),
                _row_values(
                    capture_id, grain=GRAIN_BALANCES, **_balances_row_values(channel="Розница")
                ),
            )
            await session.commit()


async def test_balances_row_with_filled_measure_is_rejected(db_sessionmaker) -> None:
    """Мера `mass_fine_g` на зерне не объявлена: НЕ-NULL — бито у источника (находка §7.3 ТЗ)."""
    capture_id = await _seed_balances_version(db_sessionmaker)
    async with db_sessionmaker() as session:
        with pytest.raises(IntegrityError):
            await session.execute(
                insert(CaptureRow),
                _row_values(
                    capture_id,
                    grain=GRAIN_BALANCES,
                    **_balances_row_values(mass_fine_g=Decimal("1.000")),
                ),
            )
            await session.commit()


async def test_balances_row_without_wh_type_is_accepted(db_sessionmaker) -> None:
    """F17.1 (ТЗ соседей §12/§13): `wh_type` у balances — NULL по построению источника,
    симметрично `wh_type_rest`; CHECK больше не требует NOT NULL. Прежний негатив
    (обязательность из рецензии §6.1) переквалифицирован — это контрактная правка §13,
    не ослабление инварианта."""
    capture_id = await _seed_balances_version(db_sessionmaker)
    async with db_sessionmaker() as session:
        await session.execute(
            insert(CaptureRow),
            _row_values(capture_id, grain=GRAIN_BALANCES, **_balances_row_values(wh_type=None)),
        )
        await session.commit()
        total = await session.scalar(select(func.count()).select_from(CaptureRow))
    assert total == 1


async def test_balances_row_with_null_reference_is_rejected(db_sessionmaker) -> None:
    """Ссылки зерна — NOT NULL: пустая ссылка это сентинел 16 нулей, а не NULL (§4.2.2).
    Симметрия с detail-ветвью, где тот же тест делает `_detail_row_with_empty_reference...`."""
    capture_id = await _seed_balances_version(db_sessionmaker)
    async with db_sessionmaker() as session:
        with pytest.raises(IntegrityError):
            await session.execute(
                insert(CaptureRow),
                _row_values(
                    capture_id, grain=GRAIN_BALANCES, **_balances_row_values(series_ref=None)
                ),
            )
            await session.commit()


async def test_balances_row_with_detail_fields_is_rejected(db_sessionmaker) -> None:
    """Detail-поля у balances — NULL: заполенные значения чужой гранулярности — битые."""
    capture_id = await _seed_balances_version(db_sessionmaker)
    async with db_sessionmaker() as session:
        with pytest.raises(IntegrityError):
            await session.execute(
                insert(CaptureRow),
                _row_values(
                    capture_id,
                    grain=GRAIN_BALANCES,
                    **_balances_row_values(request_ref=bytes(16), request_name="Заявка 1"),
                ),
            )
            await session.commit()


def test_balances_columns_types_on_mssql() -> None:
    """Три ссылки — `BINARY(16)` (не IMAGE), классификации — `NVARCHAR(30)` как `channel`."""
    ddl = _mssql_ddl(CaptureRow.__table__)
    for column in ("series_ref", "warehouse_ref", "warehouse_rest_ref"):
        assert f"{column} BINARY(16)" in ddl
    for column in ("wh_type", "wh_type_rest"):
        assert f"{column} NVARCHAR(30)" in ddl


# --- инвариант формы sales (F20) ---------------------------------------------------------


def _sales_row_values(**overrides) -> dict:
    """Корректная форма строки `sales`: собственные ссылки заполнены (сентинел
    `contractor_ref` — значение, K5), NULL-ветки источника — `dept_group`/`cost_rub`,
    detail- и balances-поля — NULL, `mass_fine_g` — NULL (wire-None)."""
    values = {
        "period": date(2026, 11, 1),
        "channel": None,
        "analytic_group_code": "00001",
        "analytic_group_name": "Бриллианты",
        "source_code": "Продажи",
        "contract_type_d": False,
        "use_flag": True,
        "qty_pcs": Decimal("-1.000"),
        "mass_g": Decimal("-3.810"),
        "mass_fine_g": None,
        "request_ref": None,
        "request_name": None,
        "plan_ref": None,
        "plan_name": None,
        "cw_ref": None,
        "cw_name": None,
        "nomenclature_ref": bytes.fromhex("b8c73cecef5d465311ef8fa6350e7332"),
        "plan_type_name": None,
        "series_ref": bytes.fromhex("b8b83cecef5d465311efb1573559c9b5"),
        "warehouse_ref": None,
        "warehouse_rest_ref": None,
        "wh_type": None,
        "wh_type_rest": None,
        "contractor_ref": bytes(16),
        "dept_group": None,
        "cost_rub": None,
    }
    values.update(overrides)
    return values


async def _seed_sales_version(db_sessionmaker) -> int:
    async with db_sessionmaker() as session:
        await session.execute(insert(CaptureBatch), _batch_values(grain=GRAIN_SALES))
        await session.commit()
        return await session.scalar(select(CaptureBatch.capture_id))


async def test_well_formed_sales_row_is_accepted(db_sessionmaker) -> None:
    """Штатная форма sales проходит: сентинел-контрагент (K5), NULL `dept_group`/`cost_rub`
    (K2/K3–K5), отрицательные меры (K1 — нетто), NULL wire-None `mass_fine_g`."""
    capture_id = await _seed_sales_version(db_sessionmaker)
    async with db_sessionmaker() as session:
        await session.execute(
            insert(CaptureRow), _row_values(capture_id, grain=GRAIN_SALES, **_sales_row_values())
        )
        # Ветка 1 с НЕ-пустыми channel/dept_group и рублём — тоже штатная форма
        await session.execute(
            insert(CaptureRow),
            _row_values(
                capture_id,
                row_no=2,
                grain=GRAIN_SALES,
                **_sales_row_values(
                    contractor_ref=bytes.fromhex("83e900155d04190f11ebd570f86c5a0b"),
                    channel="ОСП",
                    dept_group="Остатки ОСП",
                    cost_rub=Decimal("-54155.98"),
                ),
            ),
        )
        await session.commit()
        total = await session.scalar(select(func.count()).select_from(CaptureRow))
    assert total == 2


async def test_sales_row_with_null_contractor_ref_is_rejected(db_sessionmaker) -> None:
    """`contractor_ref` у sales — NOT NULL: пустой контрагент — сентинел 16 нулей (K5),
    а NULL означает «строка другого зерна» — то же правило, что у ссылок balances."""
    capture_id = await _seed_sales_version(db_sessionmaker)
    async with db_sessionmaker() as session:
        with pytest.raises(IntegrityError):
            await session.execute(
                insert(CaptureRow),
                _row_values(capture_id, grain=GRAIN_SALES, **_sales_row_values(contractor_ref=None)),
            )
            await session.commit()


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"request_ref": bytes(16), "request_name": "Заявка 1"}, id="detail_ref"),
        pytest.param({"plan_type_name": "Ручной запуск"}, id="plan_type"),
        pytest.param({"warehouse_ref": bytes(16)}, id="warehouse_ref"),
        pytest.param({"wh_type": "Оптовое подразделение"}, id="wh_type"),
        pytest.param({"mass_fine_g": Decimal("1.000")}, id="mass_fine_g_filled"),
    ],
)
async def test_sales_row_with_foreign_grain_fields_is_rejected(
    db_sessionmaker, overrides
) -> None:
    """Заполненные поля прочих зерён у sales-строки — битое содержимое: CHECK четвертой
    ветви требует их NULL (инвариант аддитивности, `mass_fine_g` — wire-None)."""
    capture_id = await _seed_sales_version(db_sessionmaker)
    async with db_sessionmaker() as session:
        with pytest.raises(IntegrityError):
            await session.execute(
                insert(CaptureRow),
                _row_values(capture_id, grain=GRAIN_SALES, **_sales_row_values(**overrides)),
            )
            await session.commit()


async def test_sales_row_without_own_references_is_rejected(db_sessionmaker) -> None:
    """Собственные ссылки зерна (`nomenclature_ref`/`series_ref`) — NOT NULL: сентинел
    вместо значения, не отсутствие (§4.2.2, симметрия balances)."""
    capture_id = await _seed_sales_version(db_sessionmaker)
    async with db_sessionmaker() as session:
        with pytest.raises(IntegrityError):
            await session.execute(
                insert(CaptureRow),
                _row_values(capture_id, grain=GRAIN_SALES, **_sales_row_values(series_ref=None)),
            )
            await session.commit()


@pytest.mark.parametrize(
    ("grain", "overrides"),
    [
        pytest.param("summary", {"contractor_ref": bytes(16)}, id="summary_contractor_ref"),
        pytest.param("detail", {"cost_rub": Decimal("1.00")}, id="detail_cost_rub"),
        pytest.param(
            GRAIN_BALANCES, {"dept_group": "СУ"}, id="balances_dept_group"
        ),
    ],
)
async def test_foreign_rows_carry_null_sales_columns_or_are_rejected(
    db_sessionmaker, grain, overrides
) -> None:
    """Инвариант аддитивности: у строк ЧУЖИХ зерён все три новые колонки — NULL; заполненная
    — CHECK отвергает (расширение ветвей прежних зерён, миграция 0017)."""
    async with db_sessionmaker() as session:
        await session.execute(insert(CaptureBatch), _batch_values(grain=grain))
        await session.commit()
        capture_id = await session.scalar(select(CaptureBatch.capture_id))
    if grain == GRAIN_BALANCES:
        values = _row_values(capture_id, grain=grain, **_balances_row_values())
    elif grain == "detail":
        values = _row_values(capture_id, grain=grain, **_detail_ref_values())
    else:
        values = _row_values(capture_id, grain=grain)
    values.update(overrides)
    async with db_sessionmaker() as session:
        with pytest.raises(IntegrityError):
            await session.execute(
                insert(CaptureRow), values
            )
            await session.commit()


def test_sales_columns_types_on_mssql() -> None:
    """Та же ловушка, что F17: `LargeBinary(16)` без варианта — IMAGE (длина теряется).
    `cost_rub` — NUMERIC(18,2) (шкала рубля), `dept_group` — NVARCHAR(30) как `channel`."""
    ddl = _mssql_ddl(CaptureRow.__table__)
    assert "contractor_ref BINARY(16)" in ddl
    assert "dept_group NVARCHAR(30)" in ddl
    assert "cost_rub NUMERIC(18, 2)" in ddl


def test_sales_checksum_column_type_on_mssql() -> None:
    """Σ`cost_rub` версии — NUMERIC(28,2): разрядность как у прочих контрольных сумм,
    шкала — меры. Подмена масштаба молча прошла бы и создание, и SQLite-тесты."""
    ddl = _mssql_ddl(CaptureBatch.__table__)
    assert "checksum_cost_rub NUMERIC(28, 2)" in ddl


# --- журнал удалений и признак очистки (F8.2) -------------------------------------------
# Те же грабли, что в F8.1: подмена типа создаётся БЕЗ ошибки и обнаруживается только на
# боевой БД. Для журнала это особенно неприятно — он и есть свидетельство удаления.


def test_rows_purged_marker_is_datetime2_on_mssql() -> None:
    assert "rows_purged_at DATETIME2" in _mssql_ddl(CaptureBatch.__table__)


def test_journal_keeps_as_of_with_microseconds_on_mssql() -> None:
    """Тип обязан совпадать с `capture_batch.as_of`.

    Иначе сохранённая характеристика удалённой версии отличалась бы от исходной
    округлением, и сверка «журнал против снимка до удаления» перестала бы сходиться —
    причём только на MS SQL и только для версий, чей `as_of` несёт микросекунды.
    """
    from db.models import CapturePurgeItem

    assert "as_of DATETIME2(6)" in _mssql_ddl(CapturePurgeItem.__table__)


def test_journal_checksums_keep_full_precision_on_mssql() -> None:
    from db.models import CapturePurgeItem

    ddl = _mssql_ddl(CapturePurgeItem.__table__)
    assert "checksum_qty_pcs NUMERIC(28, 3)" in ddl
    assert "checksum_mass_g NUMERIC(28, 3)" in ddl
    assert "fingerprint NVARCHAR(64)" in ddl


def test_journal_run_identifier_is_bigint_on_mssql() -> None:
    from db.models import CapturePurgeRun

    ddl = _mssql_ddl(CapturePurgeRun.__table__)
    assert "run_id BIGINT" in ddl
    assert "IDENTITY" in ddl


def test_journal_item_has_no_reference_to_capture_batch() -> None:
    """FR-012: аудит переживает удаление версии — значит FK на неё ставить нельзя.

    Дублирует проверку в `test_migration_0005_purge.py` намеренно: там проверяется схема,
    созданная МИГРАЦИЕЙ, здесь — объявленная МОДЕЛЯМИ. Разойтись им нельзя, но и «починить»
    одну из двух по отдельности не должно получиться незамеченным.
    """
    from db.models import CapturePurgeItem

    referred = {fk.column.table.name for fk in CapturePurgeItem.__table__.foreign_keys}
    assert referred == {"capture_purge_run"}


def test_journal_timestamps_use_sysdatetime_on_mssql() -> None:
    """Время в журнале удалений — `SYSDATETIME()`, а НЕ `CURRENT_TIMESTAMP`.

    Найдено ревью перед MR. `func.now()` на MS SQL компилируется в `CURRENT_TIMESTAMP` —
    тип `DATETIME` с округлением до 1/300 c (~3,3 мс). В колонку `DATETIME2` он запишется
    без ошибки, поэтому расхождение обнаруживается только на боевой БД. Хуже того,
    `finished_at` мог бы оказаться МЕНЬШЕ `started_at`, который ставит точный серверный
    дефолт, и длительность прогона получилась бы отрицательной.

    Проверяется компиляцией DML: на SQLite оба значения приходят из одного источника,
    поэтому прогон тестов эту подмену не поймал бы в принципе.
    """
    from sqlalchemy import update

    from db.models import CaptureBatch as _CaptureBatch
    from db.models import CapturePurgeRun, db_now

    # Оба места вызова, а не только хелпер: иначе откат одной строки в `purge.py` на
    # `func.now()` оставил бы тест зелёным (замечание ревью).
    for statement in (
        update(CapturePurgeRun).values(finished_at=db_now()),
        update(_CaptureBatch).values(rows_purged_at=db_now()),
    ):
        compiled = str(statement.compile(dialect=mssql.dialect()))
        assert "SYSDATETIME()" in compiled
        assert "CURRENT_TIMESTAMP" not in compiled


def test_run_started_at_is_a_server_default_not_an_application_value() -> None:
    """Время начала прогона ставит СУБД. Замечание ревью: прежний тест это не доказывал.

    `isinstance(started_at, datetime)` остался бы зелёным и если бы время начал ставить
    Python. Проверяем саму конструкцию колонки.
    """
    from db.models import CapturePurgeRun

    column = CapturePurgeRun.__table__.c.started_at
    assert column.server_default is not None, "время обязано приходить от СУБД"
    assert column.default is None, "значения на стороне приложения быть не должно"
