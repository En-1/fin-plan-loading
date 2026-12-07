"""Миграция 0013 — регистр объявленных входов: три таблицы ядра (Ш6.1, фича 019).

Тот же канон, что `test_migration_0012_capture_balances_wh_type.py`: структура после
`upgrade` (колонки/типы/nullable, UNIQUE, CHECK, индексы), инварианты живут
(дубль ключа/отрицательная масса/чужой origin отвергаются), `upgrade → downgrade →
upgrade` на чистой базе, отказ отката ДО изменения схемы при живых строках (принцип III,
канон 0011), компиляция DDL/CHECK под целевой диалект (SQLite его не воспроизводит) и
суждение литералов `db.models` ↔ миграция (грабля F8.3: пока миграция — единственный
источник боевой схемы, расхождение ловится здесь).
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

from db.models import DeclaredInputAudit, DeclaredInputBatch, DeclaredInputRow

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSIONS_DIR = REPO_ROOT / "migrations" / "versions"


def _load(filename: str) -> ModuleType:
    path = VERSIONS_DIR / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MIGRATION_0013 = _load("0013_declared_inputs.py")

TARGET = MIGRATION_0013.revision
PREVIOUS = "0012_capture_balances_wh_type"

PERIOD = date(2026, 12, 1)


@pytest.fixture
def migrated_db(tmp_path, monkeypatch):
    db_path = tmp_path / "declared_inputs_migration.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    yield config, engine
    engine.dispose()


def _seed_operands(engine) -> tuple[int, int]:
    """FK-операнды (слепок, версия плана) на ревизии 0012.

    Справочники НЕ сеем: сиды 0002 уже несут `dict_plan_direction` («Розница», …) и
    `dict_analytic_group` («00001» Бриллианты, …) — используем их. Прямые INSERT, а
    не ORM: база живёт своей схемой, модели честнее не трогать до собственных
    проверок суждения.
    """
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


def _insert_audit(connection, batch_id: int, **overrides) -> None:
    values = {
        "batch_id": batch_id,
        "period": PERIOD.isoformat(),
        "request_period": PERIOD.isoformat(),
        "direction_code": "Розница",
        "analytic_group_code": "00001",
        "old_mass_g": None,
        "new_mass_g": "1500.000",
        "external_ref": "письмо №58",
        "reverts_batch_id": None,
        "loaded_at": "2026-11-17 15:00:00",
        "loaded_by": "op@karatov.co",
    }
    values.update(overrides)
    columns = list(values)
    placeholders = ", ".join(f":{c}" for c in columns)
    connection.execute(
        text(
            f"INSERT INTO declared_input_audit ({', '.join(columns)})"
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
            "declared_input_batch",
            [
                ("id", "INTEGER", False),
                ("client_ref", "VARCHAR", False),
                ("row_count", "INTEGER", False),
                ("status", "VARCHAR", False),
                ("loaded_at", "DATETIME", False),
                ("loaded_by", "VARCHAR", False),
            ],
        ),
        (
            "declared_input_row",
            [
                ("batch_id", "INTEGER", False),
                ("row_no", "INTEGER", False),
                ("period", "DATE", False),
                ("request_period", "DATE", False),
                ("direction_code", "VARCHAR", False),
                ("analytic_group_code", "VARCHAR", False),
                ("mass_g", "NUMERIC(18, 3)", False),
                ("origin", "VARCHAR", False),
                ("capture_id", "INTEGER", False),
                ("load_batch_id", "INTEGER", False),
            ],
        ),
        (
            "declared_input_audit",
            [
                ("id", "INTEGER", False),
                ("batch_id", "INTEGER", False),
                ("period", "DATE", False),
                ("request_period", "DATE", False),
                ("direction_code", "VARCHAR", False),
                ("analytic_group_code", "VARCHAR", False),
                ("old_mass_g", "NUMERIC(18, 3)", True),
                ("new_mass_g", "NUMERIC(18, 3)", False),
                ("external_ref", "VARCHAR", False),
                ("reverts_batch_id", "INTEGER", True),
                ("loaded_at", "DATETIME", False),
                ("loaded_by", "VARCHAR", False),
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

    indexes = {ix["name"] for ix in inspector.get_indexes("declared_input_row")}
    assert {"ix_declared_input_row_key", "ix_declared_input_row_batch"} <= indexes
    indexes_audit = {ix["name"] for ix in inspector.get_indexes("declared_input_audit")}
    assert {"ix_declared_input_audit_key", "ix_declared_input_audit_batch"} <= indexes_audit
    indexes_batch = {ix["name"] for ix in inspector.get_indexes("declared_input_batch")}
    assert "ix_declared_input_batch_loaded_at" in indexes_batch


def test_upgrade_invariants_reject_bad_rows(migrated_db) -> None:
    """UNIQUE/CHECK живут в схеме, а не только в коде: плохие строки отвергает СУБД."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    capture_id, load_batch_id = _seed_operands(engine)

    with engine.begin() as connection:
        _insert_batch(connection, 1, "qs-001")

    # CHECK: отрицательная масса и чужой origin.
    for overrides in ({"mass_g": "-0.001"}, {"origin": "divine"}):
        with pytest.raises(IntegrityError), engine.begin() as connection:
            _insert_row(connection, 1, **overrides)

    # UNIQUE полного ключа в версии: дубль (включая вторую ось) отвергнут.
    with engine.begin() as connection:
        _insert_row(connection, 1)
    with pytest.raises(IntegrityError), engine.begin() as connection:
        _insert_row(connection, 1)
    # Другая вторая ось — легально: перенос ≠ корректировка.
    with engine.begin() as connection:
        _insert_row(
            connection, 1, row_no=2, request_period=date(2026, 11, 1).isoformat()
        )

    # UNIQUE client_ref на заголовке.
    with pytest.raises(IntegrityError), engine.begin() as connection:
        _insert_batch(connection, 2, "qs-001")

    # Аудит: old_mass_g NULL законен (первая правка), NOT NULL — остальное.
    with engine.begin() as connection:
        _insert_audit(connection, 1)


