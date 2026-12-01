"""Миграция 0016 — версия плана из экрана: `plan_version` + `plan_version_input` +
`plan_balance_snapshot` (Э2-2, фича 027, ФД 023 §8).

Тот же канон, что `test_migration_0013_declared_inputs.py`: структура после
`upgrade` (колонки/типы/nullable, PK, UNIQUE, CHECK, индексы), инварианты живут
(дубль client_ref/заголовка на версию строк, чужой статус версии и статус разборки
отвергаются), `upgrade → downgrade → upgrade` на чистой базе, отказ отката ДО
изменения схемы при живых версиях (принцип III, канон 0011/0013), компиляция
DDL/CHECK под целевой диалект (SQLite его не воспроизводит) и суждение литералов
`db.models` ↔ миграция (грабля F8.3).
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
from sqlalchemy.schema import CreateTable

from db.models import PlanBalanceSnapshot, PlanVersion, PlanVersionInput

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSIONS_DIR = REPO_ROOT / "migrations" / "versions"


def _load(filename: str) -> ModuleType:
    path = VERSIONS_DIR / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MIGRATION_0016 = _load("0016_plan_version.py")

TARGET = MIGRATION_0016.revision
PREVIOUS = "0015_capture_id_indexes"

PERIOD = date(2027, 1, 1)


@pytest.fixture
def migrated_db(tmp_path, monkeypatch):
    db_path = tmp_path / "plan_version_migration.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    yield config, engine
    engine.dispose()


def _seed_operands(engine) -> tuple[int, int, int]:
    """FK-операнды (слепок, батч строк версии, declared-пачка) на ревизии 0015.

    Справочники НЕ сеем: сиды 0002 уже несут `dict_analytic_group` («00001»
    Бриллианты) — используем его. Прямые INSERT, а не ORM: база живёт своей
    схемой.
    """
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO capture_batch (capture_id, as_of, grain, fingerprint,"
                " row_count, checksum_qty_pcs, checksum_mass_g, status, loaded_at,"
                " loaded_by) VALUES (77, '2026-11-20 09:00:00.000000', 'summary',"
                " :fingerprint, 1, '1.000', '2.000', 'accepted',"
                " '2026-11-20 09:00:01.000000', 'finplan-job@karatov.co')"
            ),
            {"fingerprint": "ab" * 32},
        )
        connection.execute(
            text(
                "INSERT INTO load_batch (id, loaded_at, loaded_by, source_file,"
                " param_year, param_plan_kind, as_of, row_count, status, capture_id)"
                " VALUES (500, '2026-11-10 08:00:00', 'op@karatov.co', 'screen',"
                " 2027, 'Оперативный', '2026-11-10', 1, 'succeeded', 77)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO declared_input_batch (id, client_ref, row_count, status,"
                " loaded_at, loaded_by) VALUES (9, 'seed-patch', 1, 'accepted',"
                " CURRENT_TIMESTAMP, 'op@karatov.co')"
            )
        )
    return 77, 500, 9


def _insert_version(connection, version_id: int, **overrides) -> None:
    values = {
        "id": version_id,
        "load_batch_id": 500,
        "client_ref": f"pv-{version_id}",
        "capture_id": 77,
        "basis_batch_id": None,
        "plan_identity": f"identity-{version_id}",
        "status": "draft",
        "comment": None,
        "created_by": "user@karatov.co",
        "created_at": "2026-12-01 10:00:00",
    }
    values.update(overrides)
    columns = list(values)
    placeholders = ", ".join(f":{c}" for c in columns)
    connection.execute(
        text(
            f"INSERT INTO plan_version ({', '.join(columns)}) VALUES ({placeholders})"
        ),
        values,
    )


def _insert_snapshot(connection, version_id: int, group: str = "00001", **overrides) -> None:
    values = {
        "version_id": version_id,
        "period": PERIOD.isoformat(),
        "analytic_group_code": group,
        "delta_orders": "10.00",
        "delta_output": "4.00",
        "divergence": "6.00",
        "disposition_status": "open",
    }
    values.update(overrides)
    columns = list(values)
    placeholders = ", ".join(f":{c}" for c in columns)
    connection.execute(
        text(
            f"INSERT INTO plan_balance_snapshot ({', '.join(columns)})"
            f" VALUES ({placeholders})"
        ),
        values,
    )


# --- upgrade: структура -------------------------------------------------------------------


def test_upgrade_creates_tables_with_expected_columns(migrated_db) -> None:
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    inspector = inspect(engine)

    for table, expected in (
        (
            "plan_version",
            [
                ("id", "INTEGER", False),
                ("load_batch_id", "INTEGER", False),
                ("client_ref", "VARCHAR", False),
                ("capture_id", "INTEGER", False),
                ("basis_batch_id", "INTEGER", True),
                ("plan_identity", "VARCHAR", False),
                ("status", "VARCHAR", False),
                ("comment", "VARCHAR", True),
                ("created_by", "VARCHAR", False),
                ("created_at", "DATETIME", False),
            ],
        ),
        (
            "plan_version_input",
            [
                ("version_id", "INTEGER", False),
                ("declared_batch_id", "INTEGER", False),
            ],
        ),
        (
            "plan_balance_snapshot",
            [
                ("version_id", "INTEGER", False),
                ("period", "DATE", False),
                ("analytic_group_code", "VARCHAR", False),
                ("delta_orders", "NUMERIC(18, 2)", False),
                ("delta_output", "NUMERIC(18, 2)", False),
                ("divergence", "NUMERIC(18, 2)", False),
                ("disposition_status", "VARCHAR", False),
            ],
        ),
    ):
        assert inspector.has_table(table), f"нет таблицы {table}"
        actual = {
            col["name"]: (col["type"], col["nullable"])
            for col in inspector.get_columns(table)
        }
        for name, type_name, nullable in expected:
            assert name in actual, f"{table}.{name} отсутствует"
            got_type, got_nullable = actual[name]
            assert type_name in str(got_type), f"{table}.{name}: {got_type} ≠ {type_name}"
            assert got_nullable is nullable, f"{table}.{name}.nullable ≠ {nullable}"

    # PK составного ключа — у таблиц без суррогата.
    for table, pk in (
        ("plan_version_input", {"version_id", "declared_batch_id"}),
        ("plan_balance_snapshot", {"version_id", "period", "analytic_group_code"}),
    ):
        assert set(inspector.get_pk_constraint(table)["constrained_columns"]) == pk

    indexes = {ix["name"] for ix in inspector.get_indexes("plan_version")}
    assert {"ix_plan_version_capture", "ix_plan_version_identity"} <= indexes


def test_upgrade_invariants_reject_bad_rows(migrated_db) -> None:
    """UNIQUE/CHECK живут в схеме, а не только в коде: плохие строки отвергает СУБД."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _seed_operands(engine)

    with engine.begin() as connection:
        _insert_version(connection, 1)

    # CHECK статуса версии: «черновик»/«согласованный» — только.
    with pytest.raises(IntegrityError), engine.begin() as connection:
        _insert_version(connection, 2, status="archived")

    # UNIQUE ключа отправки: тот же client_ref — вторая версия невозможна.
    with pytest.raises(IntegrityError), engine.begin() as connection:
        _insert_version(connection, 3, client_ref="pv-1")

    # UNIQUE заголовка на версию строк: второй заголовок того же load_batch.
    with pytest.raises(IntegrityError), engine.begin() as connection:
        _insert_version(connection, 4, client_ref="pv-4")

    # Набор входов: дубль пары (version, батч) отвергнут PK.
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO plan_version_input (version_id, declared_batch_id)"
                " VALUES (1, 9)"
            )
        )
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO plan_version_input (version_id, declared_batch_id)"
                " VALUES (1, 9)"
            )
        )

    # Снимок сверки: дубль (месяц × группа) версии и чужой статус разборки.
    with engine.begin() as connection:
        _insert_snapshot(connection, 1)
    with pytest.raises(IntegrityError), engine.begin() as connection:
        _insert_snapshot(connection, 1, group="00002", disposition_status="closed")
    # Другая группа того же месяца — легально.
    with engine.begin() as connection:
        _insert_snapshot(connection, 1, group="00002")


