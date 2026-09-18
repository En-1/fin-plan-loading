"""Миграция 0009 — гигиена схемы регистра выборки: сжатие + инвариант гранулярности (F8.3).

Проверяется на СУЩЕСТВУЮЩИХ ДАННЫХ, а не на пустой таблице (см. `specs/015-gigiena-shemy-zahvata/
research.md`): версии сеются на предыдущей ревизии (`0008`, где у `capture_row` ещё нет колонки
`grain`), затем накатывается `0009` — так же, как будет накатана на бою поверх боевых 185 091 строки.

SQLite вместо MS SQL — вынужденно (контейнеры недоступны). Она НЕ воспроизводит ни `DATA_COMPRESSION`,
ни `CHECK ... WITH CHECK` на уже лежащих данных как отдельное понятие (пересборка таблицы в
batch-режиме валидирует условие сама), ни прямой `ALTER COLUMN`/`DROP CONSTRAINT`. Постусловие
«сжатие включено» проверяется здесь ТЕКСТОМ реальной миграции (не собственноручно собранным DDL) и
юнит-тестами на `_assert_all_indexes_compressed` с фейковым mssql-bind — фактическое состояние на бою
проверяет `quickstart.md` read-only каналом после деплоя; поймано деплоем 2026-09-18 (MS SQL 10635,
`docs/pitfalls.md`), когда первая версия миграции прошла оба гейта, но не накатилась на бой.
"""
from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path
from types import ModuleType

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSIONS_DIR = REPO_ROOT / "migrations" / "versions"


def _load(filename: str) -> ModuleType:
    path = VERSIONS_DIR / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MIGRATION_0008 = _load("0008_mass_fine_measure.py")
MIGRATION_0009 = _load("0009_capture_hygiene.py")


def test_0009_follows_0008() -> None:
    assert MIGRATION_0009.down_revision == MIGRATION_0008.revision


# --- _reconcile: чистая функция, без БД -----------------------------------------------


def test_reconcile_accepts_matching_counts() -> None:
    MIGRATION_0009._reconcile(3, 3, what="тест")  # не должно бросить


def test_reconcile_rejects_mismatch() -> None:
    with pytest.raises(RuntimeError, match="ожидалось 3.*фактически обработано 2"):
        MIGRATION_0009._reconcile(3, 2, what="тест")


# --- фикстура: БД на ревизии 0008 с данными ---------------------------------------------


@pytest.fixture
def migrated_db(tmp_path, monkeypatch):
    db_path = tmp_path / "capture_hygiene_migration.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    yield config, engine
    engine.dispose()


def _insert_batch(
    connection, capture_id: int, grain: str, *, as_of: str, row_count: int
) -> None:
    connection.execute(
        text(
            "INSERT INTO capture_batch (capture_id, as_of, grain, fingerprint, row_count,"
            " checksum_qty_pcs, checksum_mass_g, status, loaded_at, loaded_by) VALUES"
            " (:capture_id, :as_of, :grain, :fingerprint, :row_count, :qty, :mass,"
            " 'accepted', :loaded_at, 'finplan-job@karatov.co')"
        ),
        {
            "capture_id": capture_id,
            "as_of": as_of,
            "grain": grain,
            "fingerprint": f"{capture_id:064x}",
            "row_count": row_count,
            "qty": str(row_count),
            "mass": str(row_count * 2.5),
            "loaded_at": as_of,
        },
    )


def _row_payload(capture_id: int, row_no: int, grain: str) -> dict:
    values = {
        "capture_id": capture_id,
        "row_no": row_no,
        "period": date(2026, 9, 1).isoformat(),
        "channel": "Розница",
        "analytic_group_code": "00001",
        "analytic_group_name": "Бриллианты",
        "source_code": "ФактПлан",
        "contract_type_d": 0,
        "use_flag": 1,
        "qty_pcs": "1.000",
        "mass_g": "2.500",
        "request_ref": None,
        "request_name": None,
        "plan_ref": None,
        "plan_name": None,
        "cw_ref": None,
        "cw_name": None,
        "nomenclature_ref": None,
        "plan_type_name": None,
    }
    if grain == "detail":
        empty = bytes(16)
        values.update(
            request_ref=empty,
            request_name="",
            plan_ref=empty,
            plan_name="",
            cw_ref=empty,
            cw_name="",
            nomenclature_ref=empty,
            plan_type_name="",
        )
    return values


