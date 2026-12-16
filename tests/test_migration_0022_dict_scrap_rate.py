"""Миграция 0022 — справочник «% планового брака» групп `dict_scrap_rate` (033/П.3).

Канон `test_migration_0016_plan_version.py` (последняя [Δ]-миграция, создающая
таблицу): структура после `upgrade` (колонки/типы/nullable, PK, UNIQUE, FK),
`upgrade → downgrade → upgrade` на пустой таблице, guard отката
`_assert_no_rates` — отказ ДО DDL, если владелец уже задал хоть одну долю
(FK-защита паттерна 0019 неприменима буквально: на `dict_scrap_rate` нет
обратных ссылок — тихая потеря здесь это данные самого справочника, канон
0016/0021), суждение литералов `db.models` ↔ 0022 (грабля F8.3) и компиляция
DDL под целевой диалект — SQLite типы с вариантами не воспроизводит (грабля
`func.now()`, pitfalls).

СИД ПУСТ — предустановленных долей нет («отсутствие записи = 0%» живо сразу);
инвариант UNIQUE группы проверяется вставкой. Чтение справочника в операнды
(REQ-3) закрыто тестами `test_plan_versions.py` (с/без записи), не миграцией.

Имя ревизии ≤ 32 — сверяем явно; скан длин ВСЕХ ревизий живёт отдельным тестом
`test_migration_0014_purge_run_balances_limit.py::test_all_revision_ids_fit_
alembic_version_column` — здесь не дублируется.
"""
from __future__ import annotations

import importlib.util
from decimal import Decimal
from pathlib import Path
from types import ModuleType

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.dialects import mssql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.schema import CreateTable

from db.models import AnalyticGroup, ScrapRate

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSIONS_DIR = REPO_ROOT / "migrations" / "versions"


def _load(filename: str) -> ModuleType:
    """Загрузить модуль миграции по пути: `migrations/versions` не является пакетом."""
    path = VERSIONS_DIR / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MIGRATION_0021 = _load("0021_plan_version_parent.py")
MIGRATION_0022 = _load("0022_dict_scrap_rate.py")

#: Ревизия, которую проверяет этот файл. НЕ `head` — см. докстринг 0003.
TARGET = MIGRATION_0022.revision
PREVIOUS = MIGRATION_0021.revision

TABLE = "dict_scrap_rate"

#: Группа сидов 0002 (зеркало источника 00001..00010) — честный FK-операнд вставки.
GROUP = "00001"


@pytest.fixture
def migrated_db(tmp_path, monkeypatch):
    """Пустая SQLite-БД + alembic-конфиг, настроенные на прогон миграций репозитория."""
    db_path = tmp_path / "migration_0022.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    yield config, engine
    engine.dispose()


def _revision(engine) -> str:
    with engine.connect() as connection:
        return connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()


def _rates(engine) -> dict[str, Decimal]:
    """Доли справочника по коду группы — сверка содержимого после шагов миграции.

    Значение через `Decimal(str(...))`: SQLite отдаёт NUMERIC числом без
    хвостовых нулей (0.05, не 0.0500) — сравнение строк было бы о форматировании
    драйвера, не о данных.
    """
    with engine.connect() as connection:
        return {
            row[0]: Decimal(str(row[1]))
            for row in connection.execute(
                text(f"SELECT analytic_group_code, rate FROM {TABLE}")
            )
        }


def _insert_rate(engine, *, group: str = GROUP, rate: str = "0.0500") -> None:
    """Вставка доли группы прямым INSERT: база живёт своей схемой (паттерн 0016)."""
    with engine.begin() as connection:
        connection.execute(
            text(
                f"INSERT INTO {TABLE} (analytic_group_code, rate) VALUES (:group, :rate)"
            ),
            {"group": group, "rate": rate},
        )


# --- 0. Структура цепочки ------------------------------------------------------


def test_0022_follows_0021() -> None:
    assert MIGRATION_0022.down_revision == PREVIOUS


def test_revision_id_fits_alembic_version_column() -> None:
    """`alembic_version.version_num` — VARCHAR(32) на MS SQL (грабля 0002): длина
    имени ревизии обязана влезать; SQLite длину не проверяет — сверяем явно."""
    assert len(MIGRATION_0022.revision) <= 32
    assert MIGRATION_0022.revision == "0022_dict_scrap_rate"


# --- 1. upgrade: структура и пустой сид ----------------------------------------


