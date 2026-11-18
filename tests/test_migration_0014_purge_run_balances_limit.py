"""Миграция 0014 — `capture_purge_run.balances_limit` (Ш6.2/Б, бэклог окна 017).

Канон `test_migration_0013_declared_inputs.py`, образец добавления колонок —
`test_migration_0004_capture.py` (`test_load_batch_gains_exactly_two_optional_columns`,
`test_upgrade_preserves_existing_plan_versions`): структура после `upgrade`
(колонка/тип/nullable), `upgrade → downgrade → upgrade`, существующие прогоны не
задеты (новая колонка — NULL, бэкфилла нет), отказ отката ДО изменения схемы при
живых значениях (принцип III, канон 0011/0013), компиляция типа под целевой
диалект и тройная сверка литералов миграция ↔ модель (грабля F8.3: пока миграция —
единственный источник боевой схемы, расхождение ловится здесь, а не на бою).

SQLite вместо MS SQL — вынужденно (контейнеры на хосте недоступны); зелёный SQLite
миграционным поведением на боевой схеме не является (деплой + приёмка).
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.dialects import mssql

from db.models import CapturePurgeRun

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSIONS_DIR = REPO_ROOT / "migrations" / "versions"


def _load(filename: str) -> ModuleType:
    path = VERSIONS_DIR / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MIGRATION_0014 = _load("0014_purge_run_balances_limit.py")

TARGET = MIGRATION_0014.revision
PREVIOUS = "0013_declared_inputs"

TABLE = MIGRATION_0014.TABLE_NAME
COLUMN = MIGRATION_0014.COLUMN_NAME

#: Прогон на журнале. `started_at` задаётся ЯВНО: дефолт `(SYSDATETIME())` на SQLite —
#: неизвестная функция (грабля F2, канон `test_migration_0004._insert_plan_version`).
_RUN_INSERT = (
    f"INSERT INTO {TABLE} (operation, mode, started_at, requested_by, chunk_rows)"
    " VALUES ('retention', 'real', '2026-11-18 06:00:00', 'user@karatov.co', 5000)"
)


@pytest.fixture
def migrated_db(tmp_path, monkeypatch):
    db_path = tmp_path / "purge_run_migration.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    yield config, engine
    engine.dispose()


def _columns(engine) -> dict[str, dict]:
    return {c["name"]: c for c in inspect(engine).get_columns(TABLE)}


def _insert_run(engine, *, balances: int | None = None, on_target: bool = False) -> None:
    """Прямой INSERT, а не ORM: база живёт своей миграционной схемой (канон 0013).

    `on_target` — вставка на ревизии 0014 с явным значением `balances_limit`
    (сценарий guard-отката); иначе вставка колонки не знает вовсе.
    """
    if on_target:
        statement = (
            f"INSERT INTO {TABLE}"
            f" (operation, mode, started_at, requested_by, chunk_rows, {COLUMN})"
            " VALUES ('retention', 'real', '2026-11-18 06:00:00',"
            " 'user@karatov.co', 5000, :balances)"
        )
        params: dict = {"balances": balances}
    else:
        statement = _RUN_INSERT
        params = {}
    with engine.begin() as connection:
        connection.execute(text(statement), params)


def test_0014_follows_0013() -> None:
    assert MIGRATION_0014.down_revision == PREVIOUS


# --- upgrade: структура ---------------------------------------------------------------------


def test_upgrade_adds_nullable_int_column(migrated_db) -> None:
    """Колонка появляется, целочисленная, NULL-able: бэкфилла нет и быть не может."""
    config, engine = migrated_db
    command.upgrade(config, PREVIOUS)
    assert COLUMN not in _columns(engine), "до 0014 колонки нет"

    command.upgrade(config, TARGET)
    columns = _columns(engine)
    assert COLUMN in columns
    assert columns[COLUMN]["nullable"] is True, "колонка обязана быть необязательной"
    assert "INTEGER" in str(columns[COLUMN]["type"])
    # Соседние лимиты не задеты.
    assert {"summary_limit", "detail_limit"} <= set(columns)


def test_upgrade_keeps_existing_runs_filling_null(migrated_db) -> None:
    """Реальный сценарий деплоя: журнал уже наполнен, миграция добавляет колонку.

    Старые прогоны получают NULL — «правило balances ещё не фиксировалось», а не ноль:
    дописывать применённое правило задним числом значило бы фабриковать свидетельство.
    """
    config, engine = migrated_db
    command.upgrade(config, PREVIOUS)
    _insert_run(engine)

    command.upgrade(config, TARGET)

    with engine.begin() as connection:
        run_id, balances, chunk = connection.execute(
            text(f"SELECT run_id, {COLUMN}, chunk_rows FROM {TABLE}")
        ).one()
    assert (run_id, balances, chunk) == (1, None, 5000)


# --- up-down-up и защита отката ---------------------------------------------------------------


def test_upgrade_downgrade_upgrade_cycle(migrated_db) -> None:
    """Цикл на журнале без применённого правила balances: терять нечего, откат чист."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)

    command.downgrade(config, PREVIOUS)
    assert COLUMN not in _columns(engine)

    command.upgrade(config, TARGET)
    assert _columns(engine)[COLUMN]["nullable"] is True


