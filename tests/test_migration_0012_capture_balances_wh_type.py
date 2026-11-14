"""Миграция 0012 — пустой `wh_type` у balances как NULL (F17.1).

Тот же канон, что `test_migration_0011_capture_balances.py`: приём строки balances с NULL
`wh_type` до/после миграции, регресс остальных условий CHECK (ветки `summary`/`detail` и
прочие требования ветки `balances` — без изменений), `upgrade → downgrade → upgrade` на
непустых таблицах, отказ отката ДО изменения схемы при живых NULL-строках (принцип III),
компиляция DDL/CHECK под целевой диалект (SQLite его не воспроизводит) и сведение литералов
CHECK `db.models` ↔ миграция ↔ прежняя ревизия (грабля F8.3).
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
from sqlalchemy import CheckConstraint, create_engine, text
from sqlalchemy.dialects import mssql
from sqlalchemy.exc import IntegrityError

from db.models import CaptureRow

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSIONS_DIR = REPO_ROOT / "migrations" / "versions"


def _load(filename: str) -> ModuleType:
    path = VERSIONS_DIR / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MIGRATION_0011 = _load("0011_capture_balances.py")
MIGRATION_0012 = _load("0012_capture_balances_wh_type.py")

TARGET = MIGRATION_0012.revision
PREVIOUS = MIGRATION_0011.revision
CHECK_CONSTRAINT_NAME = "ck_capture_row_grain_matches_references"


@pytest.fixture
def migrated_db(tmp_path, monkeypatch):
    db_path = tmp_path / "capture_wh_type_migration.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    yield config, engine
    engine.dispose()


# --- фикстура: БД на ревизии 0011 с версиями всех трёх зерн -------------------------------


def _insert_batch(connection, capture_id: int, grain: str, *, as_of: str) -> None:
    connection.execute(
        text(
            "INSERT INTO capture_batch (capture_id, as_of, grain, fingerprint, row_count,"
            " checksum_qty_pcs, checksum_mass_g, status, loaded_at, loaded_by) VALUES"
            " (:capture_id, :as_of, :grain, :fingerprint, 3, '3.000', '7.500',"
            " 'accepted', :as_of, 'finplan-job@karatov.co')"
        ),
        {
            "capture_id": capture_id,
            "as_of": as_of,
            "grain": grain,
            "fingerprint": f"{capture_id:064x}",
        },
    )


def _row_values(capture_id: int, row_no: int, grain: str, **overrides) -> dict:
    values = {
        "capture_id": capture_id,
        "row_no": row_no,
        "grain": grain,
        "period": date(2026, 11, 12).isoformat(),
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
        "series_ref": None,
        "warehouse_ref": None,
        "warehouse_rest_ref": None,
        "wh_type": None,
        "wh_type_rest": None,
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
    values.update(overrides)
    return values


def _balances_values(capture_id: int, row_no: int, **overrides) -> dict:
    """Корректная форма balances: измерения NULL, ссылки заполнены; `wh_type` — по вызову
    (с 0012 NULL законен — F17.1), `wh_type_rest` — NULL (законен ещё с 0011)."""
    sentinel = bytes(16).hex()
    values = _row_values(capture_id, row_no, "balances")
    values.update(
        {
            "channel": None,
            "analytic_group_code": None,
            "analytic_group_name": None,
            "source_code": "Пути",
            "mass_fine_g": None,
            "nomenclature_ref": sentinel,
            "series_ref": sentinel,
            "warehouse_ref": sentinel,
            "warehouse_rest_ref": sentinel,
            "wh_type": "Розничное подразделение",
            "wh_type_rest": None,
        }
    )
    values.update(overrides)
    return values


def _insert_one(connection, values: dict) -> None:
    columns = list(values)
    placeholders = ", ".join(f":{c}" for c in columns)
    connection.execute(
        text(f"INSERT INTO capture_row ({', '.join(columns)}) VALUES ({placeholders})"), values
    )


def _seed_at_0011(engine, config) -> int:
    """Три версии (summary/detail/balances с заполненным wh_type) на ревизии 0011.

    Строки balances здесь проходят и прежний CHECK — база для up-down-up без guard-отказа.
    """
    command.upgrade(config, PREVIOUS)
    with engine.begin() as connection:
        _insert_batch(connection, 1, "summary", as_of="2026-08-19 08:57:38.000000")
        _insert_one(connection, _row_values(1, 1, "summary"))
        _insert_batch(connection, 2, "detail", as_of="2026-08-25 08:59:55.000000")
        _insert_one(connection, _row_values(2, 1, "detail"))
        _insert_batch(connection, 3, "balances", as_of="2026-11-12 06:01:17.000000")
        _insert_one(connection, _balances_values(3, 1))
    return 3


# --- upgrade ------------------------------------------------------------------------------


def test_upgrade_accepts_null_wh_type_after_rejecting_it_before(migrated_db) -> None:
    """Клетка F17.1 ровно одна: на 0011 строка balances с NULL `wh_type` отвергается
    CHECK-инвариантом, на 0012 — принимается."""
    config, engine = migrated_db
    balances_id = _seed_at_0011(engine, config)

    with pytest.raises(IntegrityError), engine.begin() as connection:
        _insert_one(connection, _balances_values(balances_id, 2, wh_type=None))

    command.upgrade(config, TARGET)

    with engine.begin() as connection:
        _insert_one(connection, _balances_values(balances_id, 2, wh_type=None))
        nulls = connection.execute(
            text("SELECT COUNT(*) FROM capture_row WHERE grain = 'balances' AND wh_type IS NULL")
        ).scalar_one()
    assert nulls == 1


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"channel": "Розница"}, id="channel_filled"),
        pytest.param({"analytic_group_code": "00001"}, id="group_code_filled"),
        pytest.param({"mass_fine_g": "1.000"}, id="measure_filled"),
        pytest.param({"series_ref": None}, id="series_ref_null"),
        pytest.param({"nomenclature_ref": None}, id="nomenclature_ref_null"),
        pytest.param({"request_ref": bytes(16).hex()}, id="detail_ref_filled"),
    ],
)
def test_check_keeps_other_balances_rules(migrated_db, overrides) -> None:
    """Регресс: снят ТОЛЬКО `wh_type IS NOT NULL`; остальные требования ветки balances
    («гарантия не меняется ни на бит», §6.1 ТЗ) работают как прежде."""
    config, engine = migrated_db
    balances_id = _seed_at_0011(engine, config)
    command.upgrade(config, TARGET)

    with engine.begin() as connection:
        _insert_one(connection, _balances_values(balances_id, 2, wh_type=None))  # новая клетка
    with pytest.raises(IntegrityError), engine.begin() as connection:
        _insert_one(connection, _balances_values(balances_id, 3, **overrides))


def test_check_keeps_previous_rules_for_summary_and_detail(migrated_db) -> None:
    """Регресс: ветви прежних зерн не изменились — summary с заполненной ссылкой и detail
    с пустой отвергаются ровно как до F17.1."""
    config, engine = migrated_db
    _seed_at_0011(engine, config)
    command.upgrade(config, TARGET)

    with pytest.raises(IntegrityError), engine.begin() as connection:
        _insert_one(connection, _row_values(1, 99, "summary", request_ref=bytes(16).hex()))
    with pytest.raises(IntegrityError), engine.begin() as connection:
        _insert_one(connection, _row_values(2, 99, "detail", plan_ref=None))


# --- обратимость и guard -----------------------------------------------------------------


def test_migration_is_reversible(migrated_db) -> None:
    """Up-down-up на непустых таблицах: строки всех трёх зерн живы, требование после
    отката восстановлено, повторный upgrade возвращает приём NULL `wh_type`."""
    config, engine = migrated_db
    _seed_at_0011(engine, config)

    command.upgrade(config, TARGET)
    command.downgrade(config, PREVIOUS)

    with pytest.raises(IntegrityError), engine.begin() as connection:
        _insert_one(connection, _balances_values(3, 2, wh_type=None))

    command.upgrade(config, TARGET)
    with engine.begin() as connection:
        _insert_one(connection, _balances_values(3, 2, wh_type=None))
        total = connection.execute(text("SELECT COUNT(*) FROM capture_row")).scalar_one()
    assert total == 4, "миграции не должны терять строки — меняется только инвариант"


def test_downgrade_refuses_when_null_wh_type_rows_exist(migrated_db) -> None:
    """Живые NULL-строки делают откат невыполнимым (WITH CHECK отверг бы их посреди DDL) —
    отказ ДО изменения схемы, а не падение посреди неё (принцип III)."""
    config, engine = migrated_db
    balances_id = _seed_at_0011(engine, config)
    command.upgrade(config, TARGET)
    with engine.begin() as connection:
        _insert_one(connection, _balances_values(balances_id, 2, wh_type=None))

    with pytest.raises(RuntimeError, match="wh_type"):
        command.downgrade(config, PREVIOUS)

    # Схема осталась на 0012: приём NULL-строки по-прежнему работает — отказ был до DDL.
    with engine.begin() as connection:
        _insert_one(connection, _balances_values(balances_id, 3, wh_type=None))


# --- целевой диалект (SQLite его не воспроизводит) ---------------------------------------


def test_check_condition_compiles_under_mssql_dialect() -> None:
    compiled = str(sa.text(MIGRATION_0012.CHECK_CONDITION).compile(dialect=mssql.dialect()))
    for branch in ("grain = 'summary'", "grain = 'detail'", "grain = 'balances'"):
        assert branch in compiled
    assert "wh_type IS NOT NULL" not in compiled

    previous = str(
        sa.text(MIGRATION_0012.CHECK_CONDITION_PREVIOUS).compile(dialect=mssql.dialect())
    )
    assert "wh_type IS NOT NULL" in previous


def test_replacement_ddl_compiles_under_mssql_dialect() -> None:
    """Исполняемая инструкция целиком (а не только текст предиката) компилируется под
    MS SQL: замена инварианта обязана валидировать уже лежащие строки (`WITH CHECK`)."""
    for condition in (MIGRATION_0012.CHECK_CONDITION, MIGRATION_0012.CHECK_CONDITION_PREVIOUS):
        ddl = (
            f"ALTER TABLE capture_row WITH CHECK ADD CONSTRAINT "
            f"{CHECK_CONSTRAINT_NAME} CHECK ({condition})"
        )
        compiled = str(sa.text(ddl).compile(dialect=mssql.dialect()))
        assert "WITH CHECK" in compiled
        assert CHECK_CONSTRAINT_NAME in compiled


# --- сведение литералов (грабля F8.3: models ↔ миграция ↔ прежняя ревизия) ---------------


def _models_check_text() -> str:
    constraint = next(
        c
        for c in CaptureRow.__table__.constraints
        if isinstance(c, CheckConstraint) and c.name == CHECK_CONSTRAINT_NAME
    )
    return str(constraint.sqltext)


def test_check_literal_matches_models() -> None:
    """`db.models` и миграция обязаны нести ОДИН текст инварианта: модель строит схему
    тестов, миграция — схему боевой БД; расхождение ловится только здесь."""
    assert _models_check_text() == MIGRATION_0012.CHECK_CONDITION


def test_models_check_compiles_under_mssql_dialect() -> None:
    ddl = str(
        sa.schema.CreateTable(CaptureRow.__table__).compile(dialect=mssql.dialect())
    )
    assert MIGRATION_0012.CHECK_CONDITION in ddl


def test_downgrade_literal_is_verbatim_0011() -> None:
    """Downgrade возвращает прежний текст ДОСЛОВНО; новое условие отличается от прежнего
    ровно одной снятой клеткой `wh_type` — и ни символом больше."""
    assert MIGRATION_0012.CHECK_CONDITION_PREVIOUS == MIGRATION_0011.CHECK_CONDITION
    reduced = MIGRATION_0011.CHECK_CONDITION.replace(" AND wh_type IS NOT NULL", "")
    assert reduced == MIGRATION_0012.CHECK_CONDITION


def test_0012_follows_0011() -> None:
    assert MIGRATION_0012.down_revision == MIGRATION_0011.revision