def test_upgrade_creates_table_with_expected_columns(migrated_db) -> None:
    config, engine = migrated_db
    command.upgrade(config, PREVIOUS)
    assert not inspect(engine).has_table(TABLE)

    command.upgrade(config, TARGET)
    assert _revision(engine) == TARGET
    inspector = inspect(engine)
    assert inspector.has_table(TABLE)
    actual = {
        col["name"]: (str(col["type"]), col["nullable"])
        for col in inspector.get_columns(TABLE)
    }
    for name, type_name, nullable in (
        ("id", "INTEGER", False),
        ("analytic_group_code", "VARCHAR", False),
        ("rate", "NUMERIC", False),
        ("created_at", "DATETIME", False),
        ("updated_at", "DATETIME", False),
    ):
        assert name in actual, f"{TABLE}.{name} отсутствует"
        got_type, got_nullable = actual[name]
        assert type_name in got_type, f"{TABLE}.{name}: {got_type} ≠ {type_name}"
        assert got_nullable is nullable, f"{TABLE}.{name}.nullable ≠ {nullable}"
    assert actual["analytic_group_code"][0] == "VARCHAR(5)"
    assert "NUMERIC(6, 4)" in actual["rate"][0]
    assert set(inspector.get_pk_constraint(TABLE)["constrained_columns"]) == {"id"}
    # FK → уникальный код группы справочника (зеркало источника); UNIQUE доли на
    # одну группу — «справочник без периода, группа одна на строку» (REQ-3).
    fks = {
        (fk["referred_table"], tuple(fk["referred_columns"]))
        for fk in inspector.get_foreign_keys(TABLE)
    }
    assert ("dict_analytic_group", ("code",)) in fks
    unique = {
        tuple(ux["column_names"])
        for ux in inspector.get_unique_constraints(TABLE)
    }
    assert ("analytic_group_code",) in unique
    # СИД ПУСТ: предустановленных долей нет — «отсутствие записи = 0%» живо сразу.
    assert _rates(engine) == {}


def test_upgrade_invariant_rejects_duplicate_group(migrated_db) -> None:
    """UNIQUE группы живёт в схеме: вторая доля той же группы отвергается СУБД."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _insert_rate(engine)
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            text(
                f"INSERT INTO {TABLE} (analytic_group_code, rate) VALUES (:group, '0.1000')"
            ),
            {"group": GROUP},
        )
    assert _rates(engine) == {GROUP: Decimal("0.05")}


# --- 2. цикл и guard отката ----------------------------------------------------


def test_upgrade_downgrade_upgrade_cycle_on_empty_table(migrated_db) -> None:
    """Цикл на ПУСТОМ справочнике: таблица уходит и возвращается, ревизии
    чередуются — сид пуст, потерь нет."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)

    command.downgrade(config, PREVIOUS)
    assert _revision(engine) == PREVIOUS
    assert not inspect(engine).has_table(TABLE)

    command.upgrade(config, TARGET)
    assert _revision(engine) == TARGET
    _insert_rate(engine, rate="0.1500")
    assert _rates(engine) == {GROUP: Decimal("0.15")}


def test_downgrade_refuses_before_ddl_when_rates_exist(migrated_db) -> None:
    """Живая доля владельца — откат отказывает ДО DDL: редакция справочника не
    теряется молча (справочник правится через экран; DROP обнулил бы её);
    схема остаётся накатанной, данные живы."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)
    _insert_rate(engine)

    with pytest.raises(RuntimeError, match=f"{TABLE} содержит 1 запис"):
        command.downgrade(config, PREVIOUS)
    # Отказ ДО любых DDL: ревизия и таблица на месте, доля жива.
    assert _revision(engine) == TARGET
    assert inspect(engine).has_table(TABLE)
    assert _rates(engine) == {GROUP: Decimal("0.05")}


def test_downgrade_succeeds_when_table_is_empty(migrated_db) -> None:
    """Таблица пуста (никто не задавал доли) — откат чистый: guard не ловит
    лишнего."""
    config, engine = migrated_db
    command.upgrade(config, TARGET)

    command.downgrade(config, PREVIOUS)
    assert _revision(engine) == PREVIOUS
    assert not inspect(engine).has_table(TABLE)


# --- 3. компиляция под целевой диалект и суждение литералов (грабля F8.3) ------


def test_create_table_compiles_under_mssql_dialect() -> None:
    """DDL модели под целевым диалектом: NVARCHAR(5) / NUMERIC(6, 4) /
    именованный FK на уникальный код группы (модель и миграция — одна таблица)."""
    ddl = str(CreateTable(ScrapRate.__table__).compile(dialect=mssql.dialect()))
    assert "NVARCHAR(5)" in ddl
    assert "NUMERIC(6, 4)" in ddl
    assert f"FOREIGN KEY(analytic_group_code) REFERENCES {AnalyticGroup.__tablename__} (code)" in ddl


def test_model_literals_match_migration() -> None:
    """Сведение литералов: FK (имя и адрес) и типы/nullable колонок в модели и
    миграции — одни и те же (грабля F8.3). UNIQUE в модели — флаг колонки
    (паттерн dict_* 0001/0002), в миграции — именованный `UniqueConstraint`
    `UNIQUE_NAME`; состав (одна колонка группы) пинит структура-тест
    инспектором, здесь — флаг модели и константа имени."""
    model = ScrapRate.__table__
    # FK: имя и адрес — модель ↔ миграция.
    model_fk = next(iter(model.foreign_keys))
    assert model_fk.target_fullname == "dict_analytic_group.code"
    assert model_fk.constraint.name == MIGRATION_0022.FK_NAME
    assert MIGRATION_0022.UNIQUE_NAME == "uq_dict_scrap_rate_group"
    assert model.columns["analytic_group_code"].unique is True
    # Типы/nullable модели — те же литералы, что структура-тест пинит в миграции.
    for name, expected_mssql in (
        ("analytic_group_code", "NVARCHAR(5)"),
        ("rate", "NUMERIC(6, 4)"),
    ):
        col = model.columns[name]
        assert col.nullable is False, f"{name}.nullable ≠ False"
        compiled = str(col.type.compile(mssql.dialect()))
        assert compiled == expected_mssql, f"{name}: {compiled} ≠ {expected_mssql}"