def test_downgrade_refuses_before_ddl_when_rule_was_applied(migrated_db) -> None:
    """Откат при живых значениях — отказ ДО DDL: схема остаётся накатанной (принцип III).

    `DROP COLUMN` с зафиксированным применённым правилом — тихая потеря свидетельства
    «каким лимитом balances сработал прогон»; решение о ней — за владельцем, не за
    миграцией.
    """
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _insert_run(engine, balances=6, on_target=True)

    with pytest.raises(RuntimeError, match="применённый лимит balances"):
        command.downgrade(config, PREVIOUS)

    # Отказ произошёл ДО любых DDL: колонка и значение живы.
    with engine.begin() as connection:
        balances = connection.execute(text(f"SELECT {COLUMN} FROM {TABLE}")).scalar_one()
    assert balances == 6
    assert COLUMN in _columns(engine)


def test_downgrade_drops_column_when_no_rule_recorded(migrated_db) -> None:
    """Прогоны есть, но применённого правила balances нет ни у одного — откат чист."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _insert_run(engine)  # balances_limit IS NULL

    command.downgrade(config, PREVIOUS)

    assert COLUMN not in _columns(engine)
    with engine.begin() as connection:
        count = connection.execute(text(f"SELECT COUNT(*) FROM {TABLE}")).scalar_one()
    assert count == 1, "прогоны живут: откат снял колонку, а не журнал"


# --- тройная сверка литералов с моделью (грабля F8.3) -----------------------------------------


def test_column_literals_match_the_models() -> None:
    """Состав/тип/nullable: миграция и `CapturePurgeRun` описывают одну колонку.

    Модель строит тестовую схему (`create_all`), миграция — боевую; расхождение
    означало бы, что весь набор проверяет не ту схему, которая работает в проде.
    """
    assert CapturePurgeRun.__table__.name == TABLE
    column = CapturePurgeRun.__table__.columns[COLUMN]
    assert column.nullable is True
    assert isinstance(column.type, sa.Integer)
    # Компиляция под целевой диалект: MS SQL-тип колонки (SQLite его не воспроизводит,
    # поэтому проверка здесь, а не на схеме выше). `INTEGER` — каноническая компиляция
    # sa.Integer под mssql, синоним INT в T-SQL.
    assert str(column.type.compile(mssql.dialect())) == "INTEGER"


def test_all_revision_ids_fit_alembic_version_column() -> None:
    """Все revision id и down_revision во всех миграциях ≤ 32 символов.

    Граница 32 — фактическая длина боевой колонки `alembic_version.version_num`
    VARCHAR(32) на MS SQL. Деплой-отказ 18.11.2026: revision id
    `0014_capture_purge_run_balances_limit` (38 симв.) длиннее колонки — MS SQL
    ошибка 2628 (усечение) на UPDATE версии, транзакция миграции откатилась,
    контур остался на 0013, колонки `balances_limit` в бою нет. SQLite длину
    VARCHAR не форсирует, поэтому юнит-тесты этого дефекта не видят — класс
    ловим здесь, по всем файлам, с именем нарушителя в assert.
    """
    limit = 32
    offenders: list[str] = []
    for path in sorted(VERSIONS_DIR.glob("*.py")):
        module = _load(path.name)
        if len(module.revision) > limit:
            offenders.append(f"{path.name}: revision={module.revision} ({len(module.revision)})")
        down = module.down_revision
        if down is not None and len(down) > limit:
            offenders.append(f"{path.name}: down_revision={down} ({len(down)})")
    assert not offenders, (
        "revision id длиннее alembic_version.version_num VARCHAR(32): " + "; ".join(offenders)
    )
