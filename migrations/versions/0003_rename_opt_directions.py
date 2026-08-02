"""Направления: канон «ОПТ» вместо «ОСП».

Оператор привёл годовой файл плана к меткам «ОПТ заявки» / «ОПТ остатки»; в
справочнике `dict_plan_direction` (seed миграции 0002) значились «ОСП заявки» /
«Остатки ОСП». Решение оператора от 2026-07-30: **канон — «ОПТ»**, справочник
приводится к источнику миграцией (docs/roadmap.md → «Блокеры F4», п. 2).

Для локальных справочников `code == name` (решение F2), поэтому меняются ОБА
поля. Прочие 6 значений (ВЭД / Сети / Розница / Е-ком / Казахстан / Итого) не
трогаем.

Безопасность (принцип III): `dict_plan_direction.code` — родительский ключ FK
`fk_plan_output_fact_direction`, поэтому UPDATE допустим только пока на эти коды
никто не ссылается. Регистр пуст (0 строк, сверено read-only через MCP mssql
2026-07-30). FK и так не дал бы тихо испортить данные, но явная проверка
предусловия называет причину остановки вместо «FK conflict». Симметрично в
downgrade.

Миграция **только online**: читает состояние БД (проверка предусловия и число
затронутых строк), поэтому offline-режим `alembic upgrade --sql` для неё не
применим.

Revision ID: 0003_rename_opt_directions
Revises: 0002_register_plan_output
Create Date: 2026-08-02
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_rename_opt_directions"
down_revision: str | None = "0002_register_plan_output"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (было, стало) — направление применения upgrade; downgrade идёт этими же парами наоборот.
RENAMES: tuple[tuple[str, str], ...] = (
    ("ОСП заявки", "ОПТ заявки"),
    ("Остатки ОСП", "ОПТ остатки"),
)

_DIRECTION = sa.table(
    "dict_plan_direction",
    sa.column("code", sa.Unicode),
    sa.column("name", sa.Unicode),
    sa.column("updated_at", sa.DateTime),
)
_FACT = sa.table(
    "plan_output_fact",
    sa.column("direction_code", sa.Unicode),
)


def _assert_no_facts(codes: Sequence[str]) -> None:
    """Остановиться, если на переименовываемые коды уже ссылается регистр."""
    bind = op.get_bind()
    used = bind.execute(
        sa.select(sa.func.count())
        .select_from(_FACT)
        .where(_FACT.c.direction_code.in_(codes))
    ).scalar_one()
    if used:
        raise RuntimeError(
            f"В plan_output_fact есть {used} строк с направлениями {list(codes)}: "
            "переименование значения справочника изменило бы смысл уже загруженных "
            "данных. Требуется отдельное решение (перенос строк корректирующей "
            "версией), а не автоматическая миграция."
        )


def _rename(pairs: Sequence[tuple[str, str]]) -> None:
    _assert_no_facts([old for old, _ in pairs])
    for old, new in pairs:
        result = op.get_bind().execute(
            _DIRECTION.update()
            .where(_DIRECTION.c.code == old)
            # `updated_at` ставим явно: sa.table() не несёт onupdate модели, а правка
            # справочника-контракта должна быть видна в аудите.
            .values(code=new, name=new, updated_at=sa.func.now())
        )
        # Молчаливый no-op здесь — худший исход: alembic отрапортует успех, справочник
        # останется без канонного значения, и каждая последующая загрузка будет падать на
        # FK. Требуем ровно одну затронутую строку.
        if result.rowcount != 1:
            raise RuntimeError(
                f"Ожидалась ровно 1 строка dict_plan_direction с code={old!r}, "
                f"обновлено {result.rowcount}. Справочник не в том состоянии, из которого "
                "эта миграция умеет переименовывать — требуется ручная сверка."
            )


def upgrade() -> None:
    _rename(RENAMES)


def downgrade() -> None:
    _rename([(new, old) for old, new in RENAMES])
