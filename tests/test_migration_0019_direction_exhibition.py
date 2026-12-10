"""Миграция 0019 — сид направления «Выставка» (028/П.2, глоссарий v8 — чек-лист п.37).

Миграция меняет ДАННЫЕ справочника, не схему (канон `test_migration_0003_directions.py`),
проверяем её по содержимому:
  1) сид обратим фактически — `upgrade → downgrade → upgrade` на SQLite со сверкой
     справочника после каждого шага (принцип V);
  2) upgrade отказывает громко, если значение уже сидировано (иначе no-op: alembic
     отрапортовал бы успех, а канона в справочнике не было бы);
  3) downgrade отказывает ДО DDL, если на код ссылаются строки регистров
     `plan_output_fact` И `declared_input_row` (обе FK на справочник; declared
     появился позже 0006, поэтому его защита обязательна именно здесь) — и в отказе
     справочник не тронут;
  4) литералы синхронны канону витрины (`app.planning.vitrine`) и фикстурам
     (`DICT_DIRECTIONS`): код «Выставка» закрывает пару «Остатки Выст», коды
     «ОПТ заявки»/«ОПТ остатки» не переименовываются (их несёт годовая выгрузка).

Имя ревизии ≤ 32 символов: `alembic_version.version_num` на MS SQL — VARCHAR(32)
(грабля 0002). SQLite длину не проверяет — сверяем в тесте явно.

Целевая ревизия задаётся ЯВНО (`TARGET`), не через `head` — см. докстринг 0003.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from app.planning.vitrine import VITRINE_NAME_TO_CODE
from tests.fixtures_planning import DICT_DIRECTIONS

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSIONS_DIR = REPO_ROOT / "migrations" / "versions"

#: Код нового направления (028/П.2, глоссарий v8): закрывает пару «Остатки Выст».
EXHIBITION = "Выставка"


def _load(filename: str) -> ModuleType:
    """Загрузить модуль миграции по пути: `migrations/versions` не является пакетом."""
    path = VERSIONS_DIR / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MIGRATION_0018 = _load("0018_declared_mass_sign.py")
MIGRATION_0019 = _load("0019_direction_exhibition.py")

#: Ревизия, которую проверяет этот файл. НЕ `head` — см. докстринг модуля.
TARGET = MIGRATION_0019.revision
PREVIOUS = MIGRATION_0018.revision


@pytest.fixture
def migrated_db(tmp_path, monkeypatch):
    """Пустая SQLite-БД + alembic-конфиг, настроенные на прогон миграций репозитория."""
    db_path = tmp_path / "migration_0019.db"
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


def _seed_fact_row(engine, *, direction: str) -> None:
    """Строка регистра плана по коду направления (родительский load_batch сидится рядом)."""
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO load_batch (id, loaded_at, loaded_by, source_file, param_year,"
                " param_plan_kind, row_count, status) VALUES"
                " (12, '2026-12-01 10:00:00', 'op@karatov.co', 'vystavka.xlsx', 2026,"
                " 'Годовой', 1, 'succeeded')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO plan_output_fact (id, period, indicator_code, plan_kind_code,"
                " direction_code, analytic_group_code, mass_g, load_batch_id, contract_type_code)"
                " VALUES (1, '2026-01-01', 'План выпуска', 'Годовой', :direction, '00001',"
                " '100.000', 12, 'С покупателем')"
            ),
            {"direction": direction},
        )


def _seed_declared_row(engine, *, direction: str) -> None:
    """Строка declared-регистра по коду направления (родители сидятся рядом).

    Сидирует полный набор родителей (capture/load/declared_batch) по паттерну
    `test_migration_0013_declared_inputs.py`: FK на SQLite не включается, но
    честный сид держит тест ближе к реальному состоянию БД.
    """
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO capture_batch (capture_id, as_of, grain, fingerprint, row_count,"
                " checksum_qty_pcs, checksum_mass_g, status, loaded_at, loaded_by) VALUES"
                " (43, '2026-11-17 06:00:00.000000', 'summary', 'ab' * 32, 1, '1.000',"
                " '2.000', 'accepted', '2026-11-17 06:00:01.000000', 'finplan-job@karatov.co')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO load_batch (id, loaded_at, loaded_by, source_file, param_year,"
                " param_plan_kind, as_of, row_count, status) VALUES"
                " (12, '2026-11-10 08:00:00', 'op@karatov.co', 'operational.xlsx', 2027,"
                " 'Оперативный', '2026-11-10', 10, 'accepted')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO declared_input_batch (id, client_ref, row_count, status,"
                " loaded_at, loaded_by) VALUES (1, 'ref-0019', 1, 'accepted',"
                " CURRENT_TIMESTAMP, 'op@karatov.co')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO declared_input_row (batch_id, row_no, period, request_period,"
                " direction_code, analytic_group_code, mass_g, origin, capture_id, load_batch_id)"
                " VALUES (1, 1, '2026-12-01', '2026-12-01', :direction, '00001', '1500.000',"
                " 'manual', 43, 12)"
            ),
            {"direction": direction},
        )


# --- 0. Структура цепочки и литералы -----------------------------------------


def test_0019_follows_0018() -> None:
    assert MIGRATION_0019.down_revision == PREVIOUS


def test_revision_id_fits_alembic_version_column() -> None:
    """`alembic_version.version_num` — VARCHAR(32) на MS SQL (грабля 0002): длина имени
    ревизии обязана влезать; SQLite длину не проверяет — сверяем явно."""
    assert len(MIGRATION_0019.revision) <= 32
    assert MIGRATION_0019.revision == "0019_direction_exhibition"


def test_seed_literals_match_glossary_v8() -> None:
    """Глоссарий v8 (чек-лист п.37): сидится ровно «Выставка», код = имя (как «ОСП» из
    0006); пара витрины «Остатки Выст» закрыта на него серверным каноном; фикстуры
    `DICT_DIRECTIONS` (состояние «после 0019») согласованы с сидом."""
    assert MIGRATION_0019.NEW_DIRECTIONS == (EXHIBITION,)
    assert VITRINE_NAME_TO_CODE["Остатки Выст"] == EXHIBITION
    assert {code for code, _ in DICT_DIRECTIONS} >= {EXHIBITION, "ОПТ заявки", "ОПТ остатки"}
    # Коды «ОПТ *» НЕ переименовываются: их несёт годовая выгрузка ФинПлана (контракт).
    assert "ОСП заявки" not in {code for code, _ in DICT_DIRECTIONS}


# --- 1. Сид и обратимость ------------------------------------------------------


def test_seed_is_reversible_on_a_real_database(migrated_db) -> None:
    """`upgrade → downgrade → upgrade` фактически, со сверкой справочника на каждом шаге.

    Проверка по константам была бы тавтологией (см. докстринг 0003): поведение
    `upgrade()`/`downgrade()` доказывается только на реальной БД.
    """
    config, engine = migrated_db

    command.upgrade(config, PREVIOUS)
    before = _directions(engine)
    assert EXHIBITION not in before
    assert len(before) == len(DICT_DIRECTIONS) - 1

    command.upgrade(config, TARGET)
    assert _revision(engine) == TARGET
    after_upgrade = _directions(engine)
    assert EXHIBITION in after_upgrade
    assert len(after_upgrade) == len(DICT_DIRECTIONS)
    # Прежние значения не тронуты (в т.ч. пара «ОПТ *» из 0003).
    assert before <= after_upgrade

    command.downgrade(config, "-1")
    assert _revision(engine) == PREVIOUS
    after_downgrade = _directions(engine)
    # Ровно исходное состояние «после 0018» — не «похожее».
    assert after_downgrade == before
    assert EXHIBITION not in after_downgrade

    command.upgrade(config, TARGET)
    assert _directions(engine) == after_upgrade


def test_upgrade_fails_loudly_when_value_already_present(migrated_db) -> None:
    """Сид в «не своём» состоянии — остановка, а не успешный no-op (канон 0003:
    молчаливый успех без канона хуже падения — каждая следующая загрузка ждала бы FK)."""
    config, engine = migrated_db
    command.upgrade(config, PREVIOUS)
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO dict_plan_direction (code, name) VALUES (:code, :code)"),
            {"code": EXHIBITION},
        )

    with pytest.raises(RuntimeError, match="уже есть значения"):
        command.upgrade(config, TARGET)
    # Миграция НЕ применилась: ревизия и справочник на месте.
    assert _revision(engine) == PREVIOUS
    assert _directions(engine) == {EXHIBITION} | _directions(engine) - {EXHIBITION}


# --- 2. Защита FK при откате ---------------------------------------------------


def test_downgrade_refuses_when_fact_references_code(migrated_db) -> None:
    """`plan_output_fact` держит строки по «Выставке» — откат НЕ удаляет значение
    справочника (паттерн 0006: удаление изменило бы смысл загруженных данных)."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _seed_fact_row(engine, direction=EXHIBITION)

    with pytest.raises(RuntimeError, match="удаление значения справочника"):
        command.downgrade(config, "-1")
    assert _revision(engine) == TARGET
    assert EXHIBITION in _directions(engine)


def test_downgrade_refuses_when_declared_references_code(migrated_db) -> None:
    """`declared_input_row` (FK на справочник появилась позже 0006) — та же защита:
    откат до удаления сидированного кода, на который ссылаются declared-строки, отказ."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _seed_declared_row(engine, direction=EXHIBITION)

    with pytest.raises(RuntimeError, match="удаление значения справочника"):
        command.downgrade(config, "-1")
    assert _revision(engine) == TARGET
    assert EXHIBITION in _directions(engine)


def test_downgrade_succeeds_when_registers_are_empty(migrated_db) -> None:
    """Регистры пусты по «Выставке» — откат проходит (защита не ловит лишнего)."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    # Строки регистров есть, но по ДРУГИМ кодам: защита смотрит только на «Выставку».
    _seed_fact_row(engine, direction="ВЭД")

    command.downgrade(config, "-1")
    assert _revision(engine) == PREVIOUS
    assert EXHIBITION not in _directions(engine)
