"""Миграция 0003 — канон направлений «ОПТ» (F4).

Миграция меняет ДАННЫЕ справочника, а не схему, поэтому проверяем её по содержимому:
  1) переименование ФАКТИЧЕСКИ обратимо — прогоном `upgrade → downgrade → upgrade` на SQLite
     со сверкой содержимого справочника после каждого шага (принцип V: у ломающей миграции
     обязана быть рабочая обратная);
  2) справочник после `0002` + `0003` совпадает с каноном, на котором стоят тесты записи —
     иначе тестовая БД разошлась бы с реальной и happy-path доказывал бы не то.

SQLite вместо MS SQL — вынужденно (docker на хосте недоступен). Типы и IDENTITY он не
воспроизводит, но для миграции, меняющей ДАННЫЕ справочника, этого достаточно.

Целевая ревизия задаётся ЯВНО (`TARGET`), а не через `head`: тест про переименование
направлений не должен переставать проверять своё поведение каждый раз, когда в репозитории
появляется следующая миграция. С приходом `0004` (регистр выборки) `head` уехал, и
`downgrade -1` откатывал бы уже не ту миграцию.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from tests.fixtures_planning import DICT_ANALYTIC_GROUPS, DICT_DIRECTIONS_AFTER_0003

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSIONS_DIR = REPO_ROOT / "migrations" / "versions"

DIRECTIONS_BEFORE_0003 = ("ОСП заявки", "Остатки ОСП")
DIRECTIONS_AFTER_0003 = ("ОПТ заявки", "ОПТ остатки")
UNTOUCHED_DIRECTIONS = frozenset({"ВЭД", "Сети", "Розница", "Е-ком", "Казахстан", "Итого"})


def _load(filename: str) -> ModuleType:
    """Загрузить модуль миграции по пути: `migrations/versions` не является пакетом."""
    path = VERSIONS_DIR / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MIGRATION_0002 = _load("0002_register_plan_output.py")
MIGRATION_0003 = _load("0003_rename_opt_directions.py")

#: Ревизия, которую проверяет этот файл. НЕ `head` — см. докстринг модуля.
TARGET = MIGRATION_0003.revision


def test_0003_follows_0002() -> None:
    assert MIGRATION_0003.down_revision == MIGRATION_0002.revision


def test_renames_are_the_agreed_pair() -> None:
    """Канон утверждён оператором 2026-07-30: «ОПТ», по фактическим файлам."""
    assert MIGRATION_0003.RENAMES == (
        ("ОСП заявки", "ОПТ заявки"),
        ("Остатки ОСП", "ОПТ остатки"),
    )


@pytest.fixture
def migrated_db(tmp_path, monkeypatch):
    """Пустая SQLite-БД + alembic-конфиг, настроенные на прогон миграций репозитория."""
    db_path = tmp_path / "migration_check.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    yield config, engine
    engine.dispose()


def _directions(engine) -> set[str]:
    with engine.connect() as connection:
        return {row[0] for row in connection.execute(text("SELECT code FROM dict_plan_direction"))}


def _revision(engine) -> str:
    with engine.connect() as connection:
        return connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()


def test_rename_is_reversible_on_a_real_database(migrated_db) -> None:
    """upgrade → downgrade → upgrade фактически, со сверкой справочника на каждом шаге.

    Проверка по содержимому констант была бы тавтологией: `backward[forward[x]] == x` верно
    для любой пары непересекающихся значений и ничего не говорит о поведении `upgrade()`.
    """
    config, engine = migrated_db

    command.upgrade(config, TARGET)
    assert _revision(engine) == MIGRATION_0003.revision
    after_upgrade = _directions(engine)
    assert set(DIRECTIONS_AFTER_0003) <= after_upgrade
    assert not set(DIRECTIONS_BEFORE_0003) & after_upgrade
    assert after_upgrade >= UNTOUCHED_DIRECTIONS
    assert len(after_upgrade) == len(DICT_DIRECTIONS_AFTER_0003)

    command.downgrade(config, "-1")
    assert _revision(engine) == MIGRATION_0002.revision
    after_downgrade = _directions(engine)
    # Ровно исходное состояние seed 0002 — не «похожее», а то же самое.
    assert after_downgrade == {row["code"] for row in MIGRATION_0002._DIRECTIONS}

    command.upgrade(config, TARGET)
    assert _directions(engine) == after_upgrade


def test_rename_fails_loudly_when_value_is_missing(migrated_db) -> None:
    """Если справочник не в ожидаемом состоянии — остановка, а не «успешный» no-op.

    Молчаливый no-op здесь опаснее падения: alembic отрапортовал бы успех, канонного значения
    в справочнике не было бы, и каждая последующая загрузка падала бы на FK.
    """
    config, engine = migrated_db
    command.upgrade(config, MIGRATION_0002.revision)
    with engine.begin() as connection:
        connection.execute(
            text("DELETE FROM dict_plan_direction WHERE code = :code"),
            {"code": DIRECTIONS_BEFORE_0003[0]},
        )

    with pytest.raises(RuntimeError, match="Ожидалась ровно 1 строка"):
        command.upgrade(config, TARGET)


def test_rename_refuses_when_register_references_direction(migrated_db) -> None:
    """Предусловие «регистр пуст по этим кодам» реально останавливает миграцию."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO load_batch (id, loaded_at, loaded_by, source_file, param_year,"
                " param_plan_kind, row_count, status) VALUES"
                " (1, '2026-08-02 10:00:00', 'x', 'x.xlsx', 2026, 'Годовой', 1, 'succeeded')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO plan_output_fact (id, period, indicator_code, plan_kind_code,"
                " direction_code, analytic_group_code, mass_g, load_batch_id) VALUES"
                " (1, '2026-01-01', 'План выпуска', 'Годовой', :direction, '00001', 1.0, 1)"
            ),
            {"direction": DIRECTIONS_AFTER_0003[0]},
        )

    with pytest.raises(RuntimeError, match="переименование значения справочника"):
        command.downgrade(config, "-1")

    # Справочник не тронут: остановка произошла ДО первого UPDATE.
    assert set(DIRECTIONS_AFTER_0003) <= _directions(engine)


