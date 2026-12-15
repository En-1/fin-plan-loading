"""Миграция 0021 — родитель записи версии плана (034/П.2).

Канон `test_migration_0020_declared_formation.py` (последняя [Δ]-миграция):
структура после `upgrade` (колонка/тип/nullable), цикл
`upgrade → downgrade → upgrade` на живом регистре с версиями БЕЗ родителя
(откатываются чисто), guard отката `_assert_no_parented_versions` — отказ
ДО DDL при живых версиях С родителем (тихая потеря основы записи хуже
падения), суждение литералов `db.models` ↔ 0021 (грабля F8.3:
`_bigint_identity()` ↔ `sa.BigInteger().with_variant(sa.Integer(), "sqlite")`)
и компиляция под целевой диалект — SQLite типы с вариантами не воспроизводит
(грабля `func.now()`, pitfalls).

БЭКФИЛЛА НЕТ — отдельного теста не требует: ADD COLUMN nullable без DEFAULT
не заполняет строки молча (грабля 10635 неприменима по построению);
NULL-политика «версии до 034 — основа не фиксировалась» закрыта серверными
тестами 034 (`test_plan_versions.py`), не миграционным файлом.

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

from db.models import PlanVersion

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


MIGRATION_0020 = _load("0020_declared_formation.py")
MIGRATION_0021 = _load("0021_plan_version_parent.py")

#: Ревизия, которую проверяет этот файл. НЕ `head` — см. докстринг 0003.
TARGET = MIGRATION_0021.revision
PREVIOUS = MIGRATION_0020.revision

TABLE = "plan_version"


@pytest.fixture
def migrated_db(tmp_path, monkeypatch):
    """Пустая SQLite-БД + alembic-конфиг, настроенные на прогон миграций репозитория."""
    db_path = tmp_path / "migration_0021.db"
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


def _seed_operands(engine) -> int:
    """FK-операнды версии (батч версии + родитель) на ревизии 0020.

    Прямые INSERT, не ORM: база живёт своей схемой. Паттерн сидов 0016/0020.
    Вызывается один раз на тест: батчи фиксированы (501/502).
    """
    with engine.begin() as connection:
        for batch_id in (501, 502):
            connection.execute(
                text(
                    "INSERT INTO load_batch (id, loaded_at, loaded_by, source_file,"
                    " param_year, param_plan_kind, as_of, row_count, status, capture_id)"
                    f" VALUES ({batch_id}, '2026-12-01 08:00:00', 'op@karatov.co',"
                    f" 'screen-{batch_id}.xlsx', 2027, 'Оперативный',"
                    " '2026-11-25', 1, 'succeeded', NULL)"
                )
            )
    return 502


def _seed_capture(engine) -> None:
    """Минимальный слепок (FK capture_id сидов версии). Один на тест."""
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


def _seed_version(engine, version_id: int, *, parent: int | None) -> None:
    """Версия БЕЗ родителя (мир до 034) или С родителем (основа записи 034).

    FK на SQLite не включается, но честный сид держит тест ближе к реальному
    состоянию БД (канон 0019/0020): операнды сидируются `_seed_operands`/
    `_seed_capture` (по одному разу на тест), версия — сюда.
    """
    parent_sql = parent if parent is not None else "NULL"
    with engine.begin() as connection:
        connection.execute(
            text(
                f"INSERT INTO {TABLE} (id, load_batch_id, client_ref, capture_id,"
                f" basis_batch_id, parent_batch_id, plan_identity, status, comment,"
                f" created_by, created_at) VALUES ({version_id}, {500 + version_id},"
                f" 'ref-0021-{version_id}', 43, NULL, {parent_sql},"
                f" 'identity-{version_id}', 'draft', NULL, 'op@karatov.co',"
                " CURRENT_TIMESTAMP)"
            )
        )


# --- 0. Структура цепочки ------------------------------------------------------


def test_0021_follows_0020() -> None:
    assert MIGRATION_0021.down_revision == PREVIOUS


def test_revision_id_fits_alembic_version_column() -> None:
    """`alembic_version.version_num` — VARCHAR(32) на MS SQL (грабля 0002): длина
    имени ревизии обязана влезать; SQLite длину не проверяет — сверяем явно.

    Скан длин ВСЕХ ревизий живёт в
    `test_migration_0014_purge_run_balances_limit.py` — здесь не дублируется."""
    assert len(MIGRATION_0021.revision) <= 32
    assert MIGRATION_0021.revision == "0021_plan_version_parent"


# --- 1. upgrade: структура -----------------------------------------------------


def test_upgrade_adds_nullable_parent_column(migrated_db) -> None:
    """Колонка родителя — nullable, без DEFAULT (бэкфилла нет: NULL = «основа
    не фиксировалась»), FK отсутствует осознанно (валидация на приёме, ALTER
    ADD CONSTRAINT на SQLite не существует; докстринг миграции)."""
    config, engine = migrated_db
    command.upgrade(config, PREVIOUS)
    before = _columns(engine)
    assert "parent_batch_id" not in before

    command.upgrade(config, TARGET)
    assert _revision(engine) == TARGET
    after = _columns(engine)
    assert "parent_batch_id" in after, f"{TABLE}.parent_batch_id отсутствует"
    got_type, got_nullable = after["parent_batch_id"]
    assert "INTEGER" in got_type, f"{TABLE}.parent_batch_id: {got_type} ≠ INTEGER"
    assert got_nullable is True, f"{TABLE}.parent_batch_id.nullable ≠ True"
    # FK на колонке родителя нет — проверка существования на приёме (422),
    # не в схеме (портативность ALTER, докстринг миграции и модели).
    fks = {
        fk["constrained_columns"][0]
        for fk in inspect(engine).get_foreign_keys(TABLE)
    }
    assert "parent_batch_id" not in fks


# --- 2. цикл и guard отката ----------------------------------------------------


def test_upgrade_downgrade_upgrade_cycle_with_unparented_versions(migrated_db) -> None:
    """Цикл на живом регистре с версиями БЕЗ родителя (мир до 034): версии не
    мешают откату — колонка уходит и возвращается, данные версий живы,
    повторный upgrade принимает родителя после возврата."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _seed_version(engine, 1, parent=None)

    command.downgrade(config, PREVIOUS)
    assert _revision(engine) == PREVIOUS
    assert "parent_batch_id" not in _columns(engine)
    with engine.connect() as connection:
        count = connection.execute(text(f"SELECT COUNT(*) FROM {TABLE}")).scalar_one()
    assert count == 1

    command.upgrade(config, TARGET)
    assert _revision(engine) == TARGET
    # Живой write-путь после возврата: родитель пишется, NULL-версии не тронуты.
    _seed_version(engine, 2, parent=502)
    with engine.connect() as connection:
        parent = connection.execute(
            text(f"SELECT parent_batch_id FROM {TABLE} WHERE id = 2")
        ).one()
    assert parent == (502,)


