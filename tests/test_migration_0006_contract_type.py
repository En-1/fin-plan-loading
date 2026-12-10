"""Миграция 0006 — шестое измерение «Вид договора» и меры по показателю (F9.1).

Миграция меняет ГРАНУЛУ регистра на таблице С ДАННЫМИ, поэтому проверяется по постусловиям
на реальной БД, а не по константам:

  1) **бэкфилл**: строки, созданные ДО миграции, получают «С покупателем», их число не меняется,
     прочие поля не тронуты;
  2) **обратимость**: `upgrade → downgrade → upgrade` фактическим прогоном, со сверкой состава
     уникального ключа, индекса измерений и содержимого на каждом шаге (принцип V);
  3) **предусловия `downgrade`**: строка без массы или с видом договора ≠ «С покупателем»
     останавливает откат внятной причиной, а не портит данные;
  4) **состав справочников** и совпадение seed с каноном тестов.

⚠️ SQLite вместо MS SQL — вынужденно (docker на хосте недоступен). И здесь это не только вопрос
типов: перестройку уникального индекса SQLite выполняет пересборкой таблицы с переливкой строк,
а MS SQL — изменением индекса по месту. Совпадают ПОСТУСЛОВИЯ (число строк, состав ключа,
значения), не механика. Поведение MS SQL на боевых данных проверяется на приёмке
(specs/010-vid-dogovora-i-mery/quickstart.md) — тест этого не доказывает и не должен делать вид.

Целевая ревизия задаётся ЯВНО (`TARGET`), как в тестах `0003`/`0004`/`0005`: тест про вид
договора не должен переставать проверять своё поведение с приходом следующей миграции.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from tests.fixtures_planning import (
    DICT_CONTRACT_TYPES,
    DICT_DIRECTIONS_AFTER_0003,
    DICT_DIRECTIONS_AFTER_0006,
    DICT_INDICATOR_MEASURES_AFTER_0006,
    DICT_INDICATORS,
    DICT_MEASURES_AFTER_0006,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSIONS_DIR = REPO_ROOT / "migrations" / "versions"

DEFAULT_CONTRACT_TYPE = "С покупателем"
OTHER_CONTRACT_TYPE = "С давальцем"

_UQ_COLUMNS_5 = [
    "load_batch_id",
    "period",
    "indicator_code",
    "plan_kind_code",
    "direction_code",
    "analytic_group_code",
]
_UQ_COLUMNS_6 = [*_UQ_COLUMNS_5, "contract_type_code"]


def _load(filename: str) -> ModuleType:
    """Загрузить модуль миграции по пути: `migrations/versions` не является пакетом."""
    path = VERSIONS_DIR / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MIGRATION_0005 = _load("0005_capture_purge.py")
MIGRATION_0006 = _load("0006_contract_type_and_measures.py")

#: Ревизия, которую проверяет этот файл. НЕ `head` — см. докстринг модуля.
TARGET = MIGRATION_0006.revision
PREVIOUS = MIGRATION_0005.revision


def test_0006_follows_0005() -> None:
    assert MIGRATION_0006.down_revision == PREVIOUS


def test_default_contract_type_is_the_owner_decision() -> None:
    """«С покупателем» — решение владельца (task-spec F9, редакция 2), а не деталь реализации."""
    assert MIGRATION_0006.DEFAULT_CONTRACT_TYPE == DEFAULT_CONTRACT_TYPE
    assert MIGRATION_0006.CONTRACT_TYPES == (OTHER_CONTRACT_TYPE, DEFAULT_CONTRACT_TYPE)


@pytest.fixture
def migrated_db(tmp_path, monkeypatch):
    """Пустая SQLite-БД + alembic-конфиг, настроенные на прогон миграций репозитория."""
    db_path = tmp_path / "migration_0006.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    yield config, engine
    engine.dispose()


def _revision(engine) -> str:
    with engine.connect() as connection:
        return connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()


def _insert_legacy_rows(engine, *, count: int = 3) -> None:
    """Строки регистра по схеме ДО 0006 — как их оставила бы прежняя загрузка."""
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO load_batch (id, loaded_at, loaded_by, source_file, param_year,"
                " param_plan_kind, row_count, status) VALUES"
                " (1, '2026-08-01 10:00:00', 'op', 'ФинПланГод26.xlsx', 2026, 'Годовой',"
                f" {count}, 'succeeded')"
            )
        )
        for index in range(1, count + 1):
            connection.execute(
                text(
                    "INSERT INTO plan_output_fact (id, period, indicator_code, plan_kind_code,"
                    " direction_code, analytic_group_code, mass_g, load_batch_id) VALUES"
                    " (:id, '2026-01-01', 'План выпуска', 'Годовой', 'ВЭД', :group, :mass, 1)"
                ),
                {"id": index, "group": f"0000{index}", "mass": f"{index}00.50"},
            )


def _fact_rows(engine) -> list[tuple]:
    with engine.connect() as connection:
        return list(
            connection.execute(
                text(
                    "SELECT id, period, indicator_code, plan_kind_code, direction_code,"
                    " analytic_group_code, mass_g, load_batch_id FROM plan_output_fact"
                    " ORDER BY id"
                )
            )
        )


def _contract_types_in_facts(engine) -> set[str]:
    with engine.connect() as connection:
        return {
            row[0]
            for row in connection.execute(
                text("SELECT DISTINCT contract_type_code FROM plan_output_fact")
            )
        }


def _unique_constraints(engine) -> list[list[str]]:
    return [
        uc["column_names"]
        for uc in inspect(engine).get_unique_constraints("plan_output_fact")
    ]


def _dims_index(engine) -> list[str]:
    indexes = {
        ix["name"]: ix["column_names"] for ix in inspect(engine).get_indexes("plan_output_fact")
    }
    return indexes["ix_plan_output_fact_dims"]


def _count(engine, table: str) -> int:
    with engine.connect() as connection:
        return connection.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()


# --- 1. Бэкфилл --------------------------------------------------------------


def test_backfill_assigns_default_and_keeps_row_count(migrated_db) -> None:
    """Строки, загруженные ДО миграции, получают «С покупателем»; их число НЕ меняется.

    На боевом контуре это 1350 строк. Проверяется именно постусловие «столько же строк, все с
    дефолтом», потому что потерянная или размноженная строка не падает — она молча меняет числа
    у потребителя.
    """
    config, engine = migrated_db
    command.upgrade(config, PREVIOUS)
    _insert_legacy_rows(engine, count=3)
    before = _fact_rows(engine)

    command.upgrade(config, TARGET)

    after = _fact_rows(engine)
    assert len(after) == len(before) == 3
    # Прежние поля не тронуты: сверяем построчно, а не только количество.
    assert after == before
    assert _contract_types_in_facts(engine) == {DEFAULT_CONTRACT_TYPE}


def test_backfill_leaves_no_nulls(migrated_db) -> None:
    """После миграции `contract_type_code` заполнен у всех строк (колонка NOT NULL)."""
    config, engine = migrated_db
    command.upgrade(config, PREVIOUS)
    _insert_legacy_rows(engine, count=2)
    command.upgrade(config, TARGET)

    with engine.connect() as connection:
        nulls = connection.execute(
            text("SELECT COUNT(*) FROM plan_output_fact WHERE contract_type_code IS NULL")
        ).scalar_one()
    assert nulls == 0


def test_new_measures_are_empty_not_zero(migrated_db) -> None:
    """Новые меры у прежних строк ОТСУТСТВУЮТ, а не равны нулю: ноль — это значение."""
    config, engine = migrated_db
    command.upgrade(config, PREVIOUS)
    _insert_legacy_rows(engine, count=1)
    command.upgrade(config, TARGET)

    with engine.connect() as connection:
        row = connection.execute(
            text("SELECT revenue, margin, turnover_months FROM plan_output_fact")
        ).one()
    assert row == (None, None, None)


# --- 2. Обратимость ----------------------------------------------------------


def test_migration_is_reversible_on_a_database_with_data(migrated_db) -> None:
    """`upgrade → downgrade → upgrade` фактически, со сверкой ключа, индекса и содержимого.

    Проверка по константам была бы тавтологией: состав `_UQ_COLUMNS_6` совпадает с самим собой
    независимо от того, что делает `upgrade()`.
    """
    config, engine = migrated_db
    command.upgrade(config, PREVIOUS)
    _insert_legacy_rows(engine, count=3)
    legacy_rows = _fact_rows(engine)
    assert _unique_constraints(engine) == [_UQ_COLUMNS_5]

    command.upgrade(config, TARGET)
    assert _revision(engine) == TARGET
    assert _unique_constraints(engine) == [_UQ_COLUMNS_6]
    assert _dims_index(engine) == [
        "period",
        "indicator_code",
        "plan_kind_code",
        "direction_code",
        "analytic_group_code",
        "contract_type_code",
        "load_batch_id",
    ]
    after_upgrade = _fact_rows(engine)
    assert after_upgrade == legacy_rows

    command.downgrade(config, "-1")
    assert _revision(engine) == PREVIOUS
    # Ровно прежнее состояние: ключ на пяти измерениях, индекс без вида договора, те же строки.
    assert _unique_constraints(engine) == [_UQ_COLUMNS_5]
    assert _dims_index(engine) == [
        "period",
        "indicator_code",
        "plan_kind_code",
        "direction_code",
        "analytic_group_code",
        "load_batch_id",
    ]
    assert _fact_rows(engine) == legacy_rows
    columns = {c["name"] for c in inspect(engine).get_columns("plan_output_fact")}
    assert not columns & {"contract_type_code", "revenue", "margin", "turnover_months"}
    tables = set(inspect(engine).get_table_names())
    assert not tables & {
        "dict_plan_contract_type",
        "dict_plan_measure",
        "plan_indicator_measure",
    }

    command.upgrade(config, TARGET)
    assert _unique_constraints(engine) == [_UQ_COLUMNS_6]
    assert _fact_rows(engine) == legacy_rows
    assert _contract_types_in_facts(engine) == {DEFAULT_CONTRACT_TYPE}


def test_mass_g_becomes_nullable_and_returns_required(migrated_db) -> None:
    """Обязательность массы снимается на `upgrade` и возвращается на `downgrade`."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    nullable = {c["name"]: c["nullable"] for c in inspect(engine).get_columns("plan_output_fact")}
    assert nullable["mass_g"] is True
    assert nullable["contract_type_code"] is False

    command.downgrade(config, "-1")
    nullable = {c["name"]: c["nullable"] for c in inspect(engine).get_columns("plan_output_fact")}
    assert nullable["mass_g"] is False