# --- up-down-up и защита отката -------------------------------------------------------------


def test_upgrade_downgrade_upgrade_cycle(migrated_db) -> None:
    """Цикл на ПУСТОМ регистре: guard отката запрещает цикл при живых версиях."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _seed_operands(engine)

    command.downgrade(config, PREVIOUS)
    inspector = inspect(engine)
    assert not inspector.has_table("plan_version")
    assert not inspector.has_table("plan_version_input")
    assert not inspector.has_table("plan_balance_snapshot")

    command.upgrade(config, TARGET)
    with engine.begin() as connection:
        _insert_version(connection, 5, client_ref="pv-cycle")
        connection.execute(
            text(
                "INSERT INTO plan_version_input (version_id, declared_batch_id)"
                " VALUES (5, 9)"
            )
        )
        _insert_snapshot(connection, 5)


def test_downgrade_refuses_before_ddl_when_versions_exist(migrated_db) -> None:
    """Откат при живых версиях — отказ ДО DDL: схема остаётся накатанной (принцип III)."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _seed_operands(engine)
    with engine.begin() as connection:
        _insert_version(connection, 1)

    with pytest.raises(RuntimeError, match="plan_version содержит"):
        command.downgrade(config, PREVIOUS)

    # Отказ произошёл ДО любых DDL: таблицы на месте и данные живы.
    inspector = inspect(engine)
    assert inspector.has_table("plan_version")
    with engine.begin() as connection:
        count = connection.execute(text("SELECT COUNT(*) FROM plan_version")).scalar_one()
    assert count == 1


