"""Миграция 0015 — индексы `capture_id` у `load_batch` и `declared_input_row` (бэклог 021).

Канон `test_migration_0014_purge_run_balances_limit.py`: структура после `upgrade`
(имя/колонка/не-UNIQUE), `upgrade → downgrade → upgrade`, существующие строки не задеты,
откат снимает индексы, НЕ трогая данные, и тройная сверка литералов миграция ↔ модель
(грабля F8.3: пока миграция — единственный источник боевой схемы, расхождение ловится
здесь, а не на бою).

SQLite вместо MS SQL — вынужденно (контейнеры на хосте недоступны); зелёный SQLite
миграционным поведением на боевой схеме не является (деплой + приёмка).
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.dialects import mssql
from sqlalchemy.schema import CreateIndex

from db.models import DeclaredInputRow, LoadBatch

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSIONS_DIR = REPO_ROOT / "migrations" / "versions"


def _load(filename: str) -> ModuleType:
    path = VERSIONS_DIR / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MIGRATION_0015 = _load("0015_capture_id_indexes.py")

TARGET = MIGRATION_0015.revision
PREVIOUS = "0014_purge_run_balances_limit"

LOAD_BATCH_TABLE = "load_batch"
DECLARED_ROW_TABLE = "declared_input_row"

#: Пары (таблица, имя индекса) — литералы миграции.
INDEXES: tuple[tuple[str, str], ...] = (
    (LOAD_BATCH_TABLE, MIGRATION_0015.LOAD_BATCH_INDEX),
    (DECLARED_ROW_TABLE, MIGRATION_0015.DECLARED_ROW_INDEX),
)

#: Минимальная загрузка плана: все NOT NULL колонки без дефолтов (loaded_at задаётся
#: ЯВНО — SYSDATETIME() на SQLite неизвестен, грабля F2, канон 0014). `id` — ЯВНО:
#: колонка в миграции 0002 объявлена `sa.BigInteger()` (IDENTITY на MS SQL), а на
#: SQLite BIGINT-ключ — не rowid-алиас, СУБД не назначит его сама (канон 0004, там
#: явный id в INSERT по той же причине).
_LOAD_INSERT = (
    f"INSERT INTO {LOAD_BATCH_TABLE}"
    " (id, loaded_at, loaded_by, source_file, param_year, param_plan_kind, row_count, status,"
    " capture_id)"
    " VALUES (1, '2026-11-24 08:00:00', 'user@karatov.co', 'ФинПланГод26.xlsx', 2026,"
    " 'Годовой', 420, 'succeeded', 55)"
)

#: Минимальная партия входов + строка регистра: скан пиннинга читает именно
#: `declared_input_row.capture_id`, поэтому строка нужна с непустой ссылкой.
_BATCH_INSERT = (
    "INSERT INTO declared_input_batch"
    " (client_ref, row_count, status, loaded_at, loaded_by)"
    " VALUES ('mig-0015', 1, 'accepted', '2026-11-24 09:00:00', 'user@karatov.co')"
)
_ROW_INSERT = (
    f"INSERT INTO {DECLARED_ROW_TABLE}"
    " (batch_id, row_no, period, request_period, direction_code, analytic_group_code,"
    " mass_g, origin, capture_id, load_batch_id)"
    " VALUES (1, 1, '2026-12-01', '2026-12-01', 'Розница', '00001', 1500.000,"
    " 'manual', 55, 1)"
)


@pytest.fixture
def migrated_db(tmp_path, monkeypatch):
    db_path = tmp_path / "capture_id_indexes.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    yield config, engine
    engine.dispose()


def _indexes(engine, table: str) -> dict[str, dict]:
    return {index["name"]: index for index in inspect(engine).get_indexes(table)}


def _seed_registry(engine) -> None:
    """Прямой INSERT, а не ORM: база живёт своей миграционной схемой (канон 0013)."""
    with engine.begin() as connection:
        connection.execute(text(_LOAD_INSERT))
        connection.execute(text(_BATCH_INSERT))
        connection.execute(text(_ROW_INSERT))


def test_0015_follows_0014() -> None:
    assert MIGRATION_0015.down_revision == PREVIOUS


# --- upgrade: структура ---------------------------------------------------------------------


def test_upgrade_adds_both_capture_id_indexes(migrated_db) -> None:
    """Оба индекса появляются, одиночные (не UNIQUE), на колонке `capture_id`.

    Не UNIQUE принципиально: закрепитель — сам факт ссылки, дубль ссылки законен
    (несколько загрузок на один слепок), уникальность меняла бы контракт записи.
    """
    config, engine = migrated_db
    command.upgrade(config, PREVIOUS)
    for table, index_name in INDEXES:
        assert index_name not in _indexes(engine, table), f"до 0015 индекса нет: {table}"

    command.upgrade(config, TARGET)

    for table, index_name in INDEXES:
        indexes = _indexes(engine, table)
        assert index_name in indexes, f"после 0015 индекс есть: {table}"
        assert indexes[index_name]["column_names"] == ["capture_id"]
        # SQLite-инспектор отдаёт 0/1, а не bool — сверяем ложность, не тождество.
        assert not indexes[index_name]["unique"]


def test_upgrade_keeps_existing_rows(migrated_db) -> None:
    """Реальный сценарий деплоя: регистр уже наполнен, миграция добавляет индексы.

    Индекс — структура доступа, не данных: строки до и после одинаковы, включая
    значения `capture_id`, по которым пойдёт скан пиннинга.
    """
    config, engine = migrated_db
    command.upgrade(config, PREVIOUS)
    _seed_registry(engine)

    command.upgrade(config, TARGET)

    with engine.begin() as connection:
        load = connection.execute(
            text(f"SELECT capture_id FROM {LOAD_BATCH_TABLE}")
        ).scalar_one()
        row = connection.execute(
            text(f"SELECT capture_id FROM {DECLARED_ROW_TABLE}")
        ).scalar_one()
    assert (load, row) == (55, 55)


# --- up-down-up и поведение отката ------------------------------------------------------------


def test_upgrade_downgrade_upgrade_cycle(migrated_db) -> None:
    """Цикл на пустой базе: чистые DROP/CREATE INDEX без остаточных состояний."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)

    command.downgrade(config, PREVIOUS)
    for table, index_name in INDEXES:
        assert index_name not in _indexes(engine, table)

    command.upgrade(config, TARGET)
    for table, index_name in INDEXES:
        assert index_name in _indexes(engine, table)