# --- up-down-up и защита отката -------------------------------------------------------------


def test_upgrade_downgrade_upgrade_cycle(migrated_db) -> None:
    """Цикл на ПУСТОМ регистре: guard отката запрещает цикл при живых строках
    (см. тест ниже), поэтому данные вносятся после финального upgrade."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _seed_operands(engine)

    command.downgrade(config, PREVIOUS)
    assert not inspect(engine).has_table("declared_input_batch")
    assert not inspect(engine).has_table("declared_input_row")
    assert not inspect(engine).has_table("declared_input_audit")

    command.upgrade(config, TARGET)
    # После повторного upgrade вставка работает, история ушла с downgrade-ом.
    with engine.begin() as connection:
        _insert_batch(connection, 5, "qs-cycle-2")
        _insert_row(connection, 5)
        _insert_audit(connection, 5)


def test_downgrade_refuses_before_ddl_when_register_has_rows(migrated_db) -> None:
    """Откат при живых строках — отказ ДО DDL: схема остаётся накатанной (принцип III)."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _seed_operands(engine)
    with engine.begin() as connection:
        _insert_batch(connection, 1, "qs-guard")
        _insert_row(connection, 1)
        _insert_audit(connection, 1)

    with pytest.raises(RuntimeError, match="живой регистр"):
        command.downgrade(config, PREVIOUS)

    # Отказ произошёл ДО любых DDL: таблицы на месте и данные живы.
    inspector = inspect(engine)
    assert inspector.has_table("declared_input_batch")
    with engine.begin() as connection:
        count = connection.execute(
            text("SELECT COUNT(*) FROM declared_input_row")
        ).scalar_one()
    assert count == 1