def _insert_rows(connection, capture_id: int, grain: str, count: int) -> None:
    columns = list(_row_payload(capture_id, 1, grain))
    placeholders = ", ".join(f":{c}" for c in columns)
    stmt = text(
        f"INSERT INTO capture_row ({', '.join(columns)}) VALUES ({placeholders})"
    )
    connection.execute(
        stmt, [_row_payload(capture_id, row_no, grain) for row_no in range(1, count + 1)]
    )


def _seed_at_0008(engine, config) -> None:
    """Две версии на ревизии 0008 (до появления `grain` у `capture_row`)."""
    command.upgrade(config, MIGRATION_0008.revision)
    with engine.begin() as connection:
        _insert_batch(connection, 1, "summary", as_of="2026-08-19 08:57:38.000000", row_count=3)
        _insert_rows(connection, 1, "summary", 3)
        _insert_batch(connection, 2, "detail", as_of="2026-08-25 08:59:55.000000", row_count=6500)
        _insert_rows(connection, 2, "detail", 6500)  # больше CHUNK_ROWS (5000) — реально порционно


# --- US1: сжатие -------------------------------------------------------------------------


def test_compression_step_omits_online_for_capture_batch_but_keeps_it_for_capture_row() -> None:
    """Регрессия деплоя 2026-09-18 (MS SQL 10635): `ONLINE=ON` + LOB + бэкфилл-в-транзакции падает.

    `capture_batch.__table__` несёт `unknown_group_codes`/`source_diagnostics`
    (`nvarchar(MAX)`) — кластерный PK «содержит LOB» неявно, и `ONLINE` на нём в ОДНОЙ
    транзакции с предшествующим бэкфиллом отклоняется MS SQL. `capture_row` LOB не содержит —
    там `ONLINE` остаётся законным и осмысленным на 185 тыс.+ строках. Проверяем ТЕКСТ реальной
    миграции (не собственноручно собранный DDL — иначе тест ничего не доказывает о самом коде).
    """
    source = Path(MIGRATION_0009.__file__).read_text(encoding="utf-8")
    assert "ALTER INDEX ALL ON capture_batch REBUILD WITH (DATA_COMPRESSION = PAGE)" in source
    assert (
        "ALTER INDEX ALL ON capture_batch REBUILD WITH (DATA_COMPRESSION = PAGE, ONLINE = ON)"
        not in source
    ), "ONLINE=ON у capture_batch — та самая причина отказа деплоя 2026-09-18, не церемония"
    assert (
        "ALTER INDEX ALL ON capture_row REBUILD WITH (DATA_COMPRESSION = PAGE, ONLINE = ON)"
        in source
    ), "capture_row не содержит LOB — снимать ONLINE там не нужно и не следует"


def test_assert_all_indexes_compressed_is_noop_on_non_mssql() -> None:
    class _FakeDialect:
        name = "sqlite"

    class _FakeBind:
        dialect = _FakeDialect()

        def execute(self, *args, **kwargs):
            raise AssertionError("на не-mssql диалекте постусловие не должно ходить в БД вовсе")

    MIGRATION_0009._assert_all_indexes_compressed(_FakeBind())  # не должно упасть/обратиться к БД


def test_assert_all_indexes_compressed_passes_when_all_page() -> None:
    class _FakeDialect:
        name = "mssql"

    class _FakeResult:
        def all(self):
            return []

    class _FakeBind:
        dialect = _FakeDialect()

        def execute(self, *args, **kwargs):
            return _FakeResult()

    MIGRATION_0009._assert_all_indexes_compressed(_FakeBind())  # не должно упасть


def test_assert_all_indexes_compressed_fails_loudly_when_something_stayed_none() -> None:
    """Постусловие — страховка сверх причины отказа: явный отказ, а не тихий „почти успех“."""

    class _FakeDialect:
        name = "mssql"

    class _FakeResult:
        def all(self):
            return [("capture_batch", "uq_capture_batch_capture_id_grain", "NONE")]

    class _FakeBind:
        dialect = _FakeDialect()

        def execute(self, *args, **kwargs):
            return _FakeResult()

    with pytest.raises(RuntimeError, match="capture_batch.uq_capture_batch_capture_id_grain=NONE"):
        MIGRATION_0009._assert_all_indexes_compressed(_FakeBind())


