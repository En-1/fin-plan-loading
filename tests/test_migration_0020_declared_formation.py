"""Миграция 0020 — метка формирования (базис, слепок) на пачках declared (032/П.1).

Канон `test_migration_0016_plan_version.py`/`test_migration_0017_capture_sales.py`
(миграции схемы): структура после `upgrade` (колонки/типы/nullable), цикл
`upgrade → downgrade → upgrade` на живом регистре с пачками БЕЗ метки (откатываются
чисто), guard отката `_assert_no_marked_batches` — отказ ДО DDL при живых пачках
С меткой (тихая потеря контекста формирования хуже падения), суждение литералов
`db.models` ↔ 0020 (грабля F8.3: `_bigint_identity()` ↔
`sa.BigInteger().with_variant(sa.Integer(), "sqlite")`) и компиляция под целевой
диалект — SQLite типы с вариантами не воспроизводит (грабля `func.now()`, pitfalls).

БЭКФИЛЛА НЕТ — отдельного теста не требует: ADD COLUMN nullable без DEFAULT не
заполняет строки молча (грабля 10635 неприменима по построению); NULL-политика
«пачки до 032 — контекст не фиксировался, только аудит» закрыта серверными
тестами П.5 (`test_planning_screen.py`), не миграционным файлом.

Имя ревизии ≤ 32 — сверяем явно; скан длин ВСЕХ ревизий живёт отдельным тестом
`test_migration_0014_purge_run_balances_limit.py::test_all_revision_ids_fit_alembic_
version_column` — здесь не дублируется.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.dialects import mssql, sqlite

from db.models import DeclaredInputBatch

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSIONS_DIR = REPO_ROOT / "migrations" / "versions"


def _load(filename: str) -> ModuleType:
    """Загрузить модуль миграции по пути: `migrations/versions` не является пакетом."""
    path = VERSIONS_DIR / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MIGRATION_0019 = _load("0019_direction_exhibition.py")
MIGRATION_0020 = _load("0020_declared_formation.py")

#: Ревизия, которую проверяет этот файл. НЕ `head` — см. докстринг 0003.
TARGET = MIGRATION_0020.revision
PREVIOUS = MIGRATION_0019.revision

TABLE = "declared_input_batch"


@pytest.fixture
def migrated_db(tmp_path, monkeypatch):
    """Пустая SQLite-БД + alembic-конфиг, настроенные на прогон миграций репозитория."""
    db_path = tmp_path / "migration_0020.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    yield config, engine
    engine.dispose()


def _revision(engine) -> str:
    with engine.connect() as connection:
        return connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()


def _columns(engine) -> dict[str, tuple[str, bool]]:
    inspector = inspect(engine)
    return {
        col["name"]: (str(col["type"]), col["nullable"])
        for col in inspector.get_columns(TABLE)
    }


def _seed_operands(engine) -> tuple[int, int]:
    """FK-операнды метки (слепок, батч базиса) на ревизии 0019.

    Прямые INSERT, не ORM: база живёт своей схемой. Паттерн сидов 0016/0019.
    """
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO capture_batch (capture_id, as_of, grain, fingerprint,"
                " row_count, checksum_qty_pcs, checksum_mass_g, status, loaded_at,"
                " loaded_by) VALUES (43, '2026-11-17 06:00:00.000000', 'summary',"
                " 'ab' * 32, 1, '1.000', '2.000', 'accepted',"
                " '2026-11-17 06:00:01.000000', 'finplan-job@karatov.co')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO load_batch (id, loaded_at, loaded_by, source_file,"
                " param_year, param_plan_kind, as_of, row_count, status, capture_id)"
                " VALUES (12, '2026-11-10 08:00:00', 'op@karatov.co',"
                " 'operational.xlsx', 2027, 'Оперативный', '2026-11-10', 10,"
                " 'accepted', 43)"
            )
        )
    return 43, 12


def _seed_batch(engine, batch_id: int, *, marked: bool) -> None:
    """Пачка declared БЕЗ метки (мир до 032) или С меткой (базис 12 × слепок 43).

    FK на SQLite не включается, но честный сид держит тест ближе к реальному
    состоянию БД (канон 0019): операнды метки сидируются рядом.
    """
    if marked:
        _seed_operands(engine)
    basis = "12" if marked else "NULL"
    capture = "43" if marked else "NULL"
    with engine.begin() as connection:
        connection.execute(
            text(
                f"INSERT INTO {TABLE} (id, client_ref, row_count, status, loaded_at,"
                f" loaded_by, basis_batch_id, capture_id) VALUES ({batch_id},"
                f" 'ref-0020-{batch_id}', 1, 'accepted', CURRENT_TIMESTAMP,"
                f" 'op@karatov.co', {basis}, {capture})"
            )
        )


# --- 0. Структура цепочки ------------------------------------------------------


def test_0020_follows_0019() -> None:
    assert MIGRATION_0020.down_revision == PREVIOUS


def test_revision_id_fits_alembic_version_column() -> None:
    """`alembic_version.version_num` — VARCHAR(32) на MS SQL (грабля 0002): длина
    имени ревизии обязана влезать; SQLite длину не проверяет — сверяем явно.

    Скан длин ВСЕХ ревизий жив в
    `test_migration_0014_purge_run_balances_limit.py` — здесь не дублируется."""
    assert len(MIGRATION_0020.revision) <= 32
    assert MIGRATION_0020.revision == "0020_declared_formation"


# --- 1. upgrade: структура -----------------------------------------------------


def test_upgrade_adds_two_nullable_columns(migrated_db) -> None:
    """Обе колонки метки — nullable, без DEFAULT (бэкфилла нет: NULL = «контекст
    не фиксировался»), FK отсутствует осознанно (валидация метки — write-путь,
    ALTER ADD CONSTRAINT на SQLite не существует; докстринг миграции)."""
    config, engine = migrated_db
    command.upgrade(config, PREVIOUS)
    before = _columns(engine)
    assert "basis_batch_id" not in before and "capture_id" not in before

    command.upgrade(config, TARGET)
    assert _revision(engine) == TARGET
    after = _columns(engine)
    for name in ("basis_batch_id", "capture_id"):
        assert name in after, f"{TABLE}.{name} отсутствует"
        got_type, got_nullable = after[name]
        assert "INTEGER" in got_type, f"{TABLE}.{name}: {got_type} ≠ INTEGER"
        assert got_nullable is True, f"{TABLE}.{name}.nullable ≠ True"
    # FK на колонках метки нет — проверка существования ссылок на приёме (422),
    # не в схеме (портативность ALTER, докстринг миграции и модели).
    fks = {
        fk["constrained_columns"][0]
        for table in (TABLE,)
        for fk in inspect(engine).get_foreign_keys(table)
    }
    assert not ({"basis_batch_id", "capture_id"} & fks)


# --- 2. цикл и guard отката ----------------------------------------------------


def test_upgrade_downgrade_upgrade_cycle_with_unmarked_batches(migrated_db) -> None:
    """Цикл на живом регистре с пачками БЕЗ метки (мир до 032): пачки не мешают
    откату — колонки уходят и возвращаются, данные пачек живы, повторный upgrade
    принимает новую метку (пару) после возврата."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _seed_batch(engine, 1, marked=False)
    _seed_batch(engine, 2, marked=False)

    command.downgrade(config, PREVIOUS)
    assert _revision(engine) == PREVIOUS
    gone = _columns(engine)
    assert "basis_batch_id" not in gone and "capture_id" not in gone
    with engine.connect() as connection:
        count = connection.execute(text(f"SELECT COUNT(*) FROM {TABLE}")).scalar_one()
    assert count == 2

    command.upgrade(config, TARGET)
    assert _revision(engine) == TARGET
    # Живой write-путь после возврата: метка пишется парой, NULL-пачки не тронуты.
    _seed_batch(engine, 3, marked=True)
    with engine.connect() as connection:
        marked = connection.execute(
            text(
                f"SELECT basis_batch_id, capture_id FROM {TABLE} WHERE id = 3"
            )
        ).one()
    assert marked == (12, 43)


