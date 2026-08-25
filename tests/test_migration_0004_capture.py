"""Миграция 0004 — регистр выборки и связь выхода с захватом (F8.1).

Миграция структурная, поэтому проверяется прогоном `upgrade → downgrade → upgrade` на
настоящей БД со сверкой схемы после каждого шага (принцип V: у ломающей миграции обязана
быть рабочая обратная).

Отдельно проверяется то, ради чего в правку `load_batch` заведён пакетный режим: на SQLite
`DROP COLUMN` отказывается удалять колонку, участвующую во внешнем ключе, поэтому обратный
переход там идёт через пересоздание таблицы — а пересоздание обязано СОХРАНИТЬ данные уже
загруженных версий плана. Проверка на пустой таблице этого не показала бы.

Миграции накатываются ДО ревизии 0004 явно, а не до `head`: следующая фича (F8.2, `0005`)
сдвинула `head`, и проверка обратного перехода «на один шаг назад» проверяла бы уже не эту
миграцию. Прибитая ревизия делает тест устойчивым к появлению новых миграций.

SQLite вместо MS SQL — вынужденно (контейнеры на хосте недоступны). Он не воспроизводит ни
IDENTITY, ни DATETIME2(6), ни BINARY(16); соответствие типов на MS SQL проверяется
компиляцией DDL в `tests/test_capture_schema.py`, а не здесь.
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

NEW_LOAD_BATCH_COLUMNS = ("capture_id", "mapping_version")
LOAD_BATCH_COLUMNS_BEFORE_0004 = [
    "id",
    "loaded_at",
    "loaded_by",
    "source_file",
    "param_year",
    "param_plan_kind",
    "as_of",
    "row_count",
    "status",
]


def _load(filename: str) -> ModuleType:
    """Загрузить модуль миграции по пути: `migrations/versions` не является пакетом."""
    path = VERSIONS_DIR / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MIGRATION_0003 = _load("0003_rename_opt_directions.py")
MIGRATION_0004 = _load("0004_capture_register.py")


def test_0004_follows_0003() -> None:
    assert MIGRATION_0004.down_revision == MIGRATION_0003.revision


@pytest.fixture
def migrated_db(tmp_path, monkeypatch):
    """Пустая SQLite-БД + alembic-конфиг, настроенные на прогон миграций репозитория."""
    db_path = tmp_path / "capture_migration.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    yield config, engine
    engine.dispose()


def _inspector(engine):
    return inspect(engine)


def _columns(engine, table: str) -> list[str]:
    return [c["name"] for c in _inspector(engine).get_columns(table)]


def _revision(engine) -> str:
    with engine.connect() as connection:
        return connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()


def _insert_plan_version(engine) -> None:
    """Записать версию плана — как её создаёт выходной контур.

    `loaded_at` задаётся явно: дефолт `(SYSDATETIME())` на SQLite — неизвестная функция
    (грабля F2), и это не дефект миграции, а особенность тестовой СУБД.
    """
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO load_batch (id, loaded_at, loaded_by, source_file, param_year,"
                " param_plan_kind, as_of, row_count, status) VALUES"
                " (1, '2026-08-03 07:39:46', 'operator@karatov.co', 'ФинПланГод26.xlsx',"
                " 2026, 'Годовой', '2026-07-21', 420, 'succeeded')"
            )
        )


def test_capture_contour_is_created_and_reversible(migrated_db) -> None:
    """upgrade → downgrade → upgrade фактически, со сверкой схемы на каждом шаге (SC-008)."""
    config, engine = migrated_db

    command.upgrade(config, MIGRATION_0004.revision)
    assert _revision(engine) == MIGRATION_0004.revision
    tables = set(_inspector(engine).get_table_names())
    assert {"capture_batch", "capture_row"} <= tables

    command.downgrade(config, "-1")
    assert _revision(engine) == MIGRATION_0003.revision
    after_downgrade = set(_inspector(engine).get_table_names())
    assert not {"capture_batch", "capture_row"} & after_downgrade
    # Плановый контур обратным переходом не задет.
    assert {"load_batch", "plan_output_fact", "dict_plan_direction"} <= after_downgrade

    command.upgrade(config, MIGRATION_0004.revision)
    assert set(_inspector(engine).get_table_names()) == tables


def test_load_batch_gains_exactly_two_optional_columns(migrated_db) -> None:
    config, engine = migrated_db
    command.upgrade(config, MIGRATION_0003.revision)
    assert _columns(engine, "load_batch") == LOAD_BATCH_COLUMNS_BEFORE_0004

    command.upgrade(config, MIGRATION_0004.revision)
    columns = {c["name"]: c for c in _inspector(engine).get_columns("load_batch")}
    assert _columns(engine, "load_batch") == [
        *LOAD_BATCH_COLUMNS_BEFORE_0004,
        *NEW_LOAD_BATCH_COLUMNS,
    ]
    for name in NEW_LOAD_BATCH_COLUMNS:
        assert columns[name]["nullable"], f"{name} обязан быть необязательным: переливки нет"

    foreign_keys = {
        fk["name"]: fk["referred_table"] for fk in _inspector(engine).get_foreign_keys("load_batch")
    }
    assert foreign_keys["fk_load_batch_capture"] == "capture_batch"


def test_downgrade_preserves_existing_plan_versions(migrated_db) -> None:
    """Пересоздание таблицы в пакетном режиме не должно стоить уже загруженных версий.

    Это и есть цена, которую платит SQLite за `DROP COLUMN` при внешнем ключе. На пустой
    таблице потеря данных была бы не видна вовсе.
    """
    config, engine = migrated_db
    command.upgrade(config, MIGRATION_0004.revision)
    _insert_plan_version(engine)

    command.downgrade(config, "-1")

    with engine.connect() as connection:
        row = connection.execute(
            text("SELECT id, loaded_by, source_file, param_year, row_count, status FROM load_batch")
        ).all()
    assert row == [(1, "operator@karatov.co", "ФинПланГод26.xlsx", 2026, 420, "succeeded")]
    assert _columns(engine, "load_batch") == LOAD_BATCH_COLUMNS_BEFORE_0004


def test_upgrade_preserves_existing_plan_versions(migrated_db) -> None:
    """Прямой переход на уже наполненном журнале — реальный сценарий деплоя."""
    config, engine = migrated_db
    command.upgrade(config, MIGRATION_0003.revision)
    _insert_plan_version(engine)

    command.upgrade(config, MIGRATION_0004.revision)

    with engine.connect() as connection:
        row = connection.execute(
            text("SELECT id, row_count, capture_id, mapping_version FROM load_batch")
        ).all()
    # Новые поля у существующих версий пусты — заполнять их будет запись выхода (этап 3).
    assert row == [(1, 420, None, None)]


def test_capture_schema_matches_the_declared_contract(migrated_db) -> None:
    """Ключи и индексы, созданные МИГРАЦИЕЙ, а не моделями: расходиться им нельзя."""
    config, engine = migrated_db
    command.upgrade(config, MIGRATION_0004.revision)
    inspector = _inspector(engine)

    assert inspector.get_pk_constraint("capture_row")["constrained_columns"] == [
        "capture_id",
        "row_no",
    ]
    uniques = {
        u["name"]: u["column_names"] for u in inspector.get_unique_constraints("capture_batch")
    }
    assert uniques["uq_capture_batch_as_of_grain"] == ["as_of", "grain"]

    row_indexes = {ix["name"]: ix["column_names"] for ix in inspector.get_indexes("capture_row")}
    assert row_indexes["ix_capture_row_source"] == ["capture_id", "source_code", "row_no"]
    batch_indexes = {ix["name"]: ix["column_names"] for ix in inspector.get_indexes("capture_batch")}
    assert batch_indexes["ix_capture_batch_grain_as_of"] == ["grain", "as_of"]

    referred = {fk["referred_table"] for fk in inspector.get_foreign_keys("capture_row")}
    assert referred == {"capture_batch"}, "FK на изменяемый справочник ставить нельзя (FR-005)"


def _schema_snapshot(engine, tables: tuple[str, ...]) -> dict:
    """Снимок схемы: колонки, обязательность, ключи, уникальности, индексы, внешние ключи."""
    inspector = inspect(engine)
    snapshot: dict = {}
    for table in tables:
        snapshot[table] = {
            "columns": {
                c["name"]: (str(c["type"]), bool(c["nullable"]))
                for c in inspector.get_columns(table)
            },
            "pk": tuple(inspector.get_pk_constraint(table)["constrained_columns"]),
            "unique": {
                u["name"]: tuple(u["column_names"])
                for u in inspector.get_unique_constraints(table)
            },
            "indexes": {
                ix["name"]: tuple(ix["column_names"]) for ix in inspector.get_indexes(table)
            },
            "foreign_keys": {
                (fk["referred_table"], tuple(fk["constrained_columns"]))
                for fk in inspector.get_foreign_keys(table)
            },
        }
    return snapshot


def test_migration_and_models_describe_the_same_capture_schema(migrated_db, tmp_path) -> None:
    """Миграция и `src/db/models.py` пишутся ОТДЕЛЬНО и могут молча разойтись.

    Расхождение — самое неприятное из возможных: тесты строят схему из моделей
    (`create_all`), а боевая БД — из миграции. Разойдись они, весь набор проверял бы не ту
    схему, которая работает в проде, и обнаружилось бы это только на реальном MS SQL.

    Сравниваем снимок: колонки с типом и обязательностью, первичный ключ, уникальности,
    индексы и внешние ключи.

    Здесь — и только здесь — накат идёт до `head`, а не до `0004`: модели описывают
    ПОСЛЕДНЮЮ схему, поэтому сравнивать их с промежуточной ревизией бессмысленно (после
    F8.2 у `capture_batch` появилась колонка `rows_purged_at`).
    """
    from sqlalchemy import create_engine as _create_engine

    from db.models import Base

    config, migrated_engine = migrated_db
    command.upgrade(config, "head")

    models_path = tmp_path / "from_models.db"
    models_engine = _create_engine(f"sqlite:///{models_path.as_posix()}")
    Base.metadata.create_all(models_engine)

    tables = ("capture_batch", "capture_row")
    try:
        assert _schema_snapshot(migrated_engine, tables) == _schema_snapshot(models_engine, tables)
    finally:
        models_engine.dispose()


def test_new_load_batch_columns_match_the_models(migrated_db, tmp_path) -> None:
    """Паритет по ДОБАВЛЕННЫМ полям `load_batch` — сравнивать таблицу целиком нельзя.

    Найдено этим сравнением (и это НЕ дефект F8.1): `load_batch.id` миграция `0002`
    объявляет как `BigInteger` без SQLite-варианта, а модель — через `_bigint_identity()`,
    то есть `INTEGER` на SQLite. На MS SQL оба дают `BIGINT`, поэтому боевая схема не
    расходится; различие видно только на тестовой СУБД. Править уже ПРИМЕНЁННУЮ миграцию
    нельзя — файл перестал бы соответствовать тому, что накатано на проде, — поэтому
    расхождение зафиксировано здесь, а не замазано.
    """
    from sqlalchemy import create_engine as _create_engine

    from db.models import Base

    config, migrated_engine = migrated_db
    command.upgrade(config, MIGRATION_0004.revision)

    models_path = tmp_path / "from_models_load_batch.db"
    models_engine = _create_engine(f"sqlite:///{models_path.as_posix()}")
    Base.metadata.create_all(models_engine)

    try:
        from_migration = _schema_snapshot(migrated_engine, ("load_batch",))["load_batch"]
        from_models = _schema_snapshot(models_engine, ("load_batch",))["load_batch"]

        for column in NEW_LOAD_BATCH_COLUMNS:
            assert from_migration["columns"][column] == from_models["columns"][column]
        assert from_migration["foreign_keys"] == from_models["foreign_keys"]
        assert from_migration["pk"] == from_models["pk"]
        # Состав колонок сверяется НА МОМЕНТ `0004`, поэтому колонки, добавленные ПОЗЖЕ, из
        # сравнения исключаются: модель всегда описывает состояние после ВСЕХ миграций, а этот
        # тест — состояние после четвёртой. Без исключения он краснел бы при каждом следующем
        # расширении `load_batch`, проверяя не своё поведение, а календарь. Та же дисциплина, что
        # у канонов `*_AFTER_0003` в `tests/fixtures_planning.py` и у явной целевой ревизии в
        # тестах миграций.
        added_after_0004 = {"rows_purged_at"}  # F10, миграция 0007
        assert set(from_migration["columns"]) == set(from_models["columns"]) - added_after_0004

        # Явно фиксируем известное расхождение, чтобы оно не «рассосалось» незамеченным.
        assert from_migration["columns"]["id"] == ("BIGINT", False)
        assert from_models["columns"]["id"] == ("INTEGER", False)
    finally:
        models_engine.dispose()