# --- компиляция под целевой диалект и суждение литералов (грабля F8.3) ----------------------


def test_check_literals_compile_under_mssql_dialect() -> None:
    compiled = str(
        sa.text(MIGRATION_0016.CHECK_VERSION_STATUS).compile(dialect=mssql.dialect())
    )
    assert "'draft'" in compiled and "'agreed'" in compiled
    compiled_disposition = str(
        sa.text(MIGRATION_0016.CHECK_DISPOSITION_STATUS).compile(dialect=mssql.dialect())
    )
    assert "'open'" in compiled_disposition and "'resolved'" in compiled_disposition


def test_create_table_compiles_under_mssql_dialect() -> None:
    """DDL моделей (типы с вариантами MS SQL) компилируется под целевой диалект."""
    for table in (
        PlanVersion.__table__,
        PlanVersionInput.__table__,
        PlanBalanceSnapshot.__table__,
    ):
        ddl = str(CreateTable(table).compile(dialect=mssql.dialect()))
        if table.name == "plan_version":
            assert "DATETIME2" in ddl, "created_at обязан быть DATETIME2"


def test_model_literals_match_migration() -> None:
    """Сведение литералов: CHECK/UNIQUE/индексы в моделях и миграции — одни и те же."""
    checks = {
        c.name: str(c.sqltext.compile())
        for c in PlanVersion.__table__.constraints
        if isinstance(c, sa.CheckConstraint)
    }
    assert checks.get("ck_plan_version_status") == MIGRATION_0016.CHECK_VERSION_STATUS
    snapshot_checks = {
        c.name: str(c.sqltext.compile())
        for c in PlanBalanceSnapshot.__table__.constraints
        if isinstance(c, sa.CheckConstraint)
    }
    assert (
        snapshot_checks.get("ck_plan_balance_snapshot_status")
        == MIGRATION_0016.CHECK_DISPOSITION_STATUS
    )

    # UNIQUE — тот же состав колонок.
    unique = {
        c.name: tuple(c.columns.keys())
        for c in PlanVersion.__table__.constraints
        if isinstance(c, sa.UniqueConstraint)
    }
    assert unique.get("uq_plan_version_load_batch") == ("load_batch_id",)
    assert unique.get("uq_plan_version_client_ref") == ("client_ref",)

    # Индексы — те же составы.
    def index_columns(table, name: str) -> tuple[str, ...] | None:
        for ix in table.indexes:
            if ix.name == name:
                return tuple(ix.columns.keys())
        return None

    assert index_columns(PlanVersion.__table__, "ix_plan_version_capture") == (
        "capture_id",
    )
    assert index_columns(PlanVersion.__table__, "ix_plan_version_identity") == (
        "plan_identity",
    )

    # Пределы полей — синхронны коду приёма (screen_version._parse_text).
    from app.planning import screen_version

    columns = {c.name: c for c in PlanVersion.__table__.columns}
    assert columns["client_ref"].type.length == screen_version.CLIENT_REF_MAX
    assert columns["plan_identity"].type.length == screen_version.IDENTITY_MAX
    assert columns["comment"].type.length == screen_version.COMMENT_MAX
    assert columns["created_by"].type.length == screen_version.LOADED_BY_MAX
