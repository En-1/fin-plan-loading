"""Миграция 0010 — мера «масса в чистоте» в регистре захвата (F8.4).

Прогон `upgrade → downgrade → upgrade` на непустых таблицах (принцип V), сверка отсутствия
бэкфилла (существующие строки/версии получают `NULL`, а не падение) и отказ отката при
заполненных данных (принцип III) — тот же канон, что `test_migration_0008_mass_fine_measure.py`,
только на трёх таблицах разом.

SQLite вместо MS SQL — вынужденно (контейнеров нет). Эта миграция не ветвится по диалекту
(`research.md` §7 фичи 016) — единственная миграция регистра захвата, у которой такого
ветвления нет вовсе, что само по себе стоит явно проверить `/speckit-review`.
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


MIGRATION_0009 = _load("0009_capture_hygiene.py")
MIGRATION_0010 = _load("0010_capture_mass_fine.py")

TARGET = MIGRATION_0010.revision


def test_0010_follows_0009() -> None:
    assert MIGRATION_0010.down_revision == MIGRATION_0009.revision


@pytest.fixture
def migrated_db(tmp_path, monkeypatch):
    db_path = tmp_path / "capture_mass_fine_migration.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    yield config, engine
    engine.dispose()


# --- фикстура: БД на ревизии 0009 (после гигиены — `grain` NOT NULL у capture_row) --------


def _insert_batch(connection, capture_id: int, grain: str, *, as_of: str, row_count: int) -> None:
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
    values: dict = {
        "capture_id": capture_id,
        "row_no": row_no,
        "grain": grain,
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
    stmt = text(f"INSERT INTO capture_row ({', '.join(columns)}) VALUES ({placeholders})")
    connection.execute(
        stmt, [_row_payload(capture_id, row_no, grain) for row_no in range(1, count + 1)]
    )


def _insert_purge_item(connection, *, run_id: int, capture_id: int) -> None:
    connection.execute(
        text(
            "INSERT INTO capture_purge_run (run_id, operation, mode, started_at, finished_at,"
            " requested_by, chunk_rows) VALUES (:run_id, 'delete_version', 'real',"
            " '2026-09-23 09:00:00.000000', '2026-09-23 09:00:01.000000',"
            " 'operator@karatov.co', 5000)"
        ),
        {"run_id": run_id},
    )
    connection.execute(
        text(
            "INSERT INTO capture_purge_item (run_id, capture_id, action, rows_planned,"
            " rows_deleted, as_of, grain, fingerprint, row_count, checksum_qty_pcs,"
            " checksum_mass_g) VALUES (:run_id, :capture_id, 'version_deleted', 3, 3,"
            " '2026-08-19 08:57:38.000000', 'summary', :fingerprint, 3, '3.000', '7.500')"
        ),
        {"run_id": run_id, "capture_id": capture_id, "fingerprint": f"{capture_id:064x}"},
    )


def _seed_at_0009(engine, config) -> None:
    """Две версии захвата плюс одна позиция аудита удаления, на ревизии 0009 (до F8.4)."""
    command.upgrade(config, MIGRATION_0009.revision)
    with engine.begin() as connection:
        _insert_batch(connection, 1, "summary", as_of="2026-08-19 08:57:38.000000", row_count=3)
        _insert_rows(connection, 1, "summary", 3)
        _insert_batch(connection, 2, "detail", as_of="2026-08-25 08:59:55.000000", row_count=5)
        _insert_rows(connection, 2, "detail", 5)
        _insert_purge_item(connection, run_id=1, capture_id=1)


def _columns(engine, table: str) -> dict:
    return {c["name"]: c for c in inspect(engine).get_columns(table)}


# --- upgrade → downgrade → upgrade ---------------------------------------------------------


def test_upgrade_adds_three_nullable_columns_without_backfill(migrated_db) -> None:
    config, engine = migrated_db
    _seed_at_0009(engine, config)

    command.upgrade(config, TARGET)

    row_columns = _columns(engine, "capture_row")
    batch_columns = _columns(engine, "capture_batch")
    item_columns = _columns(engine, "capture_purge_item")
    assert row_columns["mass_fine_g"]["nullable"]
    assert batch_columns["checksum_mass_fine_g"]["nullable"]
    assert item_columns["checksum_mass_fine_g"]["nullable"]

    with engine.connect() as connection:
        row_values = connection.execute(
            text("SELECT mass_fine_g FROM capture_row")
        ).scalars().all()
        batch_values = connection.execute(
            text("SELECT checksum_mass_fine_g FROM capture_batch")
        ).scalars().all()
        item_values = connection.execute(
            text("SELECT checksum_mass_fine_g FROM capture_purge_item")
        ).scalars().all()
    # Бэкфилла нет: существующие строки/версии получают NULL — законное «принята до
    # расширения контракта», а не 0 (ADR-0006).
    assert row_values == [None] * 8  # 3 (summary) + 5 (detail)
    assert batch_values == [None, None]
    assert item_values == [None]


def test_capture_mass_fine_is_reversible(migrated_db) -> None:
    config, engine = migrated_db
    _seed_at_0009(engine, config)

    command.upgrade(config, TARGET)
    with engine.connect() as connection:
        after_upgrade_rows = connection.execute(
            text("SELECT COUNT(*) FROM capture_row")
        ).scalar_one()
    assert after_upgrade_rows == 8

    command.downgrade(config, MIGRATION_0009.revision)
    inspector = inspect(engine)
    assert "mass_fine_g" not in {c["name"] for c in inspector.get_columns("capture_row")}
    assert "checksum_mass_fine_g" not in {
        c["name"] for c in inspector.get_columns("capture_batch")
    }
    assert "checksum_mass_fine_g" not in {
        c["name"] for c in inspector.get_columns("capture_purge_item")
    }
    with engine.connect() as connection:
        after_downgrade_rows = connection.execute(
            text("SELECT COUNT(*) FROM capture_row")
        ).scalar_one()
    assert after_downgrade_rows == 8, "откат не должен терять строки — только новые колонки"

    command.upgrade(config, TARGET)
    columns = _columns(engine, "capture_row")
    assert "mass_fine_g" in columns
    assert columns["mass_fine_g"]["nullable"]
    with engine.connect() as connection:
        after_reupgrade_rows = connection.execute(
            text("SELECT COUNT(*) FROM capture_row")
        ).scalar_one()
    assert after_reupgrade_rows == 8


# --- откат отказывается тихо терять заполненные данные (принцип III) ----------------------


@pytest.mark.parametrize(
    ("table", "column", "update_sql"),
    [
        ("capture_row", "mass_fine_g", "UPDATE capture_row SET mass_fine_g = 1.5 WHERE row_no = 1"),
        (
            "capture_batch",
            "checksum_mass_fine_g",
            "UPDATE capture_batch SET checksum_mass_fine_g = 3.0 WHERE capture_id = 1",
        ),
        (
            "capture_purge_item",
            "checksum_mass_fine_g",
            "UPDATE capture_purge_item SET checksum_mass_fine_g = 3.0 WHERE run_id = 1",
        ),
    ],
)
def test_downgrade_refuses_to_silently_drop_filled_values(
    migrated_db, table, column, update_sql
) -> None:
    config, engine = migrated_db
    _seed_at_0009(engine, config)
    command.upgrade(config, TARGET)
    with engine.begin() as connection:
        connection.execute(text(update_sql))

    with pytest.raises(RuntimeError, match=f"{table}\\.{column}"):
        command.downgrade(config, MIGRATION_0009.revision)
    # Схема осталась накатанной — отказ произошёл ДО потери данных, не после.
    inspector = inspect(engine)
    assert column in {c["name"] for c in inspector.get_columns(table)}


def test_downgrade_succeeds_when_all_three_columns_are_empty(migrated_db) -> None:
    """Штатный путь `upgrade → downgrade` без заполненных значений — не должен требовать ручного
    вмешательства (иначе цикл `upgrade → downgrade → upgrade` из прочих тестов был бы невозможен)."""
    config, engine = migrated_db
    _seed_at_0009(engine, config)
    command.upgrade(config, TARGET)

    command.downgrade(config, MIGRATION_0009.revision)  # не должно бросить
    inspector = inspect(engine)
    assert "mass_fine_g" not in {c["name"] for c in inspector.get_columns("capture_row")}
