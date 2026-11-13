"""Приём зерна `balances` — товарные остатки этапа 4 ФинПлана (F17).

Аддитивное расширение регистра захвата третьей гранулярностью (ТЗ соседей
`ФинПлан/docs/tz-finplan-balances-capture.md`, наш ответ §6 — согласовано к приёму; спека
`specs/017-capture-balances-grain/`):

1. **Пять nullable-колонок `capture_row`**: `series_ref`, `warehouse_ref`, `warehouse_rest_ref`
   (`binary(16)`), `wh_type`, `wh_type_rest` (`nvarchar(30)`). БЭКФИЛЛА НЕТ: строки balances на
   бою не существуют, существующие строки `summary`/`detail` получают `NULL` — законное
   «колонки не существовало», а не потеря данных (грабля «`ADD COLUMN NOT NULL DEFAULT`
   заполняет молча» не срабатывает по построению — колонки nullable и без DEFAULT).

2. **Снятие `NOT NULL` с `channel`/`analytic_group_code`/`analytic_group_name`** — у `balances`
   этих измерений нет на гранулярности (контракт владельца §4.4). Ослабление компенсируется
   РАСШИРЕНИЕМ доверенного CHECK-инварианта формы строки той же миграцией: третья ветвь
   `balances` требует `{channel, analytic_group_code, analytic_group_name, mass_fine_g}` и семь
   detail-полей NULL, `nomenclature_ref`/`series_ref`/`warehouse_ref`/`warehouse_rest_ref`/
   `wh_type` NOT NULL (`wh_type_rest` свободна — NULL допустим по построению источника,
   «Пути» без получателя). Ветви `summary`/`detail` — ДОСЛОВНО прежние (согласование §6.1 ТЗ:
   «гарантия для существующих зерн не меняется ни на бит»). Инвариант ЗАМЕНЯЕТСЯ (то же имя
   `ck_capture_row_grain_matches_references`), второй CHECK не заводится.

**ГРАБЛЯ 10635 (`ONLINE = ON` после `UPDATE` при LOB) РАССМОТРЕНА И НЕ ПРИМЕНЯЕТСЯ.** Эта
миграция не содержит ни одного `UPDATE` и не перестраивает ни одного индекса: `ADD COLUMN
NULL` без `DEFAULT` — метаданная операция, замена CHECK — тоже. Новых индексов нет (приём и
чтение идут по `capture_id`+`row_no`, мандат F17); PAGE-сжатие существующих индексов F8.3
операции этой ревизии не меняют. Вывод зафиксирован явно, а не по умолчанию — по образцу
докстринга `0010_capture_mass_fine.py`.

**Ветвление по диалекту** — как в 0009: MS SQL (прямой `alter_column`, замена CHECK отдельной
инструкцией `ALTER TABLE … WITH CHECK ADD CONSTRAINT`, валидирующей и уже лежащие строки) и
SQLite (`batch_alter_table`: пересборка таблицы в batch-режиме валидирует ограничение сама).
Порядок шагов в `upgrade` не создаёт промежуточного состояния, в котором старый CHECK отвергает
существующие строки: старые ветви не менялись, а снятие NOT NULL и новые колонки CHECK до
замены не видит.

**Откат защищён от тихой потери данных** (канон `0010._assert_columns_empty`, принцип III):
`downgrade()` отказывает ДО любых DDL, если в регистре есть строки/версии `balances` или
заполненные значения новых колонок, — восстанавливать `NOT NULL` на `channel`/`analytic_*` при
живых balances-строках всё равно невозможно, а `DROP COLUMN` с данными — тихая потеря.

Revision ID: 0011_capture_balances
Revises: 0010_capture_mass_fine
Create Date: 2026-11-13
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mssql
from sqlalchemy.engine import Connection

revision: str = "0011_capture_balances"
down_revision: str | None = "0010_capture_mass_fine"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Ссылка 1С: `BINARY(16)` на MS SQL, BLOB на SQLite — тот же паттерн, что `db.models._ref_type`
#: (`LargeBinary(16)` без варианта компилируется на MS SQL в устаревший `IMAGE` с молча
#: потерянной длиной — грабля проверена и зафиксирована там же).
_REF_16 = sa.LargeBinary(16).with_variant(mssql.BINARY(16), "mssql")

#: Новые колонки (таблица, колонка). Порядок ОБЯЗАН быть согласован upgrade()/downgrade().
_NEW_COLUMNS: tuple[tuple[str, str], ...] = (
    ("capture_row", "series_ref"),
    ("capture_row", "warehouse_ref"),
    ("capture_row", "warehouse_rest_ref"),
    ("capture_row", "wh_type"),
    ("capture_row", "wh_type_rest"),
)

#: Колонки, с которых снимается NOT NULL ради balances; компенсация — третья ветвь CHECK.
_RELAXED_COLUMNS: tuple[str, ...] = ("channel", "analytic_group_code", "analytic_group_name")

#: Без `N`-префикса: литералы ASCII, implicit conversion в NVARCHAR на MS SQL безопасен, а
#: `N'...'` — синтаксис T-SQL, которого SQLite не понимает вовсе (канон 0009).
CHECK_CONDITION = (
    "(grain = 'summary' AND request_ref IS NULL AND plan_ref IS NULL"
    " AND cw_ref IS NULL AND nomenclature_ref IS NULL)"
    " OR (grain = 'detail' AND request_ref IS NOT NULL AND plan_ref IS NOT NULL"
    " AND cw_ref IS NOT NULL AND nomenclature_ref IS NOT NULL)"
    " OR (grain = 'balances'"
    " AND channel IS NULL AND analytic_group_code IS NULL AND analytic_group_name IS NULL"
    " AND mass_fine_g IS NULL"
    " AND request_ref IS NULL AND request_name IS NULL AND plan_ref IS NULL"
    " AND plan_name IS NULL AND cw_ref IS NULL AND cw_name IS NULL"
    " AND plan_type_name IS NULL"
    " AND nomenclature_ref IS NOT NULL"
    " AND series_ref IS NOT NULL AND warehouse_ref IS NOT NULL AND warehouse_rest_ref IS NOT NULL"
    " AND wh_type IS NOT NULL)"
)
CHECK_CONDITION_PREVIOUS = (
    "(grain = 'summary' AND request_ref IS NULL AND plan_ref IS NULL"
    " AND cw_ref IS NULL AND nomenclature_ref IS NULL)"
    " OR (grain = 'detail' AND request_ref IS NOT NULL AND plan_ref IS NOT NULL"
    " AND cw_ref IS NOT NULL AND nomenclature_ref IS NOT NULL)"
)
CHECK_CONSTRAINT_NAME = "ck_capture_row_grain_matches_references"


def _is_mssql(bind: Connection) -> bool:
    """Единственное место, решающее «этот диалект умеет прямой ALTER/drop CHECK вне batch»."""
    return bind.dialect.name == "mssql"


def _assert_no_balances_data(bind: Connection) -> None:
    """Остановиться, если откат урезал бы живые данные balances, а не пустышку.

    Тихая потеря боевых значений при `DROP COLUMN` запрещена принципом III; восстановление
    `NOT NULL` на `channel`/`analytic_*` при строках balances падало бы посреди схемы. Отказ
    ДО любых DDL оставляет схему накатанной — точка принятия решения, а не полуоткат.
    """
    offenders: list[str] = []
    balances_rows = bind.execute(
        sa.text("SELECT COUNT(*) FROM capture_row WHERE grain = 'balances'")
    ).scalar_one()
    balances_batches = bind.execute(
        sa.text("SELECT COUNT(*) FROM capture_batch WHERE grain = 'balances'")
    ).scalar_one()
    if balances_rows or balances_batches:
        offenders.append(
            f"grain='balances': {balances_batches} версий / {balances_rows} строк"
        )
    for table, column in _NEW_COLUMNS:
        filled = bind.execute(
            sa.text(f"SELECT COUNT(*) FROM {table} WHERE {column} IS NOT NULL")
        ).scalar_one()
        if filled:
            offenders.append(f"{table}.{column}={filled}")
    if offenders:
        raise RuntimeError(
            "Откат снял бы живые данные balances, а не пустышку: "
            f"{', '.join(offenders)}. Требуется отдельное решение, а не тихая потеря "
            "боевых значений (принцип III)."
        )


def upgrade() -> None:
    bind = op.get_bind()

    # --- 1. Новые колонки (nullable, без DEFAULT, без бэкфилла) --------------------------
    op.add_column("capture_row", sa.Column("series_ref", _REF_16, nullable=True))
    op.add_column("capture_row", sa.Column("warehouse_ref", _REF_16, nullable=True))
    op.add_column("capture_row", sa.Column("warehouse_rest_ref", _REF_16, nullable=True))
    op.add_column("capture_row", sa.Column("wh_type", sa.Unicode(length=30), nullable=True))
    op.add_column("capture_row", sa.Column("wh_type_rest", sa.Unicode(length=30), nullable=True))

    # --- 2. Снятие NOT NULL (компенсация — шаг 3) ----------------------------------------
    for column in _RELAXED_COLUMNS:
        if _is_mssql(bind):
            op.alter_column(
                "capture_row",
                column,
                existing_type=sa.Unicode(
                    length={
                        "channel": 30,
                        "analytic_group_code": 5,
                        "analytic_group_name": 150,
                    }[column]
                ),
                nullable=True,
            )
        else:
            with op.batch_alter_table("capture_row") as batch:
                batch.alter_column(
                    column,
                    existing_type=sa.Unicode(
                        length={
                            "channel": 30,
                            "analytic_group_code": 5,
                            "analytic_group_name": 150,
                        }[column]
                    ),
                    nullable=True,
                )

    # --- 3. Расширение CHECK-инварианта формы строки (то же имя) ------------------------
    if _is_mssql(bind):
        op.drop_constraint(CHECK_CONSTRAINT_NAME, "capture_row", type_="check")
        op.execute(
            sa.text(
                f"ALTER TABLE capture_row WITH CHECK ADD CONSTRAINT "
                f"{CHECK_CONSTRAINT_NAME} CHECK ({CHECK_CONDITION})"
            )
        )
    else:
        with op.batch_alter_table("capture_row") as batch:
            batch.drop_constraint(CHECK_CONSTRAINT_NAME, type_="check")
            batch.create_check_constraint(CHECK_CONSTRAINT_NAME, sa.text(CHECK_CONDITION))


def downgrade() -> None:
    bind = op.get_bind()
    _assert_no_balances_data(bind)

    # Обратный порядок относительно upgrade(): CHECK → NOT NULL → новые колонки.
    if _is_mssql(bind):
        op.drop_constraint(CHECK_CONSTRAINT_NAME, "capture_row", type_="check")
        op.execute(
            sa.text(
                f"ALTER TABLE capture_row WITH CHECK ADD CONSTRAINT "
                f"{CHECK_CONSTRAINT_NAME} CHECK ({CHECK_CONDITION_PREVIOUS})"
            )
        )
        for column in _RELAXED_COLUMNS:
            op.alter_column(
                "capture_row",
                column,
                existing_type=sa.Unicode(
                    length={
                        "channel": 30,
                        "analytic_group_code": 5,
                        "analytic_group_name": 150,
                    }[column]
                ),
                nullable=False,
            )
    else:
        with op.batch_alter_table("capture_row") as batch:
            batch.drop_constraint(CHECK_CONSTRAINT_NAME, type_="check")
            batch.create_check_constraint(
                CHECK_CONSTRAINT_NAME, sa.text(CHECK_CONDITION_PREVIOUS)
            )
        with op.batch_alter_table("capture_row") as batch:
            for column in _RELAXED_COLUMNS:
                batch.alter_column(
                    column,
                    existing_type=sa.Unicode(
                        length={
                            "channel": 30,
                            "analytic_group_code": 5,
                            "analytic_group_name": 150,
                        }[column]
                    ),
                    nullable=False,
                )

    for column in (
        "wh_type_rest",
        "wh_type",
        "warehouse_rest_ref",
        "warehouse_ref",
        "series_ref",
    ):
        op.drop_column("capture_row", column)
