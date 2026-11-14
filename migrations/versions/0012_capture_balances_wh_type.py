"""Пустой `wh_type` у `balances` — NULL по построению источника (F17.1).

Второй живой publish соседей (326 197 строк, ТЗ `ФинПлан/docs/tz-finplan-balances-capture.md`
§12, 2026-11-14) упёрся в обязательность `wh_type`, назначенную нашей рецензией §6.1:
2 999 строк несут пустой ТипСклад ПО ПОСТРОЕНИЮ источника («Пути»-получатели без типа —
2 992, «Резерв» — 5, «Ост» — 2), дозаполнить его, не выдумывая данные, нельзя. Согласовано
вариантом А (наш ответ §13): NULL-политика симметрично `wh_type_rest`.

Единственное изменение схемы — текст CHECK-инварианта формы строки: ветка `balances` в
`ck_capture_row_grain_matches_references` перестаёт требовать `wh_type IS NOT NULL`; все
прочие условия трёх ветвей — ДОСЛОВНО прежние. Колонки не трогаются (`wh_type` nullable с
0011). Инвариант ЗАМЕНЯЕТСЯ (то же имя, второй CHECK не заводится): MS SQL — drop/create
через `ALTER TABLE … WITH CHECK ADD CONSTRAINT` (валидирует и уже лежащие строки; повторный
422 ничего в регистр не занял — валидировать нечему), SQLite — batch-пересборкой, как в
0009/0011. ГРАБЛЯ 10635 (`ONLINE = ON` после `UPDATE` при LOB) НЕ ПРИМЕНЯЕТСЯ: миграция не
содержит ни одного `UPDATE` и не перестраивает индексы.

`downgrade()` возвращает прежний текст ДОСЛОВНО (ветка balances с `wh_type IS NOT NULL`)
и отказывает ДО любых DDL, если в регистре лежат строки balances с NULL `wh_type`:
`WITH CHECK` отверг бы их посреди DDL, а отказ до схемы оставляет точку принятия решения
(принцип III, канон `_assert_no_balances_data` миграции 0011).

Revision ID: 0012_capture_balances_wh_type
Revises: 0011_capture_balances
Create Date: 2026-11-14
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.engine import Connection

revision: str = "0012_capture_balances_wh_type"
down_revision: str | None = "0011_capture_balances"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Новый текст инварианта: та же тройка ветвей, ветка `balances` — БЕЗ `wh_type IS NOT
#: NULL` (F17.1). Синхронен литералу `db.models.CaptureRow` — совпадение проверяется
#: тестом сведения литералов (грабля F8.3: пока миграция — единственный источник схемы).
#: Без `N`-префикса: литералы ASCII, implicit conversion в NVARCHAR безопасен, а `N'...'`
#: — синтаксис T-SQL, которого SQLite не понимает (канон 0009).
CHECK_CONDITION = (
    "(grain = 'summary' AND request_ref IS NULL AND plan_ref IS NULL"
    " AND cw_ref IS NULL AND nomenclature_ref IS NULL)"
    " OR (grain = 'detail' AND request_ref IS NOT NULL AND plan_ref IS NOT NULL"
    " AND cw_ref IS NOT NULL AND nomenclature_ref IS NOT NULL)"
    " OR (grain = 'balances'"
    " AND channel IS NULL AND analytic_group_code IS NULL"
    " AND analytic_group_name IS NULL AND mass_fine_g IS NULL"
    " AND request_ref IS NULL AND request_name IS NULL AND plan_ref IS NULL"
    " AND plan_name IS NULL AND cw_ref IS NULL AND cw_name IS NULL"
    " AND plan_type_name IS NULL AND nomenclature_ref IS NOT NULL"
    " AND series_ref IS NOT NULL AND warehouse_ref IS NOT NULL"
    " AND warehouse_rest_ref IS NOT NULL)"
)

#: Прежний текст — ДОСЛОВНО `0011.CHECK_CONDITION` (ветка balances с `wh_type IS NOT
#: NULL`); совпадение проверяется тестом (downgrade обязан вернуть именно его).
CHECK_CONDITION_PREVIOUS = (
    "(grain = 'summary' AND request_ref IS NULL AND plan_ref IS NULL"
    " AND cw_ref IS NULL AND nomenclature_ref IS NULL)"
    " OR (grain = 'detail' AND request_ref IS NOT NULL AND plan_ref IS NOT NULL"
    " AND cw_ref IS NOT NULL AND nomenclature_ref IS NOT NULL)"
    " OR (grain = 'balances'"
    " AND channel IS NULL AND analytic_group_code IS NULL"
    " AND analytic_group_name IS NULL AND mass_fine_g IS NULL"
    " AND request_ref IS NULL AND request_name IS NULL AND plan_ref IS NULL"
    " AND plan_name IS NULL AND cw_ref IS NULL AND cw_name IS NULL"
    " AND plan_type_name IS NULL AND nomenclature_ref IS NOT NULL"
    " AND series_ref IS NOT NULL AND warehouse_ref IS NOT NULL"
    " AND warehouse_rest_ref IS NOT NULL AND wh_type IS NOT NULL)"
)
CHECK_CONSTRAINT_NAME = "ck_capture_row_grain_matches_references"


def _is_mssql(bind: Connection) -> bool:
    """Единственное место, решающее «этот диалект умеет прямой drop/create CHECK вне batch»."""
    return bind.dialect.name == "mssql"


def _assert_no_null_wh_type(bind: Connection) -> None:
    """Остановиться, если откат урезал бы живые данные balances, а не пустышку.

    Восстановление требования `wh_type IS NOT NULL` при строках с NULL `wh_type` всё равно
    невозможно: `WITH CHECK` (SQLite — пересборка таблицы) отверг бы их посреди DDL. Отказ
    ДО любых DDL оставляет схему накатанной — точка принятия решения, а не полуоткат
    (принцип III; канон 0011 `_assert_no_balances_data`).
    """
    nulls = bind.execute(
        sa.text("SELECT COUNT(*) FROM capture_row WHERE grain = 'balances' AND wh_type IS NULL")
    ).scalar_one()
    if nulls:
        raise RuntimeError(
            f"Откат вернул бы требование wh_type IS NOT NULL при {nulls} строках balances "
            "с NULL wh_type: восстановление невозможно, пока строки живы. Требуется "
            "отдельное решение, а не отказ посреди DDL (принцип III)."
        )


def _replace_check(condition: str) -> None:
    """Замена инварианта одним механизмом для обоих направлений миграции."""
    bind = op.get_bind()
    if _is_mssql(bind):
        op.drop_constraint(CHECK_CONSTRAINT_NAME, "capture_row", type_="check")
        op.execute(
            sa.text(
                f"ALTER TABLE capture_row WITH CHECK ADD CONSTRAINT "
                f"{CHECK_CONSTRAINT_NAME} CHECK ({condition})"
            )
        )
    else:
        with op.batch_alter_table("capture_row") as batch:
            batch.drop_constraint(CHECK_CONSTRAINT_NAME, type_="check")
            batch.create_check_constraint(CHECK_CONSTRAINT_NAME, sa.text(condition))


def upgrade() -> None:
    _replace_check(CHECK_CONDITION)


def downgrade() -> None:
    _assert_no_null_wh_type(op.get_bind())
    _replace_check(CHECK_CONDITION_PREVIOUS)
