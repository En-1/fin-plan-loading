"""Миграция 0011 — приём зерна `balances` (F17).

Прогон `upgrade → downgrade → upgrade` на непустых таблицах (принцип V), форма строк трёх
зерн по расширенному CHECK (принять корректные, отвергнуть битые — включая регресс ветвей
`summary`/`detail`), отказ отката при живых данных balances ДО изменения схемы (принцип III)
и компиляция новых DDL/текста CHECK под целевой диалект — SQLite его не воспроизводит
(`docs/pitfalls.md`), тот же канон, что `test_migration_0009/0010_*.py`.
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

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSIONS_DIR = REPO_ROOT / "migrations" / "versions"


def _load(filename: str) -> ModuleType:
    path = VERSIONS_DIR / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MIGRATION_0010 = _load("0010_capture_mass_fine.py")
MIGRATION_0011 = _load("0011_capture_balances.py")

TARGET = MIGRATION_0011.revision
PREVIOUS = MIGRATION_0010.revision

NEW_COLUMNS = ("series_ref", "warehouse_ref", "warehouse_rest_ref", "wh_type", "wh_type_rest")
RELAXED_COLUMNS = ("channel", "analytic_group_code", "analytic_group_name")


@pytest.fixture
def migrated_db(tmp_path, monkeypatch):
    db_path = tmp_path / "capture_balances_migration.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    yield config, engine
    engine.dispose()


# --- фикстура: БД на ревизии 0010 с версиями обеих гранулярностей -------------------------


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


def _balances_values(capture_id: int, row_no: int, grain: str = "balances", **overrides) -> dict:
    """Корректная форма balances: измерения NULL, ссылки и wh_type заполнены."""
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


def _insert_rows(
    connection, capture_id: int, grain: str, count: int, *, include_new_columns: bool = False
) -> None:
    builder = _balances_values if grain == "balances" else _row_values
    drop = () if include_new_columns else NEW_COLUMNS
    columns = [c for c in builder(capture_id, 1, grain) if c not in drop]
    placeholders = ", ".join(f":{c}" for c in columns)
    stmt = text(f"INSERT INTO capture_row ({', '.join(columns)}) VALUES ({placeholders})")
    rows = [builder(capture_id, row_no, grain) for row_no in range(1, count + 1)]
    connection.execute(stmt, [{c: row[c] for c in columns} for row in rows])


def _seed_at_0010(engine, config) -> None:
    command.upgrade(config, PREVIOUS)
    with engine.begin() as connection:
        _insert_batch(connection, 1, "summary", as_of="2026-08-19 08:57:38.000000")
        _insert_rows(connection, 1, "summary", 3)
        _insert_batch(connection, 2, "detail", as_of="2026-08-25 08:59:55.000000")
        _insert_rows(connection, 2, "detail", 3)


def _columns(engine, table: str) -> dict:
    return {c["name"]: c for c in inspect(engine).get_columns(table)}


# --- upgrade ------------------------------------------------------------------------------


def test_upgrade_adds_five_nullable_columns_without_backfill(migrated_db) -> None:
    config, engine = migrated_db
    _seed_at_0010(engine, config)

    command.upgrade(config, TARGET)

    row_columns = _columns(engine, "capture_row")
    for column in NEW_COLUMNS:
        assert column in row_columns, f"колонка {column} отсутствует после upgrade"
        assert row_columns[column]["nullable"], f"колонка {column} обязана быть nullable"

    with engine.connect() as connection:
        values = connection.execute(
            text("SELECT series_ref, wh_type FROM capture_row")
        ).all()
    # Бэкфилла нет: NULL у всех существующих строк (законное «колонки не существовало»).
    assert values == [(None, None)] * 6


def test_upgrade_relaxes_channel_and_analytics(migrated_db) -> None:
    config, engine = migrated_db
    _seed_at_0010(engine, config)

    command.upgrade(config, TARGET)

    row_columns = _columns(engine, "capture_row")
    for column in RELAXED_COLUMNS:
        assert row_columns[column]["nullable"], f"{column} обязана стать nullable (F17)"


# --- форма строк по расширенному CHECK ----------------------------------------------------


def test_check_accepts_well_formed_rows_of_all_three_grains(migrated_db) -> None:
    config, engine = migrated_db
    _seed_at_0010(engine, config)
    command.upgrade(config, TARGET)

    with engine.begin() as connection:
        _insert_batch(connection, 3, "balances", as_of="2026-11-12 06:01:17.000000")
        _insert_rows(connection, 3, "balances", 2, include_new_columns=True)

    with engine.connect() as connection:
        total = connection.execute(text("SELECT COUNT(*) FROM capture_row")).scalar_one()
    assert total == 8  # 3 summary + 3 detail + 2 balances — корректные формы проходят


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"channel": "Розница"}, id="channel_filled"),
        pytest.param({"analytic_group_code": "00001"}, id="group_code_filled"),
        pytest.param({"analytic_group_name": "Бриллианты"}, id="group_name_filled"),
        pytest.param({"mass_fine_g": "1.000"}, id="measure_filled"),
        pytest.param({"wh_type": None}, id="wh_type_null"),
        pytest.param({"series_ref": None}, id="series_ref_null"),
        pytest.param({"warehouse_rest_ref": None}, id="warehouse_rest_ref_null"),
        pytest.param({"nomenclature_ref": None}, id="nomenclature_ref_null"),
        pytest.param({"request_ref": bytes(16).hex()}, id="detail_ref_filled"),
        pytest.param({"plan_type_name": "Ручной запуск"}, id="detail_name_filled"),
    ],
)
def test_check_rejects_malformed_balances_rows(migrated_db, overrides) -> None:
    config, engine = migrated_db
    _seed_at_0010(engine, config)
    command.upgrade(config, TARGET)

    with engine.begin() as connection:
        _insert_batch(connection, 3, "balances", as_of="2026-11-12 06:01:17.000000")
    values = _balances_values(3, 1, **overrides)
    columns = list(values)
    placeholders = ", ".join(f":{c}" for c in columns)
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
                text(f"INSERT INTO capture_row ({', '.join(columns)}) VALUES ({placeholders})"),
                values,
            )


def test_check_keeps_previous_rules_for_summary_and_detail(migrated_db) -> None:
    """Регресс: ветви прежних зерн не изменились — summary с заполненной ссылкой и detail
    с пустой отвергаются ровно как до F17 («гарантия не меняется ни на бит», §6.1 ТЗ)."""
    config, engine = migrated_db
    _seed_at_0010(engine, config)
    command.upgrade(config, TARGET)

    for grain, overrides in (
        ("summary", {"request_ref": bytes(16).hex()}),
        ("detail", {"plan_ref": None}),
    ):
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(
                    text(
                        "INSERT INTO capture_row (capture_id, row_no, grain, period, channel,"
                        " analytic_group_code, analytic_group_name, source_code,"
                        " contract_type_d, use_flag, qty_pcs, mass_g, request_ref, request_name,"
                        " plan_ref, plan_name, cw_ref, cw_name, nomenclature_ref, plan_type_name)"
                        " VALUES (1, 99, :grain, '2026-09-01', 'Розница', '00001',"
                        " 'Бриллианты', 'ФактПлан', 0, 1, '1.000', '2.500', :request_ref, '',"
                        " :plan_ref, '', :cw_ref, '', :nomenclature_ref, '')"
                    ),
                    _row_values(1, 99, grain, **overrides),
                )


# --- обратимость и guard -------------------------------------------------------------------


def test_migration_is_reversible(migrated_db) -> None:
    config, engine = migrated_db
    _seed_at_0010(engine, config)

    command.upgrade(config, TARGET)
    command.downgrade(config, PREVIOUS)

    row_columns = _columns(engine, "capture_row")
    for column in NEW_COLUMNS:
        assert column not in row_columns
    for column in RELAXED_COLUMNS:
        assert not row_columns[column]["nullable"], f"{column} восстанавливает NOT NULL"
    with engine.connect() as connection:
        total = connection.execute(text("SELECT COUNT(*) FROM capture_row")).scalar_one()
    assert total == 6, "откат не должен терять строки — только новые колонки"

    command.upgrade(config, TARGET)
    row_columns = _columns(engine, "capture_row")
    for column in NEW_COLUMNS:
        assert column in row_columns and row_columns[column]["nullable"]
    with engine.connect() as connection:
        total = connection.execute(text("SELECT COUNT(*) FROM capture_row")).scalar_one()
    assert total == 6


def test_downgrade_refuses_when_balances_rows_exist(migrated_db) -> None:
    """Живые строки balances делают откат невыполнимым (NOT NULL на channel) — отказ ДО
    изменения схемы, а не падение посреди неё (принцип III)."""
    config, engine = migrated_db
    _seed_at_0010(engine, config)
    command.upgrade(config, TARGET)
    with engine.begin() as connection:
        _insert_batch(connection, 3, "balances", as_of="2026-11-12 06:01:17.000000")
        _insert_rows(connection, 3, "balances", 1, include_new_columns=True)

    with pytest.raises(RuntimeError, match="grain='balances'"):
        command.downgrade(config, PREVIOUS)
    row_columns = _columns(engine, "capture_row")
    for column in NEW_COLUMNS:
        assert column in row_columns, "схема осталась накатанной — отказ до DDL, не после"


def test_downgrade_refuses_when_new_columns_are_filled(migrated_db) -> None:
    config, engine = migrated_db
    _seed_at_0010(engine, config)
    command.upgrade(config, TARGET)
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE capture_row SET wh_type = 'Оптовое подразделение' WHERE row_no = 1")
        )

    with pytest.raises(RuntimeError, match="capture_row.wh_type"):
        command.downgrade(config, PREVIOUS)


# --- целевой диалект (SQLite его не воспроизводит) ----------------------------------------


def test_check_condition_compiles_under_mssql_dialect() -> None:
    compiled = str(sa.text(MIGRATION_0011.CHECK_CONDITION).compile(dialect=mssql.dialect()))
    for branch in ("grain = 'summary'", "grain = 'detail'", "grain = 'balances'"):
        assert branch in compiled
    assert "wh_type IS NOT NULL" in compiled


def test_new_column_ddl_compiles_under_mssql_dialect() -> None:
    from sqlalchemy.schema import CreateColumn

    def _ddl(name: str, type_) -> str:
        # mssql-диалект генерирует DDL только для колонок, привязанных к таблице.
        table = sa.Table("probe", sa.MetaData(), sa.Column(name, type_))
        return str(CreateColumn(table.c[name]).compile(dialect=mssql.dialect()))

    for name in ("series_ref", "warehouse_ref", "warehouse_rest_ref"):
        compiled = _ddl(name, MIGRATION_0011._REF_16)
        assert compiled.startswith(f"{name} BINARY(16)"), f"реальный диалект дал {compiled!r}"
    for name in ("wh_type", "wh_type_rest"):
        compiled = _ddl(name, sa.Unicode(30))
        assert compiled.startswith(f"{name} NVARCHAR(30)"), f"реальный диалект дал {compiled!r}"


def test_0011_follows_0010() -> None:
    assert MIGRATION_0011.down_revision == MIGRATION_0010.revision