def test_compression_step_is_skipped_on_non_mssql_dialects() -> None:
    """`_is_mssql` — единственная точка ветвления; на прочих диалектах шаг не должен исполняться."""

    class _FakeDialect:
        name = "sqlite"

    class _FakeBind:
        dialect = _FakeDialect()

    assert MIGRATION_0009._is_mssql(_FakeBind()) is False


def test_upgrade_does_not_fail_on_sqlite_by_attempting_index_rebuild(migrated_db) -> None:
    """Диалектный guard реально применяется: `upgrade()` на SQLite не пытается `ALTER INDEX`."""
    config, engine = migrated_db
    _seed_at_0008(engine, config)
    command.upgrade(config, MIGRATION_0009.revision)  # не должно упасть


def test_compression_step_runs_after_new_unique_index_is_created() -> None:
    """Регрессия `/speckit-review`: сжатие ОБЯЗАНО идти ПОСЛЕ `UNIQUE(capture_id, grain)`.

    На MS SQL `ADD CONSTRAINT ... UNIQUE` создаёт СОБСТВЕННЫЙ nonclustered-индекс, который не
    наследует сжатие уже выполненного `ALTER INDEX ALL` — если сжать раньше, новый индекс
    останется `NONE`, и SC-001 («100% индексов сжаты») будет нарушен именно этой же ревизией,
    а не какой-то будущей (см. докстринг модуля и `f8-3-capture-nullability.review.md`, З-9).
    Порядок в исходнике — единственный практический способ проверить это без живого MS SQL.
    """
    source = MIGRATION_0009.__file__ and Path(MIGRATION_0009.__file__).read_text(encoding="utf-8")
    unique_pos = source.index("create_unique_constraint")
    compression_pos = source.index(
        'ALTER INDEX ALL ON capture_batch REBUILD WITH (DATA_COMPRESSION = PAGE'
    )
    assert unique_pos < compression_pos, (
        "UNIQUE(capture_id, grain) должен создаваться РАНЬШЕ шага сжатия capture_batch"
    )


# --- US3: бэкфилл -------------------------------------------------------------------------


def test_backfill_fills_grain_for_every_existing_row(migrated_db) -> None:
    config, engine = migrated_db
    _seed_at_0008(engine, config)

    command.upgrade(config, MIGRATION_0009.revision)

    with engine.connect() as connection:
        mismatched = connection.execute(
            text(
                "SELECT COUNT(*) FROM capture_row cr JOIN capture_batch cb"
                " ON cb.capture_id = cr.capture_id WHERE cr.grain <> cb.grain"
            )
        ).scalar_one()
        unfilled = connection.execute(
            text("SELECT COUNT(*) FROM capture_row WHERE grain IS NULL")
        ).scalar_one()
        total = connection.execute(text("SELECT COUNT(*) FROM capture_row")).scalar_one()
    assert mismatched == 0
    assert unfilled == 0
    assert total == 3 + 6500


def test_backfill_does_not_touch_other_columns(migrated_db) -> None:
    config, engine = migrated_db
    _seed_at_0008(engine, config)
    with engine.connect() as connection:
        before = connection.execute(
            text(
                "SELECT capture_id, row_no, channel, analytic_group_code, qty_pcs, mass_g"
                " FROM capture_row ORDER BY capture_id, row_no"
            )
        ).all()

    command.upgrade(config, MIGRATION_0009.revision)

    with engine.connect() as connection:
        after = connection.execute(
            text(
                "SELECT capture_id, row_no, channel, analytic_group_code, qty_pcs, mass_g"
                " FROM capture_row ORDER BY capture_id, row_no"
            )
        ).all()
    assert before == after


def test_backfill_handles_version_with_no_rows(migrated_db) -> None:
    """Версия без строк не ломает бэкфилл (edge case из spec.md)."""
    config, engine = migrated_db
    command.upgrade(config, MIGRATION_0008.revision)
    with engine.begin() as connection:
        _insert_batch(connection, 1, "summary", as_of="2026-08-19 08:57:38.000000", row_count=0)

    command.upgrade(config, MIGRATION_0009.revision)  # не должно упасть

    with engine.connect() as connection:
        total = connection.execute(text("SELECT COUNT(*) FROM capture_row")).scalar_one()
    assert total == 0