# --- 3. Уникальность по шести измерениям -------------------------------------


def test_sixth_dimension_admits_two_facts_and_still_rejects_full_duplicate(
    migrated_db,
) -> None:
    """Две строки, различающиеся ТОЛЬКО видом договора, — разные факты, а не дубль.

    Это и есть смысл этапа: прежний ключ по пяти измерениям запретил бы вторую строку, то есть
    загрузка плана продаж была бы невозможна.
    """
    config, engine = migrated_db
    command.upgrade(config, PREVIOUS)
    _insert_legacy_rows(engine, count=1)
    command.upgrade(config, TARGET)

    insert = text(
        "INSERT INTO plan_output_fact (id, period, indicator_code, plan_kind_code,"
        " direction_code, analytic_group_code, contract_type_code, mass_g, load_batch_id)"
        " VALUES (:id, '2026-01-01', 'План выпуска', 'Годовой', 'ВЭД', '00001', :type, 1.0, 1)"
    )
    with engine.begin() as connection:
        connection.execute(insert, {"id": 100, "type": OTHER_CONTRACT_TYPE})
    assert _contract_types_in_facts(engine) == {DEFAULT_CONTRACT_TYPE, OTHER_CONTRACT_TYPE}

    with pytest.raises(Exception, match="UNIQUE|unique"), engine.begin() as connection:
        connection.execute(insert, {"id": 101, "type": OTHER_CONTRACT_TYPE})


