"""Регистр объявленных входов — три таблицы ядра (Ш6.1, ADR-0005, фича 019).

Новая сущность рядом с регистрами плана и захвата: редактируемые оператором величины,
входящие в расчёт (корректировка остатка заявок, перенос между месяцами — один механизм,
Р-1). Таблицы по data-model.md фичи `specs/019-declared-inputs/`:

1. **`declared_input_batch`** — заголовок версии (append-only, образец `capture_batch`):
   ключ отправки `client_ref` UNIQUE несёт идемпотентность (повтор того же ключа —
   идемпотентный ответ; того же ключа с другим телом — 409, не тихая замена).
2. **`declared_input_row`** — строка величины: АБСОЛЮТ согласованного (Р-5) на полном ключе
   `period × request_period × direction × analytic_group`; вторая ось Р-8 — отдельная
   колонка периода, входит в уникальность, иначе перенос не отличим от корректировки;
   происхождение Р-1 (`manual`/`calculated`); ДВЕ ссылки Р-3 (`capture_id` слепка + `load_batch_id`
   базиса — единственное место хранения базиса).
3. **`declared_input_audit`** — аудит правки (Р-7): самодостаточное свидетельство (снимки
   кто/когда, старое значение NULL при первой правке — NULL ≠ 0), внешняя ссылка согласования,
   `reverts_batch_id` БЕЗ FK — аудит не тянет связей со строками (паттерн `capture_purge_item`).

БЭКФИЛЛА НЕТ: регистр на бою пуст, потребителей нет. Ветвления по диалекту не требуется:
миграция только CREATE TABLE/INDEX — кросс-диалектно (типы Numeric/Unicode/Date и констрейнты
компилируются одинаково); тест прогоняет компиляцию DDL под `mssql.dialect()` отдельно.

**ГРАБЛЯ 10635 (`ONLINE = ON` после `UPDATE` при LOB) НЕ ПРИМЕНЯЕТСЯ:** миграция не содержит
ни одного `UPDATE` и не перестраивает индексы — только создание новых объектов (вывод
зафиксирован явно по канону докстрингов 0010/0011, а не по умолчанию).

**Откат защищён от тихой потери данных** (канон 0011 `_assert_no_balances_data`, принцип III):
`downgrade()` отказывает ДО любых DDL, если в регистре есть хоть одна строка или версия —
регистр — история согласований, и его DROP при живых данных — тихая потеря, требующая
отдельного решения владельца, а не миграционного отката. Пустой регистр откатывается чисто.

Revision ID: 0013_declared_inputs
Revises: 0012_capture_balances_wh_type
Create Date: 2026-11-17
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mssql

revision: str = "0013_declared_inputs"
down_revision: str | None = "0012_capture_balances_wh_type"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Литерэлы CHECK — константы модуля, синхронны `db.models` (грабля F8.3: пока миграция —
#: единственный источник схемы, тест суждения ловит расхождение до бою). Без `N`-префикса:
#: литералы ASCII, implicit conversion в NVARCHAR на MS SQL безопасен, а `N'...'` — синтаксис
#: T-SQL, которого SQLite не понимает (канон 0009).
CHECK_MASS_NON_NEGATIVE = "mass_g >= 0"
CHECK_ORIGIN = "origin IN ('manual', 'calculated')"

_ORIGIN_TEXT = sa.Unicode(length=10)


def upgrade() -> None:
    op.create_table(
        "declared_input_batch",
        sa.Column(
            "id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True, nullable=False,
        ),
        sa.Column("client_ref", sa.Unicode(length=64), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("status", sa.Unicode(length=20), nullable=False),
        # DATETIME2 на MS SQL (реальный target); DATETIME на SQLite (тесты). SYSDATETIME()
        # (100 нс), не CURRENT_TIMESTAMP (~3.3 мс): «свежие первыми» и старение версий —
        # по loaded_at, ничья недопустима (канон 0002 load_batch.loaded_at).
        sa.Column(
            "loaded_at",
            sa.DateTime(timezone=False).with_variant(mssql.DATETIME2(), "mssql"),
            server_default=sa.text("(SYSDATETIME())"),
            nullable=False,
        ),
        sa.Column("loaded_by", sa.Unicode(length=255), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_declared_input_batch"),
        sa.UniqueConstraint("client_ref", name="uq_declared_input_batch_client_ref"),
    )
    op.create_index(
        "ix_declared_input_batch_loaded_at", "declared_input_batch", ["loaded_at"]
    )

    op.create_table(
        "declared_input_row",
        sa.Column(
            "batch_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=False, nullable=False,
        ),
        sa.Column("row_no", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("period", sa.Date(), nullable=False),
        sa.Column("request_period", sa.Date(), nullable=False),
        sa.Column("direction_code", sa.Unicode(length=50), nullable=False),
        sa.Column("analytic_group_code", sa.Unicode(length=5), nullable=False),
        sa.Column("mass_g", sa.Numeric(18, 3), nullable=False),
        sa.Column("origin", _ORIGIN_TEXT, nullable=False),
        sa.Column(
            "capture_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False
        ),
        sa.Column(
            "load_batch_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("batch_id", "row_no", name="pk_declared_input_row"),
        sa.ForeignKeyConstraint(
            ["batch_id"], ["declared_input_batch.id"], name="fk_declared_input_row_batch"
        ),
        sa.ForeignKeyConstraint(
            ["direction_code"],
            ["dict_plan_direction.code"],
            name="fk_declared_input_row_direction",
        ),
        sa.ForeignKeyConstraint(
            ["analytic_group_code"],
            ["dict_analytic_group.code"],
            name="fk_declared_input_row_analytic_group",
        ),
        sa.ForeignKeyConstraint(
            ["capture_id"],
            ["capture_batch.capture_id"],
            name="fk_declared_input_row_capture",
        ),
        sa.ForeignKeyConstraint(
            ["load_batch_id"], ["load_batch.id"], name="fk_declared_input_row_load_batch"
        ),
        sa.UniqueConstraint(
            "batch_id",
            "period",
            "request_period",
            "direction_code",
            "analytic_group_code",
            name="uq_declared_input_row_key",
        ),
        sa.CheckConstraint(CHECK_MASS_NON_NEGATIVE, name="ck_declared_input_row_mass_non_negative"),
        sa.CheckConstraint(CHECK_ORIGIN, name="ck_declared_input_row_origin"),
    )
    op.create_index(
        "ix_declared_input_row_key",
        "declared_input_row",
        ["period", "request_period", "direction_code", "analytic_group_code", "batch_id"],
    )
    op.create_index("ix_declared_input_row_batch", "declared_input_row", ["batch_id"])

    op.create_table(
        "declared_input_audit",
        sa.Column(
            "id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=True, nullable=False,
        ),
        sa.Column("batch_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=False),
        sa.Column("period", sa.Date(), nullable=False),
        sa.Column("request_period", sa.Date(), nullable=False),
        sa.Column("direction_code", sa.Unicode(length=50), nullable=False),
        sa.Column("analytic_group_code", sa.Unicode(length=5), nullable=False),
        # NULL — «правки не было» (первая правка ключа). NULL ≠ 0: ноль — законная
        # согласованная величина «пустой остаток», NULL — отсутствие истории (правило
        # конституции для мер: семантика NULL объявлена до появления таких строк).
        sa.Column("old_mass_g", sa.Numeric(18, 3), nullable=True),
        sa.Column("new_mass_g", sa.Numeric(18, 3), nullable=False),
        sa.Column("external_ref", sa.Unicode(length=400), nullable=False),
        # БЕЗ FK: аудит — свидетельство, связи со строками не тянет (паттерн
        # `capture_purge_item.capture_id`); откатываемая версия может быть любой из истории.
        sa.Column("reverts_batch_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=True),
        sa.Column(
            "loaded_at",
            sa.DateTime(timezone=False).with_variant(mssql.DATETIME2(), "mssql"),
            server_default=sa.text("(SYSDATETIME())"),
            nullable=False,
        ),
        sa.Column("loaded_by", sa.Unicode(length=255), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_declared_input_audit"),
        sa.ForeignKeyConstraint(
            ["batch_id"], ["declared_input_batch.id"], name="fk_declared_input_audit_batch"
        ),
    )
    op.create_index(
        "ix_declared_input_audit_key",
        "declared_input_audit",
        ["period", "request_period", "direction_code", "analytic_group_code", "batch_id"],
    )
    op.create_index("ix_declared_input_audit_batch", "declared_input_audit", ["batch_id"])


def _assert_register_empty(bind: sa.engine.Connection) -> None:
    """Остановиться, если откат уронил бы живую историю согласований, а не пустышку.

    Регистр — append-only история; DROP его таблиц при живых строках — тихая потеря
    данных (принцип III). Отказ ДО любых DDL оставляет схему накатанной — точка принятия
    решения, а не полуоткат (канон 0011).
    """
    rows = bind.execute(sa.text("SELECT COUNT(*) FROM declared_input_row")).scalar_one()
    batches = bind.execute(sa.text("SELECT COUNT(*) FROM declared_input_batch")).scalar_one()
    audit = bind.execute(sa.text("SELECT COUNT(*) FROM declared_input_audit")).scalar_one()
    if rows or batches or audit:
        raise RuntimeError(
            f"Откат удалил бы живой регистр объявленных входов: {batches} версий / "
            f"{rows} строк / {audit} записей аудита. Требуется отдельное решение, а не "
            "тихая потеря истории согласований (принцип III)."
        )


def downgrade() -> None:
    _assert_register_empty(op.get_bind())
    op.drop_index("ix_declared_input_audit_batch", table_name="declared_input_audit")
    op.drop_index("ix_declared_input_audit_key", table_name="declared_input_audit")
    op.drop_table("declared_input_audit")
    op.drop_index("ix_declared_input_row_batch", table_name="declared_input_row")
    op.drop_index("ix_declared_input_row_key", table_name="declared_input_row")
    op.drop_table("declared_input_row")
    op.drop_index("ix_declared_input_batch_loaded_at", table_name="declared_input_batch")
    op.drop_table("declared_input_batch")
