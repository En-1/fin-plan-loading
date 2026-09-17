"""Миграция 0008 — мера «Масса в чистоте» у показателя «План выпуска» (F11.1).

Прогон `upgrade → downgrade → upgrade` на настоящей БД (принцип V — обязана быть рабочая
обратная). Плюс — сверка, что бэкфилла нет (существующие строки регистра получают `NULL`, не
падение) и что откат отказывается тихо терять заполненную меру (принцип III).

SQLite вместо MS SQL — вынужденно (контейнеров нет). Соответствие типов на MS SQL проверяется
компиляцией DDL (`quickstart.md`, раздел «SQLite не воспроизводит MS SQL»).
"""
from __future__ import annotations

import importlib.util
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


MIGRATION_0007 = _load("0007_plan_batch_purge.py")
MIGRATION_0008 = _load("0008_mass_fine_measure.py")

#: Целевая ревизия ЯВНО, а не через `head` — та же дисциплина, что `0007`/`0003`/`0005`: со
#: следующей миграцией `head` уедет, и тест обязан продолжать проверять СВОЁ поведение.
TARGET = MIGRATION_0008.revision


def test_0008_follows_0007() -> None:
    assert MIGRATION_0008.down_revision == MIGRATION_0007.revision


@pytest.fixture
def migrated_db(tmp_path, monkeypatch):
    db_path = tmp_path / "mass_fine_migration.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    yield config, engine
    engine.dispose()


def _columns(engine, table: str) -> list[str]:
    return [c["name"] for c in inspect(engine).get_columns(table)]


def _revision(engine) -> str:
    with engine.connect() as connection:
        return connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()


def _insert_plan_version(engine, batch_id: int = 1, rows: int = 3) -> None:
    """Версия годового плана выпуска со строками — как её оставляет загрузка ДО этой фичи.

    `loaded_at` — явно (SQLite не знает `SYSDATETIME()`, грабля F2). `mass_fine_g` в `INSERT`
    не участвует: существующие строки регистра ЭТУ колонку ещё не несли — ровно случай, для
    которого бэкфилла нет.
    """
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO load_batch (id, loaded_at, loaded_by, source_file, param_year,"
                " param_plan_kind, as_of, row_count, status) VALUES"
                f" ({batch_id}, '2026-08-14 09:01:07', 'operator@example.com', 'plan.xlsx',"
                f" 2026, 'Годовой', NULL, {rows}, 'succeeded')"
            )
        )
        for i in range(rows):
            connection.execute(
                text(
                    "INSERT INTO plan_output_fact (id, period, indicator_code, plan_kind_code,"
                    " direction_code, analytic_group_code, contract_type_code, mass_g,"
                    f" load_batch_id) VALUES ({batch_id * 1000 + i},"
                    f" '2026-0{i + 1}-01', 'План выпуска', 'Годовой', 'ВЭД', '00001',"
                    f" 'С покупателем', {100 + i}, {batch_id})"
                )
            )


def test_upgrade_adds_column_and_seed_reversibly(migrated_db) -> None:
    """upgrade → downgrade → upgrade фактически, со сверкой схемы и справочников на каждом шаге."""
    config, engine = migrated_db

    command.upgrade(config, TARGET)
    assert _revision(engine) == MIGRATION_0008.revision
    assert "mass_fine_g" in _columns(engine, "plan_output_fact")
    with engine.connect() as connection:
        measure_row = connection.execute(
            text(
                "SELECT name, unit, is_additive FROM dict_plan_measure WHERE code = :code"
            ),
            {"code": MIGRATION_0008.MEASURE_CODE},
        ).one()
        assert measure_row == (MIGRATION_0008.MEASURE_NAME, MIGRATION_0008.MEASURE_UNIT, 1)
        pair = connection.execute(
            text(
                "SELECT 1 FROM plan_indicator_measure"
                " WHERE indicator_code = :indicator AND measure_code = :measure"
            ),
            {"indicator": MIGRATION_0008.INDICATOR_CODE, "measure": MIGRATION_0008.MEASURE_CODE},
        ).scalar_one_or_none()
        assert pair == 1

    command.downgrade(config, "-1")
    assert _revision(engine) == MIGRATION_0007.revision
    assert "mass_fine_g" not in _columns(engine, "plan_output_fact")
    with engine.connect() as connection:
        assert (
            connection.execute(
                text("SELECT COUNT(*) FROM dict_plan_measure WHERE code = :code"),
                {"code": MIGRATION_0008.MEASURE_CODE},
            ).scalar_one()
            == 0
        )
        assert (
            connection.execute(
                text(
                    "SELECT COUNT(*) FROM plan_indicator_measure"
                    " WHERE indicator_code = :indicator AND measure_code = :measure"
                ),
                {
                    "indicator": MIGRATION_0008.INDICATOR_CODE,
                    "measure": MIGRATION_0008.MEASURE_CODE,
                },
            ).scalar_one()
            == 0
        )

    command.upgrade(config, TARGET)
    assert "mass_fine_g" in _columns(engine, "plan_output_fact")


def test_upgrade_does_not_backfill_existing_rows(migrated_db) -> None:
    """Существующие строки регистра получают `NULL` — законное «мера не заполнена», не 0."""
    config, engine = migrated_db
    command.upgrade(config, MIGRATION_0007.revision)
    _insert_plan_version(engine, batch_id=1, rows=3)

    command.upgrade(config, TARGET)
    with engine.connect() as connection:
        values = connection.execute(
            text("SELECT mass_fine_g FROM plan_output_fact WHERE load_batch_id = 1")
        ).scalars().all()
    assert values == [None, None, None]


def test_downgrade_refuses_to_silently_drop_filled_values(migrated_db) -> None:
    """Откат при заполненной mass_fine_g — отказ, не тихая потеря данных (принцип III)."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _insert_plan_version(engine, batch_id=1, rows=1)
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE plan_output_fact SET mass_fine_g = 42.5 WHERE load_batch_id = 1")
        )

    with pytest.raises(RuntimeError, match="mass_fine_g"):
        command.downgrade(config, "-1")
    # Схема осталась НАКАТАННОЙ — отказ произошёл до потери данных, не после.
    assert _revision(engine) == MIGRATION_0008.revision
    assert "mass_fine_g" in _columns(engine, "plan_output_fact")