# --- 4. Предусловия downgrade ------------------------------------------------


def test_downgrade_refuses_when_a_row_has_no_mass(migrated_db) -> None:
    """Возврат `mass_g` в NOT NULL остановлен: строка «Плана оборачиваемости» массы не несёт."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO load_batch (id, loaded_at, loaded_by, source_file, param_year,"
                " param_plan_kind, row_count, status) VALUES"
                " (1, '2026-08-01 10:00:00', 'op', 'об-ть.xlsx', 2026, 'Годовой', 1,"
                " 'succeeded')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO plan_output_fact (id, period, indicator_code, plan_kind_code,"
                " direction_code, analytic_group_code, contract_type_code, turnover_months,"
                " load_batch_id) VALUES (1, '2026-01-01', 'План оборачиваемости', 'Годовой',"
                " 'ВЭД', '00001', :type, 0.5, 1)"
            ),
            {"type": DEFAULT_CONTRACT_TYPE},
        )

    with pytest.raises(RuntimeError, match="без массы"):
        command.downgrade(config, "-1")

    # Остановка произошла ДО первого ALTER: схема и данные не тронуты.
    assert _revision(engine) == TARGET
    assert _unique_constraints(engine) == [_UQ_COLUMNS_6]
    assert _count(engine, "plan_output_fact") == 1


def test_downgrade_refuses_when_another_contract_type_is_used(migrated_db) -> None:
    """Снятие измерения схлопнуло бы разные факты в дубли — откат останавливается."""
    config, engine = migrated_db
    command.upgrade(config, PREVIOUS)
    _insert_legacy_rows(engine, count=1)
    command.upgrade(config, TARGET)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO plan_output_fact (id, period, indicator_code, plan_kind_code,"
                " direction_code, analytic_group_code, contract_type_code, mass_g,"
                " load_batch_id) VALUES (2, '2026-01-01', 'План выпуска', 'Годовой', 'ВЭД',"
                " '00001', :type, 5.0, 1)"
            ),
            {"type": OTHER_CONTRACT_TYPE},
        )

    with pytest.raises(RuntimeError, match="видом договора"):
        command.downgrade(config, "-1")

    assert _revision(engine) == TARGET
    assert _count(engine, "plan_output_fact") == 2


def test_downgrade_refuses_when_a_new_measure_holds_data(migrated_db) -> None:
    """Откат не снимает колонку меры, в которой есть значения.

    Найдено гейтом ревью: строка «Плана продаж» с видом договора «С покупателем» и заполненными
    выручкой и маржой проходила ОБА прежних предусловия, а `drop_column` уносил выручку и маржу
    БЕЗ ошибки — тихая потеря данных, которую принцип III запрещает. Симметрично проверке массы.
    """
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO load_batch (id, loaded_at, loaded_by, source_file, param_year,"
                " param_plan_kind, row_count, status) VALUES"
                " (1, '2026-08-01 10:00:00', 'op', 'Продажи.xlsx', 2026, 'Годовой', 1,"
                " 'succeeded')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO plan_output_fact (id, period, indicator_code, plan_kind_code,"
                " direction_code, analytic_group_code, contract_type_code, mass_g, revenue,"
                " margin, load_batch_id) VALUES (1, '2026-01-01', 'План продаж', 'Годовой',"
                " 'ВЭД', '00001', :type, 10.0, 100.0, 26.4, 1)"
            ),
            {"type": DEFAULT_CONTRACT_TYPE},
        )

    with pytest.raises(RuntimeError, match="заполненной мерой"):
        command.downgrade(config, "-1")

    # Остановка ДО первого DDL: схема и значения мер на месте.
    assert _revision(engine) == TARGET
    with engine.connect() as connection:
        row = connection.execute(
            text("SELECT revenue, margin FROM plan_output_fact")
        ).one()
    assert row == (100.0, 26.4)


def test_upgrade_refuses_when_dictionary_already_holds_new_values(migrated_db) -> None:
    """Справочник не в ожидаемом состоянии — остановка, а не «успешный» no-op (приём 0003)."""
    config, engine = migrated_db
    command.upgrade(config, PREVIOUS)
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO dict_plan_direction (code, name, is_active) VALUES ('ОСП','ОСП',1)")
        )

    with pytest.raises(RuntimeError, match="уже есть значения"):
        command.upgrade(config, TARGET)


# --- 5. Состав справочников --------------------------------------------------


def test_dictionaries_after_upgrade_have_the_expected_content(migrated_db) -> None:
    config, engine = migrated_db
    command.upgrade(config, TARGET)

    with engine.connect() as connection:
        contract_types = list(
            connection.execute(
                text("SELECT code, name FROM dict_plan_contract_type ORDER BY code")
            )
        )
        measures = list(
            connection.execute(
                text("SELECT code, name, unit, is_additive FROM dict_plan_measure ORDER BY code")
            )
        )
        link = list(
            connection.execute(
                text(
                    "SELECT indicator_code, measure_code FROM plan_indicator_measure"
                    " ORDER BY indicator_code, measure_code"
                )
            )
        )
        indicators = {
            row[0] for row in connection.execute(text("SELECT code FROM dict_plan_indicator"))
        }
        directions = {
            row[0] for row in connection.execute(text("SELECT code FROM dict_plan_direction"))
        }

    assert [tuple(row) for row in contract_types] == sorted(DICT_CONTRACT_TYPES)
    assert [(code, name, unit, bool(additive)) for code, name, unit, additive in measures] == sorted(
        DICT_MEASURES_AFTER_0006
    )
    assert [tuple(row) for row in link] == sorted(DICT_INDICATOR_MEASURES_AFTER_0006)
    assert indicators == {code for code, _ in DICT_INDICATORS}
    assert directions == {code for code, _ in DICT_DIRECTIONS_AFTER_0006}
    assert len(directions) == 9


def test_turnover_is_the_only_non_additive_measure(migrated_db) -> None:
    """Аддитивность объявлена ДАННЫМИ: потребитель не должен догадываться про месяцы."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    with engine.connect() as connection:
        non_additive = {
            row[0]
            for row in connection.execute(
                text("SELECT code FROM dict_plan_measure WHERE is_additive = 0")
            )
        }
    assert non_additive == {"turnover_months"}


