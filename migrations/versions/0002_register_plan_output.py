"""Регистр «План выпуска»: справочники измерений, журнал загрузок, факт.

Создаёт схему регистра сведений «План выпуска» (F2) по контракту
specs/001-registr-plan-vypuska/data-model.md:
  - справочники измерений: dict_plan_indicator / dict_plan_kind /
    dict_plan_direction (локальные) + dict_analytic_group (зеркало источника);
  - журнал загрузок load_batch (append-only, аудит/версия — принцип III);
  - регистр plan_output_fact (натуральный ключ = 5 измерений в рамках версии,
    ресурс mass_g), с FK на все 4 справочника измерений и на load_batch.

Стартовый seed (решение /speckit-clarify F2):
  - локальные справочники — коды кириллицей = метка (закрытые контрактные перечни);
  - dict_analytic_group — снапшот источника
    `bigsoft5_bi_storage.dbo.Справочники.АналитическиеГруппы` (Код 00001..00010);
    постоянная синхронизация зеркала — вне F2.

Greenfield (0 строк регистра) → риск данных при downgrade минимален.

Revision ID: 0002_register_plan_output
Revises: 0001_initial
Create Date: 2026-07-29
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mssql

revision: str = "0002_register_plan_output"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column]:
    """Служебные поля аудита — как в справочниках 0001."""
    return [
        sa.Column(
            "created_at",
            sa.DateTime(timezone=False),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=False),
            server_default=sa.func.now(),
            nullable=False,
        ),
    ]


def _dict_table(name: str, code_len: int) -> None:
    """Справочник измерения по паттерну 0001: id PK, code uq+index, name, is_active."""
    op.create_table(
        name,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.Unicode(length=code_len), nullable=False),
        sa.Column("name", sa.Unicode(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name=f"uq_{name}_code"),
    )
    op.create_index(f"ix_{name}_code", name, ["code"])


# --- стартовые данные -------------------------------------------------------

_INDICATORS = [{"code": "План выпуска", "name": "План выпуска"}]

_PLAN_KINDS = [
    {"code": "Годовой", "name": "Годовой"},
    {"code": "Оперативный", "name": "Оперативный"},
]

# Направление: 8 значений; «Итого» — сентинел оперативного плана без разбивки.
_DIRECTIONS = [
    {"code": "ВЭД", "name": "ВЭД"},
    {"code": "Сети", "name": "Сети"},
    {"code": "ОСП заявки", "name": "ОСП заявки"},
    {"code": "Остатки ОСП", "name": "Остатки ОСП"},
    {"code": "Розница", "name": "Розница"},
    {"code": "Е-ком", "name": "Е-ком"},
    {"code": "Казахстан", "name": "Казахстан"},
    {"code": "Итого", "name": "Итого"},
]

# Зеркало источника: Справочники.АналитическиеГруппы (Код NVARCHAR(5) + Наименование).
_ANALYTIC_GROUPS = [
    {"code": "00001", "name": "Бриллианты"},
    {"code": "00002", "name": "Массовка"},
    {"code": "00003", "name": "Обручалка - бескаменка"},
    {"code": "00004", "name": "Обручальные кольца с брил"},
    {"code": "00005", "name": "Цепи"},
    {"code": "00006", "name": "Серебро"},
    {"code": "00007", "name": "Серебро цепи"},
    {"code": "00008", "name": "_Комплектующие"},
    {"code": "00009", "name": "Услуги"},
    {"code": "00010", "name": "Серебро Акция"},
]


def _seed(table_name: str, rows: list[dict[str, str]]) -> None:
    """Вставить стартовые строки справочника (created_at/updated_at/is_active —
    из server_default созданной таблицы)."""
    tbl = sa.table(
        table_name,
        sa.column("code", sa.Unicode),
        sa.column("name", sa.Unicode),
    )
    op.bulk_insert(tbl, rows)


def upgrade() -> None:
    # 1) Справочники измерений (родители FK) — создаём до регистра.
    _dict_table("dict_plan_indicator", 50)
    _dict_table("dict_plan_kind", 50)
    _dict_table("dict_plan_direction", 50)
    _dict_table("dict_analytic_group", 5)

    # 2) Журнал загрузок (append-only): аудит/версия. loaded_at — DATETIME2.
    op.create_table(
        "load_batch",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column(
            "loaded_at",
            # DATETIME2 на MS SQL (реальный target); DATETIME на SQLite (тесты) —
            # тот же вариант-паттерн, что и в модели LoadBatch.loaded_at.
            sa.DateTime(timezone=False).with_variant(mssql.DATETIME2(), "mssql"),
            # SYSDATETIME() (100 нс), не CURRENT_TIMESTAMP (~3.3 мс): точность
            # нужна правилу «текущая версия = max(loaded_at)» (data-model §3).
            # В скобках — эквивалент на MS SQL и синтаксически валидно на SQLite.
            server_default=sa.text("(SYSDATETIME())"),
            nullable=False,
        ),
        sa.Column("loaded_by", sa.Unicode(length=255), nullable=False),
        sa.Column("source_file", sa.Unicode(length=400), nullable=False),
        sa.Column("param_year", sa.Integer(), nullable=False),
        sa.Column("param_plan_kind", sa.Unicode(length=50), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=True),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("status", sa.Unicode(length=20), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    # 3) Регистр «План выпуска»: 5 измерений + ресурс mass_g + версия загрузки.
    op.create_table(
        "plan_output_fact",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("period", sa.Date(), nullable=False),
        sa.Column("indicator_code", sa.Unicode(length=50), nullable=False),
        sa.Column("plan_kind_code", sa.Unicode(length=50), nullable=False),
        sa.Column("direction_code", sa.Unicode(length=50), nullable=False),
        sa.Column("analytic_group_code", sa.Unicode(length=5), nullable=False),
        sa.Column("mass_g", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("load_batch_id", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["load_batch_id"], ["load_batch.id"], name="fk_plan_output_fact_load_batch"
        ),
        sa.ForeignKeyConstraint(
            ["indicator_code"],
            ["dict_plan_indicator.code"],
            name="fk_plan_output_fact_indicator",
        ),
        sa.ForeignKeyConstraint(
            ["plan_kind_code"],
            ["dict_plan_kind.code"],
            name="fk_plan_output_fact_plan_kind",
        ),
        sa.ForeignKeyConstraint(
            ["direction_code"],
            ["dict_plan_direction.code"],
            name="fk_plan_output_fact_direction",
        ),
        sa.ForeignKeyConstraint(
            ["analytic_group_code"],
            ["dict_analytic_group.code"],
            name="fk_plan_output_fact_analytic_group",
        ),
        # Идемпотентность версии: без дублей кортежа измерений внутри загрузки.
        sa.UniqueConstraint(
            "load_batch_id",
            "period",
            "indicator_code",
            "plan_kind_code",
            "direction_code",
            "analytic_group_code",
            name="uq_plan_output_fact_version",
        ),
    )
    # Выборка текущей версии (max(loaded_at) через join к load_batch).
    op.create_index(
        "ix_plan_output_fact_dims",
        "plan_output_fact",
        [
            "period",
            "indicator_code",
            "plan_kind_code",
            "direction_code",
            "analytic_group_code",
            "load_batch_id",
        ],
    )
    # Явный access-path FK/истории по версии (по контракту data-model).
    op.create_index(
        "ix_plan_output_fact_load_batch", "plan_output_fact", ["load_batch_id"]
    )

    # 4) Seed справочников (регистр остаётся пустым — greenfield).
    _seed("dict_plan_indicator", _INDICATORS)
    _seed("dict_plan_kind", _PLAN_KINDS)
    _seed("dict_plan_direction", _DIRECTIONS)
    _seed("dict_analytic_group", _ANALYTIC_GROUPS)


def downgrade() -> None:
    # Обратный порядок с учётом FK: сначала дочерний регистр, затем родители.
    op.drop_index("ix_plan_output_fact_load_batch", table_name="plan_output_fact")
    op.drop_index("ix_plan_output_fact_dims", table_name="plan_output_fact")
    op.drop_table("plan_output_fact")

    op.drop_table("load_batch")

    op.drop_index("ix_dict_analytic_group_code", table_name="dict_analytic_group")
    op.drop_table("dict_analytic_group")
    op.drop_index("ix_dict_plan_direction_code", table_name="dict_plan_direction")
    op.drop_table("dict_plan_direction")
    op.drop_index("ix_dict_plan_kind_code", table_name="dict_plan_kind")
    op.drop_table("dict_plan_kind")
    op.drop_index("ix_dict_plan_indicator_code", table_name="dict_plan_indicator")
    op.drop_table("dict_plan_indicator")