def test_downgrade_refuses_before_ddl_when_marked_batches_exist(migrated_db) -> None:
    """Живые пачки С меткой — откат отказывает ДО DDL: контекст формирования
    (базис, слепок) не теряется молча; схема остаётся накатанной, данные живы."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _seed_batch(engine, 1, marked=False)
    _seed_batch(engine, 2, marked=True)

    with pytest.raises(RuntimeError, match="пачек с меткой формирования"):
        command.downgrade(config, PREVIOUS)
    # Отказ ДО любых DDL: ревизия и колонки на месте, данные живы.
    assert _revision(engine) == TARGET
    after = _columns(engine)
    assert "basis_batch_id" in after and "capture_id" in after
    with engine.connect() as connection:
        row = connection.execute(
            text(
                f"SELECT basis_batch_id, capture_id FROM {TABLE} WHERE id = 2"
            )
        ).one()
    assert row == (12, 43)


def test_downgrade_succeeds_when_only_unmarked_batches(migrated_db) -> None:
    """Только пачки без метки (действующие входы приёмки 027) — откат чистый:
    guard не ловит лишнего, регистр сворачивается к 0019 без потерь."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _seed_batch(engine, 1, marked=False)

    command.downgrade(config, PREVIOUS)
    assert _revision(engine) == PREVIOUS
    assert "basis_batch_id" not in _columns(engine)
    with engine.connect() as connection:
        count = connection.execute(text(f"SELECT COUNT(*) FROM {TABLE}")).scalar_one()
    assert count == 1


# --- 3. сведение литералов models ↔ миграция (грабля F8.3) ----------------------


def test_model_literals_match_migration() -> None:
    """Колонки метки в моделях и миграции — одни и те же: состав, тип, nullable.

    `_bigint_identity()` — это `BigInteger().with_variant(Integer(), "sqlite")`;
    SQLite вариант не воспроизводит MS SQL-тип, поэтому суждение по компиляции
    под целевой диалект (канон 0016: BIGINT), а не по строке типа."""
    columns = DeclaredInputBatch.__table__.columns
    assert {name for name, _ in MIGRATION_0020.FORMATION_COLUMNS} == {
        "basis_batch_id",
        "capture_id",
    }
    for name, migration_type in MIGRATION_0020.FORMATION_COLUMNS:
        model_column = columns[name]
        assert model_column.nullable is True, f"{name}.nullable ≠ True"
        # Тот же тип: BigInteger + sqlite-вариант Integer (repr несёт вариант),
        # компиляция под целевой диалект — BIGINT (MS SQL), INTEGER (SQLite).
        assert repr(model_column.type) == repr(migration_type)
        assert str(model_column.type.compile(mssql.dialect())) == "BIGINT"
        assert str(model_column.type.compile(sqlite.dialect())) == "INTEGER"
        assert str(migration_type.compile(mssql.dialect())) == "BIGINT"
