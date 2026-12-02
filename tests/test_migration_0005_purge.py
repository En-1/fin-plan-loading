"""Миграция 0005 — признак очистки и журнал удалений (F8.2).

Прогон `upgrade → downgrade → upgrade` на настоящей БД: у ломающей миграции обязана быть
рабочая обратная (принцип V). Плюс — проверка, что прямой переход не теряет уже
опубликованных версий захвата: на боевом контуре их пять, и миграция накатывается на них.

**Негативная ассерция об отсутствии внешнего ключа** на `capture_purge_item.capture_id` —
не формальность. Требование «аудит переживает удаление версии» несовместимо с FK ни в одном
варианте, но это неочевидно, и без явной проверки FK «добавят для целостности» при следующей
правке схемы — а требование FR-012 станет неисполнимым, причём молча: сломается только
явное удаление, и только на боевой БД.

SQLite вместо MS SQL — вынужденно (контейнеры недоступны). Соответствие типов на MS SQL
проверяется компиляцией DDL в `tests/test_capture_schema.py`.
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

NEW_TABLES = ("capture_purge_run", "capture_purge_item")
CAPTURE_TABLES = ("capture_batch", "capture_row")


def _load(filename: str) -> ModuleType:
    path = VERSIONS_DIR / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MIGRATION_0004 = _load("0004_capture_register.py")
MIGRATION_0005 = _load("0005_capture_purge.py")

#: Целевая ревизия задаётся ЯВНО, а не через `head`: с приходом `0006` (шестое измерение
#: регистра) `head` уехал, и `downgrade -1` откатывал бы уже не ту миграцию — тест про журнал
#: удалений перестал бы проверять своё поведение. Та же дисциплина, что в тесте `0003`.
TARGET = MIGRATION_0005.revision


def test_0005_follows_0004() -> None:
    assert MIGRATION_0005.down_revision == MIGRATION_0004.revision


@pytest.fixture
def migrated_db(tmp_path, monkeypatch):
    db_path = tmp_path / "capture_purge_migration.db"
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


def _insert_capture_version(engine, capture_id: int = 1) -> None:
    """Версия захвата, как её создаёт приём. `loaded_at` задаётся явно: на SQLite
    дефолт `(SYSDATETIME())` — неизвестная функция (грабля F2)."""
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO capture_batch (capture_id, as_of, grain, fingerprint, row_count,"
                " checksum_qty_pcs, checksum_mass_g, status, loaded_at, loaded_by) VALUES"
                f" ({capture_id}, '2026-08-14 09:00:42.123456', 'summary', '{'a' * 64}', 898,"
                " 12345.678, 987654.321, 'accepted', '2026-08-14 09:01:07',"
                " 'finplan-job@karatov.co')"
            )
        )


def test_purge_journal_is_created_and_reversible(migrated_db) -> None:
    """SC-010: upgrade → downgrade → upgrade фактически, со сверкой схемы на каждом шаге."""
    config, engine = migrated_db

    command.upgrade(config, TARGET)
    assert _revision(engine) == MIGRATION_0005.revision
    tables = set(inspect(engine).get_table_names())
    assert set(NEW_TABLES) <= tables
    assert "rows_purged_at" in _columns(engine, "capture_batch")

    command.downgrade(config, "-1")
    assert _revision(engine) == MIGRATION_0004.revision
    after = set(inspect(engine).get_table_names())
    assert not set(NEW_TABLES) & after
    assert "rows_purged_at" not in _columns(engine, "capture_batch")
    # Контур захвата и плановый контур обратным переходом не задеты.
    assert {*CAPTURE_TABLES, "load_batch", "plan_output_fact"} <= after

    command.upgrade(config, TARGET)
    assert set(inspect(engine).get_table_names()) == tables


def test_upgrade_preserves_existing_capture_versions(migrated_db) -> None:
    """Реальный сценарий деплоя: на боевом контуре в регистре уже лежат пять версий."""
    config, engine = migrated_db
    command.upgrade(config, MIGRATION_0004.revision)
    _insert_capture_version(engine)

    command.upgrade(config, TARGET)

    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT capture_id, row_count, status, rows_purged_at FROM capture_batch")
        ).all()
    # Признак пуст у существующих версий — и это означает ровно «строки на месте».
    assert rows == [(1, 898, "accepted", None)]


def test_downgrade_preserves_existing_capture_versions(migrated_db) -> None:
    """Обратный переход снимает колонку, но не данные: откат схемы — не откат данных."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _insert_capture_version(engine)

    command.downgrade(config, "-1")

    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT capture_id, row_count, status FROM capture_batch")
        ).all()
    assert rows == [(1, 898, "accepted")]


