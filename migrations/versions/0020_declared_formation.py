"""Метка формирования на пачках declared-входов (032/П.1, волна приёмки Э2-1).

Входы принадлежат ФОРМИРОВАНИЮ — паре (базис, слепок) (решение владельца
2026-12-14): две nullable-колонки `declared_input_batch`:

- `basis_batch_id` — выбранный план-базис (единая ссылка на load_batch; у экранной
  записи версии — её же load_batch);
- `capture_id` — слепок экрана в момент записи.

БЭКФИЛЛА НЕТ: действующие пачки приёмки 027 (тестовые, 2 пачки/27 строк) остаются
БЕЗ метки — ретро-метку не ставить (032/П.5): они не показываются в scoped-выдаче
снимка и живут только в аудите. NULL ≠ ноль: NULL — «контекст формирования не
фиксировался» (пачки до 032), не «формирование без базиса».

ГРАБЛИ НЕ ПРИМЕНЯЮТСЯ: миграция — только `ADD COLUMN` nullable без DEFAULT (тихое
заполнение молча не срабатывает по построению) и без UPDATE/перестроек индексов
(грабля 10635); FK НЕ заводится осознанно: существование ссылок метки проверяет
write-путь на приёме (load_load_batch/load_capture → 422), а ALTER ADD CONSTRAINT
на SQLite не существует — batch_alter_table с recreate ради дублирующей проверки
не стоит (см. докстринг модели). Ветвления по диалекту нет: ADD/DROP COLUMN
компилируются одинаково для MS SQL и SQLite.

Откат защищён от тихой потери контекста (канон 0016/0017): downgrade отказывает ДО
DDL, если есть хоть одна пачка С меткой — их контекст формирования был бы потерян
молча; пачки без метки откатываются чисто.

Revision ID: 0020_declared_formation
Revises: 0019_direction_exhibition
Create Date: 2026-12-14
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0020_declared_formation"
down_revision: str | None = "0019_direction_exhibition"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "declared_input_batch"

#: Колонки метки: обе nullable, FK нет (валидация на приёме — см. докстринг модуля).
FORMATION_COLUMNS: tuple[tuple[str, sa.types.TypeEngine[int]], ...] = (
    ("basis_batch_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite")),
    ("capture_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite")),
)


def _assert_no_marked_batches() -> None:
    """Guard отката: живые пачки с меткой — остановка до DDL (канон 0016)."""
    conn = op.get_bind()
    marked = conn.execute(
        sa.text(
            "SELECT COUNT(*) FROM declared_input_batch"
            " WHERE basis_batch_id IS NOT NULL OR capture_id IS NOT NULL"
        )
    ).scalar()
    if marked:
        raise RuntimeError(
            f"declared_input_batch содержит {marked} пачек с меткой формирования:"
            " откат миграции 0020 молча потеряет их контекст (базис, слепок) —"
            " требуется явное решение владельца, не downgrade"
        )


def upgrade() -> None:
    for name, type_ in FORMATION_COLUMNS:
        op.add_column(TABLE, sa.Column(name, type_, nullable=True))


def downgrade() -> None:
    _assert_no_marked_batches()
    for name, _ in reversed(FORMATION_COLUMNS):
        op.drop_column(TABLE, name)