# --- US2: NOT NULL, UNIQUE, составной FK, CHECK -------------------------------------------


def test_upgrade_leaves_schema_with_not_null_grain_and_new_constraints(migrated_db) -> None:
    config, engine = migrated_db
    _seed_at_0008(engine, config)
    command.upgrade(config, MIGRATION_0009.revision)

    inspector = inspect(engine)
    columns = {c["name"]: c for c in inspector.get_columns("capture_row")}
    assert "grain" in columns
    assert not columns["grain"]["nullable"]

    uniques = {
        u["name"]: u["column_names"] for u in inspector.get_unique_constraints("capture_batch")
    }
    assert uniques["uq_capture_batch_capture_id_grain"] == ["capture_id", "grain"]

    foreign_keys = {
        fk["name"]: (fk["referred_table"], tuple(fk["constrained_columns"]))
        for fk in inspector.get_foreign_keys("capture_row")
    }
    assert foreign_keys["fk_capture_row_batch_grain"] == (
        "capture_batch",
        ("capture_id", "grain"),
    )
    assert "fk_capture_row_batch" not in foreign_keys, (
        "одноколоночный FK обязан быть заменён составным, а не сосуществовать с ним"
    )


# --- полный цикл upgrade → downgrade → upgrade --------------------------------------------


def test_capture_hygiene_is_reversible(migrated_db) -> None:
    """upgrade → downgrade → upgrade на непустых таблицах, со сверкой числа строк на каждом шаге."""
    config, engine = migrated_db
    _seed_at_0008(engine, config)

    command.upgrade(config, MIGRATION_0009.revision)
    with engine.connect() as connection:
        after_upgrade = connection.execute(text("SELECT COUNT(*) FROM capture_row")).scalar_one()
    assert after_upgrade == 3 + 6500

    command.downgrade(config, MIGRATION_0008.revision)
    inspector = inspect(engine)
    assert "grain" not in {c["name"] for c in inspector.get_columns("capture_row")}
    with engine.connect() as connection:
        after_downgrade = connection.execute(
            text("SELECT COUNT(*) FROM capture_row")
        ).scalar_one()
    assert after_downgrade == 3 + 6500, "откат не должен терять строки — только колонку grain"

    command.upgrade(config, MIGRATION_0009.revision)
    inspector = inspect(engine)
    columns = {c["name"]: c for c in inspector.get_columns("capture_row")}
    assert "grain" in columns
    assert not columns["grain"]["nullable"]
    with engine.connect() as connection:
        after_reupgrade = connection.execute(
            text("SELECT COUNT(*) FROM capture_row")
        ).scalar_one()
        unfilled = connection.execute(
            text("SELECT COUNT(*) FROM capture_row WHERE grain IS NULL")
        ).scalar_one()
    assert after_reupgrade == 3 + 6500
    assert unfilled == 0


def test_migration_and_models_agree_on_capture_schema_at_head(migrated_db, tmp_path) -> None:
    """Тот же приём, что `test_migration_0004_capture.py`: миграция и модели не должны разойтись."""
    from sqlalchemy import create_engine as _create_engine

    from db.models import Base

    config, migrated_engine = migrated_db
    _seed_at_0008(migrated_engine, config)
    command.upgrade(config, "head")

    models_path = tmp_path / "from_models_0009.db"
    models_engine = _create_engine(f"sqlite:///{models_path.as_posix()}")
    Base.metadata.create_all(models_engine)

    def _snapshot(engine) -> dict:
        inspector = inspect(engine)
        snapshot = {}
        for table in ("capture_batch", "capture_row"):
            snapshot[table] = {
                "columns": {
                    c["name"]: (str(c["type"]), bool(c["nullable"]))
                    for c in inspector.get_columns(table)
                },
                "pk": tuple(inspector.get_pk_constraint(table)["constrained_columns"]),
                "unique": {
                    u["name"]: tuple(u["column_names"])
                    for u in inspector.get_unique_constraints(table)
                },
                "foreign_keys": {
                    (fk["referred_table"], tuple(fk["constrained_columns"]))
                    for fk in inspector.get_foreign_keys(table)
                },
            }
        return snapshot

    try:
        assert _snapshot(migrated_engine) == _snapshot(models_engine)
    finally:
        models_engine.dispose()