def test_purge_item_has_no_foreign_key_to_capture_batch(migrated_db) -> None:
    """FR-012: аудит обязан переживать удаление версии — значит FK на неё ставить НЕЛЬЗЯ.

    Разбор трёх вариантов, каждый из которых ломает требование:
      - FK без `ON DELETE`: `DELETE FROM capture_batch` упрётся в ссылку из аудита;
      - `ON DELETE CASCADE`: аудит уничтожится вместе с версией;
      - `ON DELETE SET NULL`: останется запись без идентификатора, о котором она говорит.

    Проверка негативная намеренно: «улучшение» схемы внешним ключом сломает только явное
    удаление и только на боевой БД.
    """
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    inspector = inspect(engine)

    foreign_keys = inspector.get_foreign_keys("capture_purge_item")
    referred = {fk["referred_table"] for fk in foreign_keys}
    assert referred == {"capture_purge_run"}, (
        "на capture_id внешнего ключа быть не должно: он делает FR-012 неисполнимым"
    )
    assert "capture_batch" not in referred


def test_journal_keys_and_indexes_match_the_declared_contract(migrated_db) -> None:
    """Ключи и индексы, созданные МИГРАЦИЕЙ, а не моделями: расходиться им нельзя."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    inspector = inspect(engine)

    assert inspector.get_pk_constraint("capture_purge_run")["constrained_columns"] == ["run_id"]
    assert inspector.get_pk_constraint("capture_purge_item")["constrained_columns"] == [
        "run_id",
        "capture_id",
    ]
    run_indexes = {ix["name"]: ix["column_names"] for ix in inspector.get_indexes("capture_purge_run")}
    assert run_indexes["ix_capture_purge_run_started"] == ["started_at"]
    item_indexes = {
        ix["name"]: ix["column_names"] for ix in inspector.get_indexes("capture_purge_item")
    }
    assert item_indexes["ix_capture_purge_item_capture"] == ["capture_id", "run_id"]

    # Итоги прогона необязательны: они заполняются финализацией, и NULL означает
    # «прогон не завершён» — единственный способ опознать прерывание.
    run_columns = {c["name"]: c for c in inspector.get_columns("capture_purge_run")}
    for name in ("finished_at", "versions_purged", "versions_skipped", "rows_deleted"):
        assert run_columns[name]["nullable"], f"{name} обязан быть необязательным"
    for name in ("operation", "mode", "requested_by", "chunk_rows", "started_at"):
        assert not run_columns[name]["nullable"], f"{name} обязателен: без него запись бесполезна"


def _schema_snapshot(engine, tables: tuple[str, ...]) -> dict:
    inspector = inspect(engine)
    return {
        table: {
            "columns": {
                c["name"]: (str(c["type"]), bool(c["nullable"]))
                for c in inspector.get_columns(table)
            },
            "pk": tuple(inspector.get_pk_constraint(table)["constrained_columns"]),
            "indexes": {
                ix["name"]: tuple(ix["column_names"]) for ix in inspector.get_indexes(table)
            },
            "foreign_keys": {
                (fk["referred_table"], tuple(fk["constrained_columns"]))
                for fk in inspector.get_foreign_keys(table)
            },
        }
        for table in tables
    }


def test_migration_and_models_describe_the_same_journal(migrated_db, tmp_path) -> None:
    """Миграция и `src/db/models.py` пишутся ОТДЕЛЬНО и могут молча разойтись.

    Тесты строят схему из моделей (`create_all`), боевая БД — из миграции. Разойдись они,
    весь набор проверял бы не ту схему, которая работает в проде.
    """
    from sqlalchemy import create_engine as _create_engine

    from db.models import Base

    config, migrated_engine = migrated_db
    command.upgrade(config, TARGET)

    models_path = tmp_path / "from_models_purge.db"
    models_engine = _create_engine(f"sqlite:///{models_path.as_posix()}")
    Base.metadata.create_all(models_engine)

    try:
        # Состав `capture_purge_item` сверяется НА МОМЕНТ `0005`, поэтому колонки, добавленные
        # ПОЗЖЕ, из сравнения исключаются: модель всегда описывает состояние после ВСЕХ
        # миграций, а этот тест — состояние после пятой. Без исключения он краснел бы при
        # каждом следующем расширении таблицы, проверяя не своё поведение, а календарь (тот же
        # канон, что `added_after_0004` в `tests/test_migration_0004_capture.py`).
        added_after_0005 = {
            "capture_purge_item": {"checksum_mass_fine_g"},  # F8.4, миграция 0010
            "capture_purge_run": {"balances_limit", "sales_limit"},  # Ш6.2/0014, F20/0017
        }
        migration_snapshot = _schema_snapshot(migrated_engine, NEW_TABLES)
        models_snapshot = _schema_snapshot(models_engine, NEW_TABLES)
        for table, added in added_after_0005.items():
            for column in added:
                del models_snapshot[table]["columns"][column]
        assert migration_snapshot == models_snapshot
        # И новая колонка версии — тоже.
        from_migration = _schema_snapshot(migrated_engine, ("capture_batch",))["capture_batch"]
        from_models = _schema_snapshot(models_engine, ("capture_batch",))["capture_batch"]
        assert from_migration["columns"]["rows_purged_at"] == (
            from_models["columns"]["rows_purged_at"]
        )
    finally:
        models_engine.dispose()
