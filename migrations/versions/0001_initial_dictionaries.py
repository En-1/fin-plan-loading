"""Начальная схема: справочники ЦФО, статей бюджета и валют.

Revision ID: 0001_initial
Revises:
Create Date: 2026-07-20
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column]:
    """Служебные поля аудита — одинаковы во всех справочниках."""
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


def upgrade() -> None:
    op.create_table(
        "dict_cfo",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.Unicode(length=50), nullable=False),
        sa.Column("name", sa.Unicode(length=255), nullable=False),
        sa.Column("parent_code", sa.Unicode(length=50), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_dict_cfo_code"),
    )
    op.create_index("ix_dict_cfo_code", "dict_cfo", ["code"])

    op.create_table(
        "dict_budget_item",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.Unicode(length=50), nullable=False),
        sa.Column("name", sa.Unicode(length=255), nullable=False),
        sa.Column(
            "kind", sa.Unicode(length=20), nullable=False, server_default="expense"
        ),
        sa.Column("group_name", sa.Unicode(length=255), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_dict_budget_item_code"),
    )
    op.create_index("ix_dict_budget_item_code", "dict_budget_item", ["code"])

    op.create_table(
        "dict_currency",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.Unicode(length=3), nullable=False),
        sa.Column("name", sa.Unicode(length=255), nullable=False),
        sa.Column("symbol", sa.Unicode(length=10), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_dict_currency_code"),
    )
    op.create_index("ix_dict_currency_code", "dict_currency", ["code"])


def downgrade() -> None:
    op.drop_index("ix_dict_currency_code", table_name="dict_currency")
    op.drop_table("dict_currency")
    op.drop_index("ix_dict_budget_item_code", table_name="dict_budget_item")
    op.drop_table("dict_budget_item")
    op.drop_index("ix_dict_cfo_code", table_name="dict_cfo")
    op.drop_table("dict_cfo")