def test_downgrade_drops_indexes_but_keeps_data(migrated_db) -> None:
    """Откат снимает индексы, данные остаются: индекс — не свидетельство (принцип III).

    Guard-остановка канонов 0011/0013/0014 здесь НЕ применяется осознанно: DROP INDEX
    не теряет ни данных, ни правил — деградация плана запроса видна и снимается
    повторным накатом, это решение производительности, а не сохранности.
    """
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _seed_registry(engine)

    command.downgrade(config, PREVIOUS)

    for table, index_name in INDEXES:
        assert index_name not in _indexes(engine, table)
    with engine.begin() as connection:
        loads = connection.execute(
            text(f"SELECT COUNT(*) FROM {LOAD_BATCH_TABLE}")
        ).scalar_one()
        rows = connection.execute(
            text(f"SELECT COUNT(*) FROM {DECLARED_ROW_TABLE}")
        ).scalar_one()
    assert (loads, rows) == (1, 1), "откат снял индексы, а не строки"


# --- тройная сверка литералов с моделью (грабля F8.3) -----------------------------------------


def test_index_literals_match_the_models() -> None:
    """Имя/колонка/не-UNIQUE: миграция и модели описывают одни индексы.

    Модель строит тестовую схему (`create_all`), миграция — боевую; расхождение
    означало бы, что весь набор проверяет не ту схему, которая работает в проде.
    """
    model_indexes = {
        LoadBatch.__table__: LoadBatch.__table__.indexes,
        DeclaredInputRow.__table__: DeclaredInputRow.__table__.indexes,
    }
    for table, index_name in INDEXES:
        model = next(t for t in model_indexes if t.name == table)
        index = next((ix for ix in model_indexes[model] if ix.name == index_name), None)
        assert index is not None, f"{table}: у модели нет индекса {index_name}"
        assert [column.name for column in index.columns] == ["capture_id"]
        assert index.unique is False
        # Компиляция под целевой диалект: MS SQL DDL индекса (SQLite его не
        # воспроизводит, поэтому проверка здесь, а не на схеме выше). Скобок нет:
        # все имена — простой ASCII, диалект их не квотит.
        compiled = str(CreateIndex(index).compile(dialect=mssql.dialect()))
        assert f"CREATE INDEX {index_name} ON {table} (capture_id)" in compiled


def test_revision_ids_fit_alembic_version_column() -> None:
    """Идентификаторы ревизии ≤ 32 символов — граница VARCHAR(32) `version_num` MS SQL.

    Деплой-отказ 18.11.2026 (грабля 0014): длинный id усекается, транзакция миграции
    откатывается, контур остаётся на прежней ревизии. Глобальный проход по всем файлам
    живёт в `test_migration_0014_…` — здесь прицельно по 0015.
    """
    assert len(MIGRATION_0015.revision) <= 32
    assert len(MIGRATION_0015.down_revision) <= 32
