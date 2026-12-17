"""Миграция 0018 — знак массы строк declared-регистра (030/П.2).

Канон `test_migration_0013_declared_inputs.py` / `test_migration_0017_capture_sales.py`:
замена CHECK на живой (непустой) таблице — цикл `upgrade → downgrade → upgrade`,
инвариант знака в схеме (принять минус-корректировку, отвергнуть минус- и нулевой
перенос, принять нулевую корректировку), отказ отката ДО DDL при живых минусах
(принцип III), компиляция литералов под целевой диалект (SQLite его не
воспроизводит, `docs/pitfalls.md`) и сведение литералов: models ↔ 0018 (грабля
F8.3; владелец инварианта — головная ревизия, канон 0017). Прежняя ревизия 0013
пиннится своим тестом исторически: расхождение формулировок 0013↔0018 — НЕ дефект,
это и есть смена инварианта.

**17.12 (окно 033/П.6): инвариант перенёсся в 0023** — минус-перенос стал
валиден, головная ревизия теперь 0023; тесты 0018 остались ИСТОРИЧЕСКИМИ
(фикстура поднимает цепочку до 0018, не до head): после 0018 минус- и
нулевой перенос действительно отвергались СУБД. Сверка модели с головной
ревизией — `test_model_literal_matches_head_revision` (модель = 0023).
"""
from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path
from types import ModuleType

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.dialects import mssql
from sqlalchemy.exc import IntegrityError

from db.models import DeclaredInputRow

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSIONS_DIR = REPO_ROOT / "migrations" / "versions"

PERIOD = date(2026, 12, 1)
OTHER_AXIS = date(2026, 11, 1)


def _load(filename: str) -> ModuleType:
    path = VERSIONS_DIR / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MIGRATION_0013 = _load("0013_declared_inputs.py")
MIGRATION_0018 = _load("0018_declared_mass_sign.py")
MIGRATION_0023 = _load("0023_declared_transfer_sign.py")

TARGET = MIGRATION_0018.revision
PREVIOUS = MIGRATION_0013.revision
NEW_CHECK_NAME = MIGRATION_0018.CHECK_CONSTRAINT_NAME
OLD_CHECK_NAME = MIGRATION_0018.CHECK_PREVIOUS_NAME


@pytest.fixture
def migrated_db(tmp_path, monkeypatch):
    db_path = tmp_path / "declared_mass_sign_migration.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    yield config, engine
    engine.dispose()


def _seed_operands(engine) -> tuple[int, int]:
    """FK-операнды (слепок, версия плана) — сиды 0002 несут справочники («Розница»,
    «00001»), как в каноне 0013. Прямые INSERT: база живёт своей схемой."""
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO capture_batch (capture_id, as_of, grain, fingerprint,"
                " row_count, checksum_qty_pcs, checksum_mass_g, status, loaded_at,"
                " loaded_by) VALUES (43, '2026-11-17 06:00:00.000000', 'detail',"
                " :fingerprint, 1, '1.000', '2.000', 'accepted',"
                " '2026-11-17 06:00:01.000000', 'finplan-job@karatov.co')"
            ),
            {"fingerprint": "ab" * 32},
        )
        connection.execute(
            text(
                "INSERT INTO load_batch (id, loaded_at, loaded_by, source_file,"
                " param_year, param_plan_kind, as_of, row_count, status)"
                " VALUES (12, '2026-11-10 08:00:00', 'op@karatov.co', 'operational.xlsx',"
                " 2027, 'Оперативный', '2026-11-10', 10, 'accepted')"
            )
        )
    return 43, 12


def _insert_batch(connection, batch_id: int, client_ref: str) -> None:
    connection.execute(
        text(
            "INSERT INTO declared_input_batch (id, client_ref, row_count, status,"
            " loaded_at, loaded_by) VALUES (:id, :client_ref, 1, 'accepted',"
            " CURRENT_TIMESTAMP, 'op@karatov.co')"
        ),
        {"id": batch_id, "client_ref": client_ref},
    )


def _insert_row(connection, batch_id: int, row_no: int = 1, **overrides) -> None:
    values = {
        "batch_id": batch_id,
        "row_no": row_no,
        "period": PERIOD.isoformat(),
        "request_period": PERIOD.isoformat(),
        "direction_code": "Розница",
        "analytic_group_code": "00001",
        "mass_g": "1500.000",
        "origin": "manual",
        "capture_id": 43,
        "load_batch_id": 12,
    }
    values.update(overrides)
    columns = list(values)
    placeholders = ", ".join(f":{c}" for c in columns)
    connection.execute(
        text(
            f"INSERT INTO declared_input_row ({', '.join(columns)})"
            f" VALUES ({placeholders})"
        ),
        values,
    )


# --- инвариант знака в схеме (после upgrade до 0018) ----------------------------------------


