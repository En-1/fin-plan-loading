"""Родитель записи версии плана (034/П.2, волна приёмки Э2-1).

Разведение понятий (решение владельца 2026-12-15): словом «базис» назывались и
эталон сравнения, и техническая основа записи (stale-guard). Разводим:

- `basis_batch_id` — ЭТАЛОН (выбранная версия прошлого плана: «Изм от»,
  списки «версии под базисом»; выбирается руками, автопереключений нет);
- `parent_batch_id` — РОДИТЕЛЬ записи («поверх чего пишем»): последняя версия
  оси, которую охраняет stale-409 `check_fresh_load_batch`; техническое
  понятие, из UI исчезает (034/П.3 — в диалогах слово «базис» только про эталон).

Одна nullable-колонка `plan_version.parent_batch_id`. Экранные записи («Сохранить»
экрана) несут родителя всегда; NULL — записи без stale-защиты оси (файловых
заголовков версии не существует вовсе, колонка nullable по построению).

БЭКФИЛЛА НЕТ и не может быть: живые версии до 034 (v1–v28) писались со смешанным
basis — ретро-разметка не ставится (осознанное решение, как П.5 в 032: их basis
остаётся «как записалось», списки «версии под базисом» для них исторически
неполны). ADD COLUMN nullable без DEFAULT молча ничего не заполняет (грабля
10635 неприменима по построению).

ГРАБЛИ НЕ ПРИМЕНЯЮТСЯ: только `ADD COLUMN`/`DROP COLUMN` — без UPDATE и
перестроек индексов; ветвления по диалекту нет (компиляция одинакова для MS SQL
и SQLite). FK НЕ заводится осознанно (канон 0020): существование родителя
проверяет write-путь на приёме (`load_load_batch` → 422), ALTER ADD CONSTRAINT
на SQLite не существует, а batch_alter_table с recreate ради дублирующей проверки
не стоит. Индекс не нужен: списки читаются по `basis_batch_id`, родитель —
точечная stale-сверка при записи.

Откат защищён от тихой потери контекста (канон 0016/0020): downgrade отказывает
ДО DDL, если есть хоть одна версия С родителем — их основу записи потеряли бы
молча; версии без родителя (NULL) откатываются чисто.

Revision ID: 0021_plan_version_parent
Revises: 0020_declared_formation
Create Date: 2026-12-15
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021_plan_version_parent"
down_revision: str | None = "0020_declared_formation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "plan_version"

#: Колонка родителя: nullable, без FK и DEFAULT (валидация на приёме — докстринг).
PARENT_COLUMN: tuple[str, sa.types.TypeEngine[int]] = (
    "parent_batch_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite")
)


def _assert_no_parented_versions() -> None:
    """Guard отката: версии с родителем — остановка до DDL (канон 0016/0020)."""
    conn = op.get_bind()
    parented = conn.execute(
        sa.text("SELECT COUNT(*) FROM plan_version WHERE parent_batch_id IS NOT NULL")
    ).scalar()
    if parented:
        raise RuntimeError(
            f"plan_version содержит {parented} версий с родителем записи:"
            " откат миграции 0021 молча потеряет их основу (stale-защиту оси) —"
            " требуется явное решение владельца, не downgrade"
        )


def upgrade() -> None:
    name, type_ = PARENT_COLUMN
    op.add_column(TABLE, sa.Column(name, type_, nullable=True))


def downgrade() -> None:
    _assert_no_parented_versions()
    name, _ = PARENT_COLUMN
    op.drop_column(TABLE, name)
