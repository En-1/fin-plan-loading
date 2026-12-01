"""Версия плана из экрана (Э2-2, фича 027): `plan_version` + набор входов + снимок сверки.

Три таблицы записи «Сохранить» экрана (ФД 023 §8):

1. **`plan_version`** — заголовок версии: ключ отправки `client_ref` UNIQUE (идемпотентность,
   симметрично `declared_input_batch`), ссылки операндов (`capture_id` слепок-основа,
   `basis_batch_id` базис NULL — ГФП-фолбэк), `plan_identity` цепочки версий одного плана
   (П.3), статус «черновик»/«согласованный» (П.2), комментарий. Строки версии — обычный
   `plan_output_fact` через `load_batch` (UNIQUE(load_batch_id): один заголовок на версию
   строк) — регистр и пиннинг не различают экранную и файловую версию.
2. **`plan_version_input`** — версионированный набор входов (ФД §5): батчи declared-регистра,
   чьи строки — операнды корректировок/переносов расчёта этой версии.
3. **`plan_balance_snapshot`** — снимок сверки балансов (ФД §4 «Контроль», П.4): месяц ×
   золото-группа × ΔЗаказы × ΔВыпуск × расхождение × статус разборки, без UI.

Схемное решение (расширение `load_batch` против новой таблицы) — новая таблица: `status` у
`load_batch` — аудит исхода ЗАГРУЗКИ, и вторая роль для него запрещена докстрингом модели;
`client_ref` у файловых версий не бывает. Экранная запись создаёт `load_batch`-строку с
сентинелом источника, семантика версии живёт здесь.

БЭКФИЛЛА НЕТ: таблицы новые, строк нет. Ветвления по диалекту не требуется: только CREATE
TABLE/INDEX/CONSTRAINT (типы Numeric/Unicode/Date компилируются одинаково); компиляция DDL
под `mssql.dialect()` проверяется тестом отдельно. Литералы CHECK — константы модуля,
синхронны `db.models` тройной сверкой теста (грабля F8.3).

**ГРАБЛЯ 10635 (`ONLINE = ON` после `UPDATE` при LOB) НЕ ПРИМЕНЯЕТСЯ:** миграция не содержит
`UPDATE` и не перестраивает индексы — только создание новых объектов.

**Откат защищён от тихой потери данных** (канон 0011/0013, принцип III): `downgrade()`
отказывает ДО любых DDL, если есть хоть одна версия — история записей экрана, DROP при живых
данных — тихая потеря. Пустые таблицы откатываются чисто.

Revision ID: 0016_plan_version
Revises: 0015_capture_id_indexes
Create Date: 2026-12-01
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mssql

revision: str = "0016_plan_version"
down_revision: str | None = "0015_capture_id_indexes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Литералы CHECK — константы модуля, синхронны `db.models` (тройная сверка тестом).
CHECK_VERSION_STATUS = "status IN ('draft', 'agreed')"
CHECK_DISPOSITION_STATUS = "disposition_status IN ('open', 'resolved')"

def _assert_no_versions() -> None:
    """Guard отката: живые записи — остановка до DDL (канон 0013)."""
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT COUNT(*) FROM plan_version")).scalar()
    if rows:
        raise RuntimeError(
            f"plan_version содержит {rows} записей: откат миграции 0016 удалит "
            "историю версий экрана — требуется явное решение владельца, не downgrade"
        )


def upgrade() -> None:
    op.create_table(
        "plan_version",
        sa.Column(
            "id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True,
            nullable=False,
        ),
        sa.Column(
            "load_batch_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=False,
        ),
        sa.Column("client_ref", sa.Unicode(length=64), nullable=False),
        sa.Column(
            "capture_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=False,
        ),
        sa.Column(
            "basis_batch_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=True,
        ),
        sa.Column("plan_identity", sa.Unicode(length=64), nullable=False),
        sa.Column("status", sa.Unicode(length=20), nullable=False),
        sa.Column("comment", sa.Unicode(length=500), nullable=True),
        sa.Column("created_by", sa.Unicode(length=255), nullable=False),
        # DATETIME2 + SYSDATETIME() на MS SQL — канон 0002/0013 (порядок «свежие
        # первыми» по created_at, ничья недопустима).
        sa.Column(
            "created_at",
            sa.DateTime(timezone=False).with_variant(mssql.DATETIME2(), "mssql"),
            server_default=sa.text("(SYSDATETIME())"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_plan_version"),
        sa.ForeignKeyConstraint(
            ["load_batch_id"], ["load_batch.id"], name="fk_plan_version_load_batch"
        ),
        sa.ForeignKeyConstraint(
            ["capture_id"], ["capture_batch.capture_id"], name="fk_plan_version_capture"
        ),
        sa.ForeignKeyConstraint(
            ["basis_batch_id"], ["load_batch.id"], name="fk_plan_version_basis"
        ),
        sa.UniqueConstraint("load_batch_id", name="uq_plan_version_load_batch"),
        sa.UniqueConstraint("client_ref", name="uq_plan_version_client_ref"),
        sa.CheckConstraint(CHECK_VERSION_STATUS, name="ck_plan_version_status"),
    )
    op.create_index("ix_plan_version_capture", "plan_version", ["capture_id"])
    op.create_index("ix_plan_version_identity", "plan_version", ["plan_identity"])

    op.create_table(
        "plan_version_input",
        sa.Column(
            "version_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=False,
            nullable=False,
        ),
        sa.Column(
            "declared_batch_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=False,
            nullable=False,
        ),
        sa.PrimaryKeyConstraint(
            "version_id", "declared_batch_id", name="pk_plan_version_input"
        ),
        sa.ForeignKeyConstraint(
            ["version_id"], ["plan_version.id"], name="fk_plan_version_input_version"
        ),
        sa.ForeignKeyConstraint(
            ["declared_batch_id"],
            ["declared_input_batch.id"],
            name="fk_plan_version_input_batch",
        ),
    )

    op.create_table(
        "plan_balance_snapshot",
        sa.Column(
            "version_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=False,
            nullable=False,
        ),
        sa.Column("period", sa.Date(), autoincrement=False, nullable=False),
        sa.Column("analytic_group_code", sa.Unicode(length=5), nullable=False),
        sa.Column("delta_orders", sa.Numeric(18, 2), nullable=False),
        sa.Column("delta_output", sa.Numeric(18, 2), nullable=False),
        sa.Column("divergence", sa.Numeric(18, 2), nullable=False),
        sa.Column("disposition_status", sa.Unicode(length=20), nullable=False),
        sa.PrimaryKeyConstraint(
            "version_id", "period", "analytic_group_code",
            name="pk_plan_balance_snapshot",
        ),
        sa.ForeignKeyConstraint(
            ["version_id"], ["plan_version.id"], name="fk_plan_balance_snapshot_version"
        ),
        sa.ForeignKeyConstraint(
            ["analytic_group_code"],
            ["dict_analytic_group.code"],
            name="fk_plan_balance_snapshot_group",
        ),
        sa.CheckConstraint(CHECK_DISPOSITION_STATUS, name="ck_plan_balance_snapshot_status"),
    )


def downgrade() -> None:
    _assert_no_versions()
    op.drop_table("plan_balance_snapshot")
    op.drop_table("plan_version_input")
    op.drop_index("ix_plan_version_identity", table_name="plan_version")
    op.drop_index("ix_plan_version_capture", table_name="plan_version")
    op.drop_table("plan_version")