def test_dictionary_after_migrations_matches_test_canon() -> None:
    """Seed 0002 + переименования 0003 == канон `DICT_DIRECTIONS_AFTER_0003`.

    Именно «после 0003», а не полный канон тестов: справочник пополняется дальше (0006 добавляет
    «ОСП»), и сверка с полным составом заставляла бы этот тест знать про каждую следующую
    миграцию — то есть перестать проверять поведение 0003.
    """
    renamed = dict(MIGRATION_0003.RENAMES)
    directions = tuple(
        (renamed.get(row["code"], row["code"]), renamed.get(row["name"], row["name"]))
        for row in MIGRATION_0002._DIRECTIONS
    )
    assert directions == DICT_DIRECTIONS_AFTER_0003


def test_other_directions_untouched() -> None:
    """Прочие 6 значений справочника миграция не трогает."""
    renamed_codes = {old for old, _ in MIGRATION_0003.RENAMES}
    untouched = {
        row["code"] for row in MIGRATION_0002._DIRECTIONS if row["code"] not in renamed_codes
    }
    assert untouched == {"ВЭД", "Сети", "Розница", "Е-ком", "Казахстан", "Итого"}


def test_analytic_group_mirror_matches_test_canon() -> None:
    """Зеркало аналитических групп 0003 не трогает — тесты трансляции стоят на seed 0002."""
    groups = tuple((row["code"], row["name"]) for row in MIGRATION_0002._ANALYTIC_GROUPS)
    assert groups == DICT_ANALYTIC_GROUPS
