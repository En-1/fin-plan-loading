"""Миграция 0007 — признак очистки версии плана и журнал удалений (F10).

Прогон `upgrade → downgrade → upgrade` на настоящей БД: у миграции обязана быть рабочая
обратная (принцип V). Плюс — проверка, что прямой переход не теряет уже загруженных версий
плана и их строк: на боевом контуре это 15 версий и 4074 факта, и миграция накатывается на них.

**ПОЗИТИВНАЯ ассерция о наличии внешнего ключа** на `plan_batch_purge.load_batch_id` — зеркало
негативной ассерции из `test_migration_0005_purge.py`, и именно поэтому она нужна. У захвата FK
СОЗНАТЕЛЬНО нет: версия захвата удаляется целиком, и ключ сделал бы удаление невозможным. Здесь
запись версии не удаляется НИКОГДА, поэтому то же поведение — желаемое: ключ технически
запрещает нарушить требование задним числом. Без этой проверки следующая правка схемы снимет
ключ «по аналогии с захватом», не заметив, что причина там обратная.

SQLite вместо MS SQL — вынужденно (контейнеров нет). Соответствие типов на MS SQL проверяется
компиляцией DDL в `tests/test_schema_plan_output.py`. Механику MS SQL (порционность под
блокировками) не воспроизводит ни то, ни другое — она проверяется на приёмке
(`specs/013-udalenie-versii-plana/quickstart.md`).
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

NEW_TABLES = ("plan_batch_purge",)
PLAN_TABLES = ("load_batch", "plan_output_fact")


def _load(filename: str) -> ModuleType:
    path = VERSIONS_DIR / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MIGRATION_0006 = _load("0006_contract_type_and_measures.py")
MIGRATION_0007 = _load("0007_plan_batch_purge.py")

#: Целевая ревизия ЯВНО, а не через `head`: с приходом `0008` `head` уедет, и `downgrade -1`
#: откатывал бы уже не ту миграцию — тест про журнал удалений перестал бы проверять своё
#: поведение. Та же дисциплина, что в тестах `0003`/`0005`.
TARGET = MIGRATION_0007.revision


def test_0007_follows_0006() -> None:
    assert MIGRATION_0007.down_revision == MIGRATION_0006.revision


@pytest.fixture
def migrated_db(tmp_path, monkeypatch):
    db_path = tmp_path / "plan_purge_migration.db"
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
    """Версия плана со строками, как её создаёт загрузка.

    `loaded_at` задаётся явно: на SQLite дефолт `(SYSDATETIME())` — неизвестная функция
    (грабля F2). Строки нужны для проверки, что миграция и её откат не задевают ДАННЫХ
    регистра, а не только схемы.
    """
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO load_batch (id, loaded_at, loaded_by, source_file, param_year,"
                " param_plan_kind, as_of, row_count, status) VALUES"
                f" ({batch_id}, '2026-08-14 09:01:07', 'operator@example.com', 'plan.xlsx',"
                f" 2026, 'Оперативный', '2026-08-14', {rows}, 'succeeded')"
            )
        )
        for i in range(rows):
            # `id` задаётся ЯВНО: миграция `0002` объявляет его `BIGINT PRIMARY KEY`, а на
            # SQLite такая колонка НЕ является алиасом `rowid` и не автоинкрементится (та же
            # причина, по которой модели используют `_bigint_identity()` с вариантом INTEGER).
            connection.execute(
                text(
                    "INSERT INTO plan_output_fact (id, period, indicator_code, plan_kind_code,"
                    " direction_code, analytic_group_code, contract_type_code, mass_g,"
                    f" load_batch_id) VALUES ({batch_id * 1000 + i},"
                    f" '2026-0{i + 1}-01', 'План выпуска', 'Оперативный', 'Итого', 'A',"
                    f" 'С покупателем', {100 + i}, {batch_id})"
                )
            )


def test_purge_journal_is_created_and_reversible(migrated_db) -> None:
    """upgrade → downgrade → upgrade фактически, со сверкой схемы на каждом шаге."""
    config, engine = migrated_db

    command.upgrade(config, TARGET)
    assert _revision(engine) == MIGRATION_0007.revision
    tables = set(inspect(engine).get_table_names())
    assert set(NEW_TABLES) <= tables
    assert "rows_purged_at" in _columns(engine, "load_batch")

    command.downgrade(config, "-1")
    assert _revision(engine) == MIGRATION_0006.revision
    after = set(inspect(engine).get_table_names())
    assert not set(NEW_TABLES) & after
    assert "rows_purged_at" not in _columns(engine, "load_batch")
    # Плановый контур и контур захвата обратным переходом не задеты.
    assert {*PLAN_TABLES, "capture_batch", "capture_row"} <= after

    command.upgrade(config, TARGET)
    assert set(inspect(engine).get_table_names()) == tables


def test_upgrade_preserves_existing_plan_versions_and_rows(migrated_db) -> None:
    """Реальный сценарий деплоя: в регистре уже 15 версий и 4074 факта."""
    config, engine = migrated_db
    command.upgrade(config, MIGRATION_0006.revision)
    _insert_plan_version(engine, batch_id=1, rows=3)

    command.upgrade(config, TARGET)

    with engine.connect() as connection:
        versions = connection.execute(
            text("SELECT id, row_count, status, rows_purged_at FROM load_batch")
        ).all()
        facts = connection.execute(text("SELECT COUNT(*) FROM plan_output_fact")).scalar_one()
    # Признак пуст у существующих версий — и это означает ровно «строки на месте».
    assert versions == [(1, 3, "succeeded", None)]
    assert facts == 3


def test_downgrade_preserves_versions_and_rows(migrated_db) -> None:
    """Откат снимает колонку и таблицу журнала, но НЕ данные: откат схемы — не откат данных.

    Побочный эффект, названный в докстринге миграции: после откатa очищенная версия становится
    неотличима от всегда пустой. Проверяется здесь именно то, что откат не делает ХУЖЕ —
    не удаляет ни версий, ни строк.
    """
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _insert_plan_version(engine, batch_id=1, rows=3)

    command.downgrade(config, "-1")

    with engine.connect() as connection:
        versions = connection.execute(
            text("SELECT id, row_count, status FROM load_batch")
        ).all()
        facts = connection.execute(text("SELECT COUNT(*) FROM plan_output_fact")).scalar_one()
    assert versions == [(1, 3, "succeeded")]
    assert facts == 3


def test_purge_journal_has_foreign_key_to_load_batch(migrated_db) -> None:
    """Внешний ключ на `load_batch` обязан БЫТЬ — зеркало негативной ассерции F8.2.

    У захвата FK на версию невозможен: версия удаляется целиком, и любой вариант ломает
    требование «аудит переживает удаление». Здесь запись версии не удаляется никогда, поэтому
    ключ работает как техническая гарантия этого требования: попытка удалить `load_batch`
    упрётся в ссылку из журнала.

    Ассерция позитивная намеренно: без неё ключ снимут «для симметрии с захватом».
    """
    config, engine = migrated_db
    command.upgrade(config, TARGET)

    foreign_keys = inspect(engine).get_foreign_keys("plan_batch_purge")
    referred = {(fk["referred_table"], tuple(fk["constrained_columns"])) for fk in foreign_keys}
    assert referred == {("load_batch", ("load_batch_id",))}, (
        "FK на load_batch обязан быть: версия плана не удаляется никогда, и ключ это закрепляет"
    )


def test_foreign_key_actually_blocks_deleting_an_audited_version(migrated_db) -> None:
    """Ключ не декоративен: удалить версию, о которой есть запись журнала, СУБД не даст.

    Именно это делает требование «метаданные версии сохраняются» проверяемым свойством схемы,
    а не обещанием кода. На SQLite внешние ключи по умолчанию ОТКЛЮЧЕНЫ, поэтому проверка
    включает их явно — иначе тест проходил бы, ничего не проверяя.
    """
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _insert_plan_version(engine, batch_id=1, rows=1)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO plan_batch_purge (load_batch_id, mode, requested_by, started_at,"
                " chunk_rows, rows_total, rows_in_current_plan, tuples_reverting,"
                " tuples_disappearing, rows_deleted, resumed) VALUES"
                " (1, 'real', 'operator@example.com', '2026-08-24 11:20:31', 5000, 1, 1, 0, 1,"
                " 1, 0)"
            )
        )

    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys = ON"))
        connection.execute(text("DELETE FROM load_batch WHERE id = 1"))


def test_journal_keys_and_nullability_match_the_declared_contract(migrated_db) -> None:
    """Ключи, индексы и обязательность колонок, созданные МИГРАЦИЕЙ, а не моделями."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    inspector = inspect(engine)

    assert inspector.get_pk_constraint("plan_batch_purge")["constrained_columns"] == ["purge_id"]
    indexes = {ix["name"]: ix["column_names"] for ix in inspector.get_indexes("plan_batch_purge")}
    assert indexes["ix_plan_batch_purge_batch"] == ["load_batch_id", "started_at"]

    columns = {c["name"]: c for c in inspector.get_columns("plan_batch_purge")}
    # NULL здесь СОДЕРЖАТЕЛЕН: незакрытый `finished_at` — единственный способ опознать
    # прерванный прогон; `rows_deleted` неизвестен, пока прогон не кончился.
    for name in ("finished_at", "rows_deleted"):
        assert columns[name]["nullable"], f"{name} обязан быть необязательным"
    # А эти — без значения запись бесполезна как свидетельство.
    for name in (
        "load_batch_id",
        "mode",
        "requested_by",
        "started_at",
        "chunk_rows",
        "rows_total",
        "rows_in_current_plan",
        "tuples_reverting",
        "tuples_disappearing",
        "resumed",
    ):
        assert not columns[name]["nullable"], f"{name} обязателен: без него запись бесполезна"

    # Признак на версии — необязательный: NULL и есть «строки на месте».
    batch_columns = {c["name"]: c for c in inspector.get_columns("load_batch")}
    assert batch_columns["rows_purged_at"]["nullable"]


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

    Тесты строят схему из моделей (`create_all`), боевая БД — из миграции. Разойдись они, весь
    набор проверял бы не ту схему, которая работает в проде.
    """
    from sqlalchemy import create_engine as _create_engine

    from db.models import Base

    config, migrated_engine = migrated_db
    command.upgrade(config, TARGET)

    models_path = tmp_path / "from_models_plan_purge.db"
    models_engine = _create_engine(f"sqlite:///{models_path.as_posix()}")
    Base.metadata.create_all(models_engine)

    try:
        assert _schema_snapshot(migrated_engine, NEW_TABLES) == _schema_snapshot(
            models_engine, NEW_TABLES
        )
        # И новая колонка версии — тоже.
        from_migration = _schema_snapshot(migrated_engine, ("load_batch",))["load_batch"]
        from_models = _schema_snapshot(models_engine, ("load_batch",))["load_batch"]
        assert from_migration["columns"]["rows_purged_at"] == (
            from_models["columns"]["rows_purged_at"]
        )
    finally:
        models_engine.dispose()
