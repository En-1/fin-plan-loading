"""Схема регистра «План выпуска» (F2) — проверки на уровне метаданных.

Только схема: F2 не добавляет парсинг/запись/endpoint (это F3/F4), поэтому тест
проверяет контракт схемы (таблицы, натуральный ключ версии, FK измерений) и
кросс-диалектную валидность DDL (create_all на SQLite, как в остальных тестах).
"""
from __future__ import annotations

from sqlalchemy import create_engine, inspect

from db.models import Base, LoadBatch, PlanOutputFact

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
    """Идемпотентность версии: UNIQUE по (load_batch_id + 5 измерений)."""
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
    ]


def test_all_dimension_and_batch_foreign_keys_present() -> None:
    """FK на все 4 измерения + реальный FK на журнал загрузок."""
    targets = {
        next(iter(fk.constraint.columns)).name: fk.column.table.name
        for fk in PlanOutputFact.__table__.foreign_keys
    }
    assert targets == {
        "indicator_code": "dict_plan_indicator",
        "plan_kind_code": "dict_plan_kind",
        "direction_code": "dict_plan_direction",
        "analytic_group_code": "dict_analytic_group",
        "load_batch_id": "load_batch",
    }


def test_mass_g_is_the_only_resource_with_two_decimals() -> None:
    """Этап 1 — единственный ресурс mass_g, DECIMAL(18,2)."""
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
