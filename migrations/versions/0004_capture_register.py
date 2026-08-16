"""Регистр выборки: захват входных данных ФинПлана + связь выхода с захватом.

Создаёт ОТДЕЛЬНЫЙ от планового контур (F8.1):
  - `capture_batch` — версия захвата: момент `as_of` с микросекундами, гранулярность,
    непрозрачный отпечаток содержимого, контрольные суммы мер, аудит загрузки,
    список неизвестных кодов групп и диагностика источников владельца документами;
  - `capture_row` — строки версии, одна форма на обе гранулярности (поля `detail`
    необязательны), кластерный ключ `(capture_id, row_no)`.

Плюс два НЕОБЯЗАТЕЛЬНЫХ поля в `load_batch` — `capture_id` (FK на версию захвата) и
`mapping_version`. Это MINOR к контракту регистра плана: добавление полей, переливки
данных нет, существующие поля и поведение выходного контура не меняются.

Разделение контуров префиксом `capture_` — прямое требование конституции v1.2.0,
принцип I: таблицы разных проектов обязаны быть узнаваемо разделены.

FK от `capture_row` на `dict_analytic_group` СОЗНАТЕЛЬНО НЕ создаётся: захват неизменяем,
а справочник изменяем, и связь обесценила бы старые захваты при переименовании или
пометке удаления группы (specs/008-registr-zahvata-vyborki/data-model.md §2.2).

`batch_alter_table` для правки `load_batch` — не украшение: на SQLite `DROP COLUMN`
отказывается удалять колонку, участвующую во внешнем ключе, поэтому обратный переход
без пересоздания таблицы там невозможен. На MS SQL пакетный режим вырождается в обычный
`ALTER TABLE`.

Миграция чисто структурная — offline-режим (`alembic upgrade --sql`) для неё применим.

Revision ID: 0004_capture_register
Revises: 0003_rename_opt_directions
Create Date: 2026-08-15
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mssql

revision: str = "0004_capture_register"
down_revision: str | None = "0003_rename_opt_directions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _bigint() -> sa.types.TypeEngine:
    """BIGINT на MS SQL; INTEGER на SQLite (там BIGINT PK не автоинкрементится)."""
    return sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def _as_of() -> sa.types.TypeEngine:
    """DATETIME2(6): микросекунды `as_of` значимы — это идентичность версии."""
    return sa.DateTime().with_variant(mssql.DATETIME2(precision=6), "mssql")


def _document() -> sa.types.TypeEngine:
    """NVARCHAR(max) / TEXT. Именно `Unicode(None)`: `UnicodeText` дал бы устаревший NTEXT."""
    return sa.Unicode(None).with_variant(sa.Text(), "sqlite")


def _ref() -> sa.types.TypeEngine:
    """BINARY(16) / BLOB. Вариант обязателен: `LargeBinary(16)` дал бы `IMAGE`."""
    return sa.LargeBinary(16).with_variant(mssql.BINARY(16), "mssql")


def upgrade() -> None:
    op.create_table(
        "capture_batch",
        sa.Column("capture_id", _bigint(), autoincrement=True, nullable=False),
        sa.Column("as_of", _as_of(), nullable=False),
        sa.Column("grain", sa.Unicode(length=10), nullable=False),
        sa.Column("fingerprint", sa.Unicode(length=64), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("checksum_qty_pcs", sa.Numeric(28, 3), nullable=False),
        sa.Column("checksum_mass_g", sa.Numeric(28, 3), nullable=False),
        sa.Column("status", sa.Unicode(length=20), nullable=False),
        sa.Column(
            "loaded_at",
            sa.DateTime().with_variant(mssql.DATETIME2(), "mssql"),
            # Авторитетный дефолт реальной БД — SYSDATETIME() (100 нс), ровно как у
            # `load_batch` в 0002. В скобках — иначе на пиннутой sqlalchemy 2.0.36 ломается
            # разбор в SQLite (грабля F2, fix-коммит f9d5519).
            server_default=sa.text("(SYSDATETIME())"),
            nullable=False,
        ),
        sa.Column("loaded_by", sa.Unicode(length=255), nullable=False),
        sa.Column("unknown_group_codes", _document(), nullable=True),
        sa.Column("source_diagnostics", _document(), nullable=True),
        sa.PrimaryKeyConstraint("capture_id"),
        # Несущая конструкция идемпотентности: на один момент и гранулярность — не более
        # одной версии. Гонку двух параллельных публикаций закрывает СУБД, а не код.
        sa.UniqueConstraint("as_of", "grain", name="uq_capture_batch_as_of_grain"),
    )
    op.create_index("ix_capture_batch_grain_as_of", "capture_batch", ["grain", "as_of"])

    op.create_table(
        "capture_row",
        sa.Column("capture_id", _bigint(), nullable=False),
        sa.Column("row_no", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("period", sa.Date(), nullable=False),
        sa.Column("channel", sa.Unicode(length=30), nullable=False),
        sa.Column("analytic_group_code", sa.Unicode(length=5), nullable=False),
        sa.Column("analytic_group_name", sa.Unicode(length=150), nullable=False),
        sa.Column("source_code", sa.Unicode(length=20), nullable=False),
        sa.Column("contract_type_d", sa.Boolean(), nullable=False),
        sa.Column("use_flag", sa.Boolean(), nullable=False),
        sa.Column("qty_pcs", sa.Numeric(18, 3), nullable=False),
        sa.Column("mass_g", sa.Numeric(18, 3), nullable=False),
        # Только `detail`. NULL здесь означает «строка суточной гранулярности, поля нет»;
        # ПУСТАЯ ссылка в `detail` — это 16 нулевых байт, а не NULL (конвенция 1С).
        sa.Column("request_ref", _ref(), nullable=True),
        sa.Column("request_name", sa.Unicode(length=200), nullable=True),
        sa.Column("plan_ref", _ref(), nullable=True),
        sa.Column("plan_name", sa.Unicode(length=200), nullable=True),
        sa.Column("cw_ref", _ref(), nullable=True),
        sa.Column("cw_name", sa.Unicode(length=200), nullable=True),
        sa.Column("nomenclature_ref", _ref(), nullable=True),
        sa.Column("plan_type_name", sa.Unicode(length=150), nullable=True),
        # Кластерный (по умолчанию на MS SQL) ключ версии и порядка строки: физическая
        # локальность единственного реального доступа — «одна версия, страницами, по
        # порядку»; заодно нет IDENTITY на пути вставки 150 тыс. строк.
        sa.PrimaryKeyConstraint("capture_id", "row_no"),
        sa.ForeignKeyConstraint(
            ["capture_id"], ["capture_batch.capture_id"], name="fk_capture_row_batch"
        ),
    )
    op.create_index(
        "ix_capture_row_source", "capture_row", ["capture_id", "source_code", "row_no"]
    )

    # Связь выхода с захватом — MINOR к контракту регистра плана.
    with op.batch_alter_table("load_batch") as batch:
        batch.add_column(sa.Column("capture_id", _bigint(), nullable=True))
        batch.add_column(sa.Column("mapping_version", sa.Unicode(length=50), nullable=True))
        batch.create_foreign_key(
            "fk_load_batch_capture", "capture_batch", ["capture_id"], ["capture_id"]
        )


def downgrade() -> None:
    # Обратный порядок: сначала снять ссылку из `load_batch`, иначе DROP TABLE упрётся в FK.
    with op.batch_alter_table("load_batch") as batch:
        batch.drop_constraint("fk_load_batch_capture", type_="foreignkey")
        batch.drop_column("mapping_version")
        batch.drop_column("capture_id")

    op.drop_index("ix_capture_row_source", table_name="capture_row")
    op.drop_table("capture_row")
    op.drop_index("ix_capture_batch_grain_as_of", table_name="capture_batch")
    op.drop_table("capture_batch")
