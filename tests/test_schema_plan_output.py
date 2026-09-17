"""Схема регистра «План выпуска» (F2) — проверки на уровне метаданных.

Только схема: F2 не добавляет парсинг/запись/endpoint (это F3/F4), поэтому тест
проверяет контракт схемы (таблицы, натуральный ключ версии, FK измерений) и
кросс-диалектную валидность DDL (create_all на SQLite, как в остальных тестах).
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

from sqlalchemy import create_engine, inspect

from app.planning import measures
from app.planning.layouts import MASS_MAX, MASS_MIN
from db.models import Base, LoadBatch, PlanOutputFact


def _load_migration(filename: str) -> ModuleType:
    """Загрузить модуль миграции: `migrations/versions` не является пакетом."""
    path = Path(__file__).resolve().parents[1] / "migrations" / "versions" / filename
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MIGRATION_0006 = _load_migration("0006_contract_type_and_measures.py")
MIGRATION_0008 = _load_migration("0008_mass_fine_measure.py")

REGISTER_TABLES = {
    "dict_plan_indicator",
    "dict_plan_kind",
    "dict_plan_direction",
    "dict_analytic_group",
    "load_batch",
    "plan_output_fact",
}


def test_register_tables_present_in_metadata() -> None:
    assert set(Base.metadata.tables) >= REGISTER_TABLES


def test_version_natural_key_is_unique_within_batch() -> None:
    """Идемпотентность версии: UNIQUE по (load_batch_id + 6 измерений).

    Шестое измерение — `contract_type_code` (F9.1): прежний ключ по пяти измерениям запретил бы
    две строки, различающиеся только видом договора, то есть сделал бы загрузку плана продаж
    невозможной.
    """
    uq = {
        c.name: c
        for c in PlanOutputFact.__table__.constraints
        if c.__class__.__name__ == "UniqueConstraint"
    }
    assert "uq_plan_output_fact_version" in uq
    cols = [c.name for c in uq["uq_plan_output_fact_version"].columns]
    assert cols == [
        "load_batch_id",
        "period",
        "indicator_code",
        "plan_kind_code",
        "direction_code",
        "analytic_group_code",
        "contract_type_code",
    ]


def test_all_dimension_and_batch_foreign_keys_present() -> None:
    """FK на все 5 справочников измерений + реальный FK на журнал загрузок.

    Пять, а не шесть: `period` — не справочник. Вид договора добавлен в F9.1.
    """
    targets = {
        next(iter(fk.constraint.columns)).name: fk.column.table.name
        for fk in PlanOutputFact.__table__.foreign_keys
    }
    assert targets == {
        "indicator_code": "dict_plan_indicator",
        "plan_kind_code": "dict_plan_kind",
        "direction_code": "dict_plan_direction",
        "analytic_group_code": "dict_analytic_group",
        "contract_type_code": "dict_plan_contract_type",
        "load_batch_id": "load_batch",
    }


def test_mass_g_is_a_resource_with_two_decimals() -> None:
    """Масса — DECIMAL(18,2). Единственным ресурсом она была до F9.1 (см. проверки ниже)."""
    mass = PlanOutputFact.__table__.c.mass_g
    assert mass.type.precision == 18
    assert mass.type.scale == 2


def test_load_batch_as_of_nullable_rest_required() -> None:
    cols = LoadBatch.__table__.c
    assert cols.as_of.nullable is True
    for name in ("loaded_at", "loaded_by", "source_file", "param_year", "status"):
        assert cols[name].nullable is False


def test_ddl_creates_on_sqlite() -> None:
    """DDL кросс-диалектен: BigInteger→Integer на SQLite, схема создаётся."""
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    names = set(inspect(engine).get_table_names())
    assert names >= REGISTER_TABLES
    engine.dispose()


# ---------------------------------------------------------------------------
# F9.1 — шестое измерение и меры (specs/010-vid-dogovora-i-mery/data-model.md)
# ---------------------------------------------------------------------------

F9_TABLES = {"dict_plan_contract_type", "dict_plan_measure", "plan_indicator_measure"}


def test_f9_tables_present_in_metadata() -> None:
    assert set(Base.metadata.tables) >= F9_TABLES


def test_dimension_index_includes_contract_type() -> None:
    """Индекс выборки текущей версии обязан нести шестое измерение — иначе окно
    `row_number()` схлопнет разные факты (research R5)."""
    index = next(
        ix for ix in PlanOutputFact.__table__.indexes if ix.name == "ix_plan_output_fact_dims"
    )
    assert [c.name for c in index.columns] == [
        "period",
        "indicator_code",
        "plan_kind_code",
        "direction_code",
        "analytic_group_code",
        "contract_type_code",
        "load_batch_id",
    ]


def test_measure_columns_have_declared_precision() -> None:
    """Деньги — DECIMAL(18,2), месяцы — DECIMAL(9,2).

    Подмена точности DDL не ломает, поэтому была бы видна только на боевой БД — тот же класс
    граблей, что `UnicodeText → NTEXT`.
    """
    cols = PlanOutputFact.__table__.c
    for name in ("mass_g", "revenue", "margin", "mass_fine_g"):
        assert (cols[name].type.precision, cols[name].type.scale) == (18, 2), name
    assert (cols.turnover_months.type.precision, cols.turnover_months.type.scale) == (9, 2)


def test_measures_are_optional_and_contract_type_is_not() -> None:
    """Мера может отсутствовать (отсутствие != ноль); вид договора заполнен всегда."""
    cols = PlanOutputFact.__table__.c
    for name in ("mass_g", "revenue", "margin", "turnover_months", "mass_fine_g"):
        assert cols[name].nullable is True, name
    assert cols.contract_type_code.nullable is False


def test_measure_codes_match_register_columns() -> None:
    """Код меры = имя колонки регистра, в ОБЕ стороны.

    Это единственное, что связывает объявление мер (данные) с физическим ресурсом (схема).
    Расхождение не падает: валидация проверяла бы не то поле, которое пишется.
    """
    columns = set(PlanOutputFact.__table__.c.keys())
    assert set(measures.MEASURE_CODES) <= columns
    declared = {measure for _, measure in MIGRATION_0006.INDICATOR_MEASURES} | {
        MIGRATION_0008.MEASURE_CODE
    }
    assert declared <= set(measures.MEASURE_CODES)
    seeded_codes = {code for code, *_ in MIGRATION_0006.MEASURES} | {MIGRATION_0008.MEASURE_CODE}
    assert seeded_codes == set(measures.MEASURE_CODES)


def test_default_contract_type_matches_schema_default() -> None:
    """Константа пути записи совпадает с `DEFAULT` схемы и с seed миграции.

    Значение живёт в двух местах (решение clarify: `DEFAULT` в схеме — авторитетный источник,
    подстановка на записи — явная и логируемая). Двум местам нужен тест, иначе они разъедутся,
    и «дефолт применён» окажется другим значением, чем «дефолт в схеме».
    """
    server_default = PlanOutputFact.__table__.c.contract_type_code.server_default
    assert server_default is not None
    assert server_default.arg == measures.DEFAULT_CONTRACT_TYPE
    assert MIGRATION_0006.DEFAULT_CONTRACT_TYPE == measures.DEFAULT_CONTRACT_TYPE
    assert measures.DEFAULT_CONTRACT_TYPE in MIGRATION_0006.CONTRACT_TYPES


def test_mass_range_agrees_between_layouts_and_measures() -> None:
    """Диапазон массы объявлен в двух местах — они обязаны совпадать.

    `layouts.MASS_MIN/MASS_MAX` использует парсер (отсекает величину, на которой падает сама
    конвертация в `Decimal`), `measures.MEASURE_RANGE` — запись. Расхождение не упадёт: парсер
    отсечёт по одному пределу, writer — по другому, и часть значений будет приниматься или
    отклоняться не там, где написано в контракте.
    """
    assert measures.MEASURE_RANGE[measures.MASS] == (MASS_MIN, MASS_MAX)


def test_measure_metadata_lives_in_data_only() -> None:
    """Единицы и аддитивность объявлены ДАННЫМИ, а не копией в коде.

    Копия в `src/` была бы вторым источником правды: код читал бы её, потребитель — справочник,
    и разойтись они могли бы молча. Состав seed сверяется с каноном тестов отдельно
    (`test_migration_0006_contract_type.py::test_seed_matches_test_canon`), а состояние БД после
    миграции — `test_turnover_is_the_only_non_additive_measure`.
    """
    assert not hasattr(measures, "MEASURE_UNIT")
    assert not hasattr(measures, "MEASURE_IS_ADDITIVE")
    seeded_units = {code: unit for code, _, unit, _ in MIGRATION_0006.MEASURES}
    seeded_units[MIGRATION_0008.MEASURE_CODE] = MIGRATION_0008.MEASURE_UNIT
    assert seeded_units == {
        "mass_g": "грамм",
        "revenue": "рубль",
        "margin": "рубль",
        "turnover_months": "месяц",
        "mass_fine_g": "грамм",
    }


#: Колонки, тип которых у миграции и модели РАЗЛИЧАЕТСЯ ПО ИЗВЕСТНОЙ ПРИЧИНЕ и не относится
#: к F9.1: миграция `0002` объявила их `BigInteger` без SQLite-варианта, а модели — через
#: `_bigint_identity()` (BIGINT на MS SQL, INTEGER на SQLite, иначе на SQLite нет автоинкремента).
#: Расхождение зафиксировано ещё в `tests/test_migration_0004_capture.py` и здесь исключается
#: осознанно, а не замалчивается.
_TYPE_MISMATCH_KNOWN = {("plan_output_fact", "id"), ("plan_output_fact", "load_batch_id")}


def _snapshot(engine, tables: tuple[str, ...]) -> dict:
    """Снимок схемы для сравнения «миграция ↔ модели».

    Сравниваются только сопоставимые аспекты. Исключено намеренно, с причинами:

    * **тип у колонок из `_TYPE_MISMATCH_KNOWN`** — известный кросс-диалектный вариант;
    * **`default` у булевых колонок** — проектная конвенция: миграции ставят `server_default`
      (`is_active`, `is_additive`), модели — клиентский `default=True`, как в справочниках
      `0001`/`0002`. Это расхождение старше F9.1 и одинаково у всех справочников;
    * **способ объявления уникальности `code`** — миграция создаёт `UNIQUE`-констрейнт ПЛЮС
      отдельный индекс, модель — один уникальный индекс (`unique=True, index=True`); физически
      обе формы дают уникальный индекс по `code`, поэтому констрейнты и уникальные индексы
      сливаются в одно множество, а индексы сравниваются по СОСТАВУ КОЛОНОК, а не по имени.
      Имена индексов регистра проверяются отдельно (`test_dimension_index_includes_contract_type`).

    Всё остальное сравнивается строго: имена, обязательность, типы мер и измерений, состав
    уникального ключа версии, состав индекса измерений, цели внешних ключей и `DEFAULT` вида
    договора.
    """
    inspector = inspect(engine)
    snapshot = {}
    for table in tables:
        columns = []
        for column in inspector.get_columns(table):
            type_ = (
                None
                if (table, column["name"]) in _TYPE_MISMATCH_KNOWN
                else str(column["type"])
            )
            default = (
                None
                if str(column["type"]).upper().startswith("BOOL")
                else str(column.get("default"))
            )
            columns.append((column["name"], type_, column["nullable"], default))

        unique = {
            tuple(uc["column_names"]) for uc in inspector.get_unique_constraints(table)
        } | {
            tuple(ix["column_names"]) for ix in inspector.get_indexes(table) if ix["unique"]
        }
        snapshot[table] = {
            "columns": sorted(columns),
            "pk": inspector.get_pk_constraint(table)["constrained_columns"],
            "unique": sorted(unique),
            "indexes": sorted(
                {tuple(ix["column_names"]) for ix in inspector.get_indexes(table)}
            ),
            "fk": sorted(
                (
                    tuple(fk["constrained_columns"]),
                    fk["referred_table"],
                    tuple(fk["referred_columns"]),
                )
                for fk in inspector.get_foreign_keys(table)
            ),
        }
    return snapshot


def test_plan_tables_match_migrations(tmp_path, monkeypatch) -> None:
    """Схема из миграций == схема из моделей для плановых таблиц.

    Паритет проверяется прогоном alembic, а не чтением кода: модель и миграция — два описания
    одной схемы, и разойдясь, они не падают (приложение работает по модели, БД живёт по
    миграции) до первой колонки, которой нет в одном из описаний. Приём взят из
    `tests/test_migration_0004_capture.py`, где так же сверяется контур захвата.
    """
    from alembic import command
    from alembic.config import Config

    repo_root = Path(__file__).resolve().parents[1]
    db_path = tmp_path / "from_migrations.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    config = Config(str(repo_root / "alembic.ini"))
    config.set_main_option("script_location", str(repo_root / "migrations"))
    command.upgrade(config, "head")

    migrated = create_engine(f"sqlite:///{db_path.as_posix()}")
    models_path = tmp_path / "from_models.db"
    models = create_engine(f"sqlite:///{models_path.as_posix()}")
    Base.metadata.create_all(models)

    tables = ("plan_output_fact", *sorted(F9_TABLES))
    try:
        assert _snapshot(migrated, tables) == _snapshot(models, tables)
    finally:
        migrated.dispose()
        models.dispose()


# ---------------------------------------------------------------------------
# F10 — признак очистки версии и журнал удалений: типы на MS SQL.
#
# Компиляцией DDL под mssql-диалект, потому что SQLite подменяет типы молча и боевые
# расхождения (`UnicodeText` → устаревший `NTEXT`, `DateTime` → грубый `DATETIME` вместо
# `DATETIME2`) на нём не видны вовсе. Тот же приём, что в `tests/test_capture_schema.py`.
# ---------------------------------------------------------------------------


def _mssql_ddl(table) -> str:  # noqa: ANN001
    from sqlalchemy.dialects import mssql
    from sqlalchemy.schema import CreateTable

    return str(CreateTable(table).compile(dialect=mssql.dialect()))


def test_rows_purged_marker_is_datetime2_on_mssql() -> None:
    """Отметка очистки сравнивается с `loaded_at` (тоже DATETIME2): типы обязаны совпадать.

    Грубый `DATETIME` (округление ~3,3 мс) записался бы без ошибки, и расхождение всплыло бы
    только на боевой БД — тот же класс граблей, что подмена `UnicodeText` на `NTEXT`.
    """
    ddl = _mssql_ddl(LoadBatch.__table__)
    assert "rows_purged_at DATETIME2" in ddl
    # И признак ОБЯЗАН быть необязательным: NULL — это «строки на месте», а не заглушка.
    assert "rows_purged_at DATETIME2 NULL" in ddl or "rows_purged_at DATETIME2," in ddl


def test_plan_purge_journal_identifier_is_bigint_identity_on_mssql() -> None:
    """`purge_id` — BIGINT IDENTITY: журнал append-only, счётчик не должен переполниться."""
    from db.models import PlanBatchPurge

    ddl = _mssql_ddl(PlanBatchPurge.__table__)
    assert "purge_id BIGINT NOT NULL IDENTITY" in ddl
    assert "load_batch_id BIGINT NOT NULL" in ddl


def test_plan_purge_text_columns_are_nvarchar_not_ntext_on_mssql() -> None:
    """`NVARCHAR(n)`, а не `NTEXT`: последний устарел и не индексируется (грабля F8.1)."""
    from db.models import PlanBatchPurge

    ddl = _mssql_ddl(PlanBatchPurge.__table__)
    assert "mode NVARCHAR(10) NOT NULL" in ddl
    assert "requested_by NVARCHAR(255) NOT NULL" in ddl
    assert "NTEXT" not in ddl


def test_plan_purge_run_timestamps_are_datetime2_on_mssql() -> None:
    """Оба момента прогона — DATETIME2: иначе `finished_at - started_at` уходит в минус."""
    from db.models import PlanBatchPurge

    ddl = _mssql_ddl(PlanBatchPurge.__table__)
    assert "started_at DATETIME2 " in ddl
    assert "finished_at DATETIME2" in ddl


def test_plan_purge_journal_references_load_batch() -> None:
    """FK на `load_batch` — в МОДЕЛИ, не только в миграции.

    Зеркало негативной ассерции `test_capture_schema.py` про отсутствие FK у аудита захвата:
    там версия удаляется целиком и ключ невозможен, здесь запись версии не удаляется никогда,
    и ключ закрепляет это требование технически.
    """
    from db.models import PlanBatchPurge

    referred = {
        (fk.column.table.name, fk.parent.name)
        for fk in PlanBatchPurge.__table__.foreign_keys
    }
    assert referred == {("load_batch", "load_batch_id")}