def test_upgrade_allows_negative_correction(migrated_db) -> None:
    """Минус у корректировки (оси равны) — валиден на уровне СУБД (030/П.2)."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _seed_operands(engine)
    with engine.begin() as connection:
        _insert_batch(connection, 1, "ms-001")
        _insert_row(connection, 1, mass_g="-500.000")


def test_upgrade_rejects_negative_and_zero_transfer(migrated_db) -> None:
    """Перенос (оси различны) — итог-абсолют: минус и ноль отвергает СУБД."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _seed_operands(engine)
    with engine.begin() as connection:
        _insert_batch(connection, 1, "ms-002")
        _insert_row(connection, 1)  # корректировка — база для UNIQUE-различия
    for overrides in (
        {"mass_g": "-0.001", "request_period": OTHER_AXIS.isoformat()},
        {"mass_g": "0.000", "request_period": OTHER_AXIS.isoformat()},
    ):
        with pytest.raises(IntegrityError), engine.begin() as connection:
            _insert_row(connection, 1, row_no=2, **overrides)


def test_upgrade_allows_zero_correction_and_positive_transfer(migrated_db) -> None:
    """0-корректировка (отмена) и положительный перенос — как прежде, валидны."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _seed_operands(engine)
    with engine.begin() as connection:
        _insert_batch(connection, 1, "ms-003")
        _insert_row(connection, 1, mass_g="0.000")
        _insert_row(
            connection, 1, row_no=2, mass_g="300.000",
            request_period=OTHER_AXIS.isoformat(),
        )


def test_check_constraint_replaced_by_name(migrated_db) -> None:
    """Старое имя снято, новое поставлено: инвариант ЗАМЕНЯЕТСЯ, дубля нет (0011/0017)."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    checks = {
        check["name"]
        for check in inspect(engine).get_check_constraints("declared_input_row")
    }
    assert NEW_CHECK_NAME in checks
    assert OLD_CHECK_NAME not in checks


# --- цикл и защита отката -------------------------------------------------------------------


def test_upgrade_downgrade_upgrade_cycle(migrated_db) -> None:
    """Цикл на ПУСТОМ регистре; guard отката запрещает цикл при живых минусах."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _seed_operands(engine)
    command.downgrade(config, "0017_capture_sales")
    command.upgrade(config, TARGET)
    with engine.begin() as connection:
        _insert_batch(connection, 5, "ms-cycle")
        _insert_row(connection, 5, mass_g="-1.000")


def test_downgrade_refuses_before_ddl_when_negative_rows_exist(migrated_db) -> None:
    """Живой минус — откат вернул бы mass_g >= 0 и запретил бы данные: отказ ДО DDL
    (принцип III), схема остаётся накатанной."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _seed_operands(engine)
    with engine.begin() as connection:
        _insert_batch(connection, 1, "ms-guard")
        _insert_row(connection, 1, mass_g="-500.000")

    with pytest.raises(RuntimeError, match="живые данные"):
        command.downgrade(config, "0017_capture_sales")

    inspector = inspect(engine)
    assert inspector.has_table("declared_input_row")
    with engine.begin() as connection:
        count = connection.execute(
            text("SELECT COUNT(*) FROM declared_input_row WHERE mass_g < 0")
        ).scalar_one()
    assert count == 1


def test_downgrade_returns_previous_literal(migrated_db) -> None:
    """Откат пустого регистра возвращает прежний литерал 0013 ДОСЛОВНО и его имя."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    command.downgrade(config, "0017_capture_sales")
    checks = {
        check["name"]: check
        for check in inspect(engine).get_check_constraints("declared_input_row")
    }
    assert OLD_CHECK_NAME in checks
    assert NEW_CHECK_NAME not in checks


# --- компиляция под целевой диалект и суждение литералов (грабля F8.3) ----------------------


def test_check_literals_compile_under_mssql_dialect() -> None:
    compiled = str(
        sa.text(MIGRATION_0018.CHECK_CONDITION).compile(dialect=mssql.dialect())
    )
    assert "mass_g" in compiled and "request_period" in compiled
    previous = str(
        sa.text(MIGRATION_0018.CHECK_PREVIOUS).compile(dialect=mssql.dialect())
    )
    assert "mass_g" in previous


def test_model_literal_matches_head_revision() -> None:
    """Головная ревизия инварианта — 0023 (033/П.6): сверка ушла в её тест; 0018
    здесь — ИСТОРИЯ: собственный цикл и литерал 0013↔0018 остаются верными,
    модель 0018-го литерала больше не несёт (констрейнт заменён именем 0023)."""
    model_checks = {
        check.name
        for check in DeclaredInputRow.__table_args__
        if isinstance(check, sa.CheckConstraint)
    }
    assert MIGRATION_0018.CHECK_CONSTRAINT_NAME not in model_checks  # снят миграцией 0023
    assert MIGRATION_0023.CHECK_CONSTRAINT_NAME in model_checks
    assert MIGRATION_0013.CHECK_MASS_NON_NEGATIVE == MIGRATION_0018.CHECK_PREVIOUS
    assert MIGRATION_0023.CHECK_PREVIOUS == MIGRATION_0018.CHECK_CONDITION
