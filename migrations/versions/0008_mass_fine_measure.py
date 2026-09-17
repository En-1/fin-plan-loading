"""Мера «Масса в чистоте» у показателя «План выпуска» (F11.1).

Контракт регистра v1.4.0 → v1.5.0 (MINOR, см.
`specs/014-mass-fine-measure/contracts/register-contract-delta-v1.5.0.md`): пятая мера
`mass_fine_g` — не новое измерение, не новый показатель; заполняется только вместе с массой,
отдельно не грузится (действующее заключение F11, раздел 10.1).

**БЭКФИЛЛА НЕТ, и это не упущение.** Колонка nullable, без `DEFAULT`: существующие 3636 строк
получают `NULL` — законное «мера не заполнена» (как и у `revenue`/`margin`/`turnover_months`,
`0006`), не заглушка. Грабля «`ADD COLUMN NOT NULL DEFAULT` заполняет строки МОЛЧА» здесь не
срабатывает по построению — нечего заполнять и нечего сверять со сверкой `rowcount`.

**ВЕТВЛЕНИЯ ПО ДИАЛЕКТУ НЕТ.** Новая nullable-колонка не участвует ни в одном ключе, индексе и
ограничении — тот же случай, что `0007` (`rows_purged_at`): обычный `op.add_column`/
`op.drop_column` работает и на SQLite без `batch_alter_table`. `DROP CONSTRAINT`/`ALTER COLUMN`
(единственное, что на SQLite не существует) этой миграции не касаются.

Seed: `dict_plan_measure` (+1 строка, таблица создана `0006`) и `plan_indicator_measure`
(+1 пара «План выпуска» ↔ `mass_fine_g`, та же таблица) — обе уже существуют, здесь только
`INSERT`/`DELETE`, без `CREATE TABLE`.

Миграция чисто структурная плюс два `INSERT` без предусловий на данные — offline-режим
(`alembic upgrade --sql`) применим.

Revision ID: 0008_mass_fine_measure
Revises: 0007_plan_batch_purge
Create Date: 2026-09-16
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_mass_fine_measure"
down_revision: str | None = "0007_plan_batch_purge"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Код = ИМЯ КОЛОНКИ регистра (латиница) — как остальные меры (`0006`, докстринг
#: `app.planning.measures`).
MEASURE_CODE = "mass_fine_g"
MEASURE_NAME = "Масса в чистоте, г"
MEASURE_UNIT = "грамм"
MEASURE_IS_ADDITIVE = True

INDICATOR_CODE = "План выпуска"

_MEASURE_TABLE = sa.table(
    "dict_plan_measure",
    sa.column("code", sa.Unicode),
    sa.column("name", sa.Unicode),
    sa.column("unit", sa.Unicode),
    sa.column("is_additive", sa.Boolean),
)
_INDICATOR_MEASURE_TABLE = sa.table(
    "plan_indicator_measure",
    sa.column("indicator_code", sa.Unicode),
    sa.column("measure_code", sa.Unicode),
)
_FACT = sa.table(
    "plan_output_fact",
    sa.column("mass_fine_g", sa.Numeric),
)


def _assert_measure_absent() -> None:
    """Остановиться, если код меры уже есть — совпадение опаснее падения (приём `0006`)."""
    present = (
        op.get_bind()
        .execute(
            sa.select(_MEASURE_TABLE.c.code).where(_MEASURE_TABLE.c.code == MEASURE_CODE)
        )
        .scalar_one_or_none()
    )
    if present is not None:
        raise RuntimeError(
            f"В dict_plan_measure уже есть код «{MEASURE_CODE}»: справочник не в том "
            "состоянии, из которого эта миграция умеет добавлять. Нужна ручная сверка."
        )


def upgrade() -> None:
    _assert_measure_absent()

    op.add_column(
        "plan_output_fact",
        sa.Column("mass_fine_g", sa.Numeric(precision=18, scale=2), nullable=True),
    )

    op.bulk_insert(
        _MEASURE_TABLE,
        [
            {
                "code": MEASURE_CODE,
                "name": MEASURE_NAME,
                "unit": MEASURE_UNIT,
                "is_additive": MEASURE_IS_ADDITIVE,
            }
        ],
    )
    op.bulk_insert(
        _INDICATOR_MEASURE_TABLE,
        [{"indicator_code": INDICATOR_CODE, "measure_code": MEASURE_CODE}],
    )


def downgrade() -> None:
    bind = op.get_bind()

    # Тихая потеря данных при `drop_column` — то, что принцип III запрещает; проверяем ДО DDL
    # (приём `0006`/`0007`: все предусловия — до первого `ALTER`/`DROP`).
    filled = bind.execute(
        sa.select(sa.func.count())
        .select_from(_FACT)
        .where(_FACT.c.mass_fine_g.isnot(None))
    ).scalar_one()
    if filled:
        raise RuntimeError(
            f"В plan_output_fact есть {filled} строк с заполненной мерой «{MEASURE_CODE}»: "
            "откат снял бы колонку и удалил эти значения молча. Требуется отдельное решение."
        )

    deleted_pair = bind.execute(
        _INDICATOR_MEASURE_TABLE.delete().where(
            _INDICATOR_MEASURE_TABLE.c.indicator_code == INDICATOR_CODE,
            _INDICATOR_MEASURE_TABLE.c.measure_code == MEASURE_CODE,
        )
    ).rowcount
    if deleted_pair != 1:
        raise RuntimeError(
            f"Ожидалась ровно одна пара («{INDICATOR_CODE}», «{MEASURE_CODE}») в "
            f"plan_indicator_measure, удалено {deleted_pair}. Справочник не в том состоянии, "
            "из которого эта миграция умеет откатываться."
        )

    deleted_measure = bind.execute(
        _MEASURE_TABLE.delete().where(_MEASURE_TABLE.c.code == MEASURE_CODE)
    ).rowcount
    if deleted_measure != 1:
        raise RuntimeError(
            f"Ожидалась ровно одна строка «{MEASURE_CODE}» в dict_plan_measure, удалено "
            f"{deleted_measure}. Справочник не в том состоянии, из которого эта миграция "
            "умеет откатываться."
        )

    op.drop_column("plan_output_fact", "mass_fine_g")