# --- компиляция под целевой диалект и суждение литералов (грабля F8.3) ----------------------


def test_check_literals_compile_under_mssql_dialect() -> None:
    compiled = str(
        sa.text(MIGRATION_0013.CHECK_MASS_NON_NEGATIVE).compile(dialect=mssql.dialect())
    )
    assert "mass_g" in compiled
    compiled_origin = str(
        sa.text(MIGRATION_0013.CHECK_ORIGIN).compile(dialect=mssql.dialect())
    )
    assert "'manual'" in compiled_origin and "'calculated'" in compiled_origin


def test_create_table_compiles_under_mssql_dialect() -> None:
    """DDL моделей (типы с вариантами MS SQL) компилируется под целевой диалект."""
    for table in (
        DeclaredInputBatch.__table__,
        DeclaredInputRow.__table__,
        DeclaredInputAudit.__table__,
    ):
        ddl = str(CreateTable(table).compile(dialect=mssql.dialect()))
        if table.name != "declared_input_row":  # loaded_at — у заголовка и аудита
            assert "DATETIME2" in ddl, f"{table.name}: loaded_at обязан быть DATETIME2"
        assert "NUMERIC(18, 3)" in ddl or table.name == "declared_input_batch"


def test_model_literals_match_migration() -> None:
    """Сведение литералов: CHECK/UNIQUE/индексы в моделях и миграции — одни и те же.

    Пока миграция — единственный источник боевой схемы, любое расхождение молча
    расходило бы тестовую и боевую БД (грабля F8.3). Сверка по ИМЕНАМ констрейнтов и
    СОСТАВАМ колонок.
    """
    # CHECK-литералы — дословно. Владелец инварианта массы — ГОЛОВНАЯ ревизия
    # (0018 заменила CHECK знака; канон 0017: пиннинг моделей на исторической
    # ревизии краснел бы от каждой следующей замены) — сведение в тесте 0018.
    row_args = DeclaredInputRow.__table__
    checks = {
        c.name: sqlalchemy_expr_to_str(c.sqltext) for c in row_args.constraints if isinstance(c, sa.CheckConstraint)
    }
    assert checks.get("ck_declared_input_row_origin") == MIGRATION_0013.CHECK_ORIGIN

    # UNIQUE полного ключа строки — тот же состав колонок.
    unique = {
        c.name: tuple(c.columns.keys())
        for t in (DeclaredInputBatch.__table__, DeclaredInputRow.__table__)
        for c in t.constraints
        if isinstance(c, sa.UniqueConstraint)
    }
    assert unique.get("uq_declared_input_batch_client_ref") == ("client_ref",)
    assert unique.get("uq_declared_input_row_key") == (
        "batch_id",
        "period",
        "request_period",
        "direction_code",
        "analytic_group_code",
    )

    # Индексы — те же составы.
    def index_columns(table, name: str) -> tuple[str, ...] | None:
        for ix in table.indexes:
            if ix.name == name:
                return tuple(ix.columns.keys())
        return None

    assert index_columns(DeclaredInputRow.__table__, "ix_declared_input_row_key") == (
        "period",
        "request_period",
        "direction_code",
        "analytic_group_code",
        "batch_id",
    )
    assert index_columns(DeclaredInputAudit.__table__, "ix_declared_input_audit_key") == (
        "period",
        "request_period",
        "direction_code",
        "analytic_group_code",
        "batch_id",
    )

    # Тип меры — тот же в модели и миграции (NUMERIC(18,3), 3 знака — часть контракта).
    mass = DeclaredInputRow.__table__.c.mass_g.type
    assert isinstance(mass, sa.Numeric)
    assert mass.precision == 18 and mass.scale == 3


def sqlalchemy_expr_to_str(expr) -> str:
    """Каноническая строка выражения CHECK для сравнения с литералом миграции."""
    return str(expr.compile())
