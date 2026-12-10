"""Сид справочника направлений «Выставка» (028/П.2, глоссарий v8 — чек-лист п.37).

Десятое значение `dict_plan_direction`: пара словаря витрины «Остатки Выст» →
**«Выставка»** (до v8 — открытая пара → «ОСП», код канала «Выст» в справочнике не
жил). Паттерн — сид 0006 (`NEW_DIRECTIONS` + `_assert_absent` + bulk_insert);
downgrade — `_delete_seed` с защитой «не удалять код, на который ссылается
регистр» (plan_output_fact И declared_input_row — у обеих FK на справочник,
declared появился позже 0006, поэтому его защита здесь обязательна).

Коды «ОПТ заявки»/«ОПТ остатки» НЕ переименовываются (миграция 0003 уже
уводила их и возврат запрещён): их несёт годовая выгрузка ФинПлана — контракт
с соседями (ФД §2). «ОСП» из 0006 остаётся направлением продаж для будущей
иерархии — каналами не используется.

Миграция меняет ДАННЫЕ справочника, не схему: SQLite достаточно для её проверки
(канон теста `test_migration_0003_directions.py`). Накат на копии БД и деплой —
оператор (runbook); в окно 028 входит только код миграции.

Revision ID: 0019_direction_exhibition
Revises: 0018_declared_mass_sign
Create Date: 2026-12-10
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019_direction_exhibition"
down_revision: str | None = "0018_declared_mass_sign"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "dict_plan_direction"

#: Новое направление (П.2): витрина «Остатки Выст» (канал «Выст» — заказы
#: менеджеров на остатки выставки) пишется кодом «Выставка».
NEW_DIRECTIONS: tuple[str, ...] = ("Выставка",)

#: Регистры со строками по коду направления — защита отката (обе FK на справочник).
_FACT = sa.table(
    "plan_output_fact",
    sa.column("direction_code", sa.Unicode),
)
_DECLARED = sa.table(
    "declared_input_row",
    sa.column("direction_code", sa.Unicode),
)


def _assert_absent(table: str, codes: Sequence[str]) -> None:
    """Остановиться, если добавляемые значения справочника уже есть (паттерн 0006)."""
    tbl = sa.table(table, sa.column("code", sa.Unicode))
    present = (
        op.get_bind()
        .execute(sa.select(tbl.c.code).where(tbl.c.code.in_(list(codes))))
        .scalars()
        .all()
    )
    if present:
        raise RuntimeError(
            f"В {table} уже есть значения {sorted(present)}: справочник не в том состоянии, "
            "из которого эта миграция умеет добавлять. Нужна ручная сверка."
        )


def _seed(table: str, rows: list[dict[str, object]]) -> None:
    columns = [sa.column(name, sa.Unicode) for name in rows[0]]
    op.bulk_insert(sa.table(table, *columns), rows)


def _assert_no_rows_referencing(
    tbl: sa.Table, column: str, codes: Sequence[str], what: str
) -> None:
    """Не удалять значение справочника, на которое ссылается регистр (паттерн 0006)."""
    used = op.get_bind().execute(
        sa.select(sa.func.count()).select_from(tbl).where(tbl.c[column].in_(list(codes)))
    ).scalar_one()
    if used:
        raise RuntimeError(
            f"В {what} есть {used} строк со значениями {list(codes)} в {column}: "
            "удаление значения справочника изменило бы смысл уже загруженных данных."
        )


def _delete_seed(table: str, codes: Sequence[str]) -> None:
    tbl = sa.table(table, sa.column("code", sa.Unicode))
    deleted = op.get_bind().execute(
        tbl.delete().where(tbl.c.code.in_(list(codes)))
    ).rowcount
    if deleted != len(codes):
        raise RuntimeError(
            f"Ожидалось удалить {len(codes)} строк из {table}, удалено {deleted}. "
            "Справочник не в том состоянии, из которого эта миграция умеет откатываться."
        )


def upgrade() -> None:
    _assert_absent(TABLE, NEW_DIRECTIONS)
    _seed(TABLE, [{"code": code, "name": code} for code in NEW_DIRECTIONS])


def downgrade() -> None:
    # Предусловия ДО первого DDL: иначе сообщение о регистре пришло бы, когда
    # часть справочника уже тронута (канон порядка проверок 0006).
    _assert_no_rows_referencing(_FACT, "direction_code", NEW_DIRECTIONS, "plan_output_fact")
    _assert_no_rows_referencing(
        _DECLARED, "direction_code", NEW_DIRECTIONS, "declared_input_row"
    )
    _delete_seed(TABLE, NEW_DIRECTIONS)