def test_existing_dictionary_values_are_not_renamed(migrated_db) -> None:
    """«ОСП» — новое девятое направление, а НЕ возврат канона, уведённого миграцией 0003."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    with engine.connect() as connection:
        directions = {
            row[0] for row in connection.execute(text("SELECT code FROM dict_plan_direction"))
        }
    assert {"ОПТ заявки", "ОПТ остатки", "ОСП"} <= directions
    assert not {"ОСП заявки", "Остатки ОСП"} & directions


def test_seed_matches_test_canon() -> None:
    """Seed 0006 == канон `tests/fixtures_planning.py`, на котором стоят тесты записи.

    Расхождение означало бы, что тестовая БД не воспроизводит реальную, и happy-path доказывал
    бы не то (та же связка, что `test_dictionary_after_migrations_matches_test_canon` для 0003).
    """
    assert MIGRATION_0006.MEASURES == DICT_MEASURES_AFTER_0006
    assert MIGRATION_0006.INDICATOR_MEASURES == DICT_INDICATOR_MEASURES_AFTER_0006
    assert tuple((code, code) for code in MIGRATION_0006.CONTRACT_TYPES) == tuple(
        sorted(DICT_CONTRACT_TYPES)
    )
    assert set(MIGRATION_0006.NEW_INDICATORS) | {"План выпуска"} == {
        code for code, _ in DICT_INDICATORS
    }
    # 028/П.2: канон фикстур уехал на «после 0019» — сверка 0006 со СВОИМ этапом.
    assert set(MIGRATION_0006.NEW_DIRECTIONS) == {code for code, _ in DICT_DIRECTIONS_AFTER_0006} - {
        code for code, _ in DICT_DIRECTIONS_AFTER_0003
    }