def test_downgrade_refuses_before_ddl_when_parented_versions_exist(migrated_db) -> None:
    """Живые версии С родителем — откат отказывает ДО DDL: основа записи
    (stale-защита оси) не теряется молча; схема остаётся накатанной, данные живы."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _seed_version(engine, 1, parent=None)
    _seed_version(engine, 2, parent=502)

    with pytest.raises(RuntimeError, match="версий с родителем записи"):
        command.downgrade(config, PREVIOUS)
    # Отказ ДО любых DDL: ревизия и колонка на месте, данные живы.
    assert _revision(engine) == TARGET
    after = _columns(engine)
    assert "parent_batch_id" in after
    with engine.connect() as connection:
        row = connection.execute(
            text(f"SELECT parent_batch_id FROM {TABLE} WHERE id = 2")
        ).one()
    assert row == (502,)


def test_downgrade_succeeds_when_only_unparented_versions(migrated_db) -> None:
    """Только версии без родителя (живые v1–v28 до 034, ретро-метки нет) —
    откат чистый: guard не ловит лишнего, регистр сворачивается к 0020
    без потерь."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _seed_version(engine, 1, parent=None)

    command.downgrade(config, PREVIOUS)
    assert _revision(engine) == PREVIOUS
    assert "parent_batch_id" not in _columns(engine)
    with engine.connect() as connection:
        count = connection.execute(text(f"SELECT COUNT(*) FROM {TABLE}")).scalar_one()
    assert count == 1


# --- 3. сведение литералов models ↔ миграция (грабля F8.3) ----------------------


def test_model_literals_match_migration() -> None:
    """Колонка родителя в модели и миграции — одна и та же: тип, nullable.

    `_bigint_identity()` — это `BigInteger().with_variant(Integer(), "sqlite")`;
    SQLite вариант не воспроизводит MS SQL-тип, поэтому суждение по компиляции
    под целевой диалект (канон 0016: BIGINT), а не по строке типа."""
    (name, migration_type) = MIGRATION_0021.PARENT_COLUMN
    assert name == "parent_batch_id"
    model_column = PlanVersion.__table__.columns[name]
    assert model_column.nullable is True
    # Тот же тип: BigInteger + sqlite-вариант Integer (repr несёт вариант),
    # компиляция под целевой диалект — BIGINT (MS SQL), INTEGER (SQLite).
    assert repr(model_column.type) == repr(migration_type)
    assert str(model_column.type.compile(mssql.dialect())) == "BIGINT"
    assert str(model_column.type.compile(sqlite.dialect())) == "INTEGER"
    assert str(migration_type.compile(mssql.dialect())) == "BIGINT"
    assert str(migration_type.compile(sqlite.dialect())) == "INTEGER"
