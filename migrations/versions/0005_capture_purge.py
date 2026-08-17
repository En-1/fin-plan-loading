"""Ретенция регистра выборки: признак очистки строк и журнал удалений (F8.2).

Добавляет:
  - `capture_batch.rows_purged_at` — момент, когда строки версии были удалены; NULL
    означает «строки на месте». Существующие версии получают NULL, переливки данных нет;
  - `capture_purge_run` — прогон удаления (кто, когда, какая операция, какое правило
    применено, итоги). Создаётся ДЛЯ КАЖДОГО прогона, включая сухой и включая прогон,
    которому нечего удалять: принцип III требует аудировать факт удаления, а «нечего было
    удалять» — тоже факт;
  - `capture_purge_item` — позиция прогона на каждую затронутую версию, вместе с
    СОХРАНЁННЫМИ характеристиками версии. Для явно удалённой версии это единственный
    оставшийся след того, что она существовала.

Разделение контуров префиксом `capture_` — принцип I конституции v1.2.0.

**На `capture_purge_item.capture_id` внешнего ключа СОЗНАТЕЛЬНО НЕТ.** Требование «аудит
переживает удаление версии» несовместимо с FK ни в одном варианте: без `ON DELETE` удаление
версии упрётся в ссылку из аудита; `CASCADE` уничтожит аудит вместе с версией (ровно то,
что запрещено); `SET NULL` оставит запись без идентификатора, о котором она свидетельствует.
Целостность обеспечивается тем, что запись создаёт сервис в той же транзакции, что и
изменение версии. Отсутствие FK закреплено НЕГАТИВНОЙ проверкой в
`tests/test_migration_0005_purge.py` — иначе его «улучшат» позже и требование станет
неисполнимым.

**`capture_batch.status` в схеме НЕ меняется.** Новые значения жизненного цикла (`purging`,
`purged`) — изменение кода, а не DDL: `CHECK`-ограничения на `status` нет (`0004`), и это
было осознанным решением F8.1.

`op.add_column` / `op.drop_column` БЕЗ пакетного режима, в отличие от `0004`: там
`batch_alter_table` понадобился потому, что SQLite отказывается удалять колонку,
участвующую во внешнем ключе. `rows_purged_at` не участвует ни в одном ключе, ни в одном
индексе и ни в одном ограничении, поэтому обычный `DROP COLUMN` там работает (SQLite 3.35+).

Миграция чисто структурная — offline-режим (`alembic upgrade --sql`) для неё применим.

Revision ID: 0005_capture_purge
Revises: 0004_capture_register
Create Date: 2026-08-17
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mssql

revision: str = "0005_capture_purge"
down_revision: str | None = "0004_capture_register"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _bigint() -> sa.types.TypeEngine:
    """BIGINT на MS SQL; INTEGER на SQLite (там BIGINT PK не автоинкрементится)."""
    return sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def _moment() -> sa.types.TypeEngine:
    """DATETIME2 на MS SQL; DATETIME на SQLite. Для служебных отметок времени."""
    return sa.DateTime().with_variant(mssql.DATETIME2(), "mssql")


def _as_of() -> sa.types.TypeEngine:
    """DATETIME2(6): микросекунды `as_of` значимы — это идентичность версии.

    В журнале тип обязан совпадать с `capture_batch.as_of`: иначе сохранённая
    характеристика удалённой версии отличалась бы от исходной округлением, и сверка
    «журнал против снимка до удаления» перестала бы сходиться.
    """
    return sa.DateTime().with_variant(mssql.DATETIME2(precision=6), "mssql")


def upgrade() -> None:
    # 1. Признак очистки на версии. Nullable — существующие версии получают NULL,
    #    что и означает «строки на месте».
    op.add_column("capture_batch", sa.Column("rows_purged_at", _moment(), nullable=True))

    # 2. Прогон удаления.
    op.create_table(
        "capture_purge_run",
        sa.Column("run_id", _bigint(), autoincrement=True, nullable=False),
        sa.Column("operation", sa.Unicode(length=20), nullable=False),
        sa.Column("mode", sa.Unicode(length=10), nullable=False),
        sa.Column(
            "started_at",
            _moment(),
            # В СКОБКАХ обязательно: иначе на пиннутой sqlalchemy 2.0.36 ломается разбор
            # выражения для SQLite (грабля F2, fix-коммит f9d5519).
            server_default=sa.text("(SYSDATETIME())"),
            nullable=False,
        ),
        # NULL = прогон не завершён. Единственное назначение поля — опознать прерывание.
        sa.Column("finished_at", _moment(), nullable=True),
        sa.Column("requested_by", sa.Unicode(length=255), nullable=False),
        # NULL для `delete_version`: там правила нет, есть решение человека по id.
        sa.Column("summary_limit", sa.Integer(), nullable=True),
        sa.Column("detail_limit", sa.Integer(), nullable=True),
        sa.Column("chunk_rows", sa.Integer(), nullable=False),
        # Итоги: NULL до финализации, вместе с `finished_at`.
        sa.Column("versions_purged", sa.Integer(), nullable=True),
        sa.Column("versions_skipped", sa.Integer(), nullable=True),
        sa.Column("rows_deleted", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("run_id"),
    )
    op.create_index("ix_capture_purge_run_started", "capture_purge_run", ["started_at"])

    # 3. Позиция прогона на одну версию + сохранённые характеристики версии.
    op.create_table(
        "capture_purge_item",
        sa.Column("run_id", _bigint(), nullable=False),
        # БЕЗ FK на capture_batch — см. докстринг модуля.
        sa.Column("capture_id", _bigint(), nullable=False),
        sa.Column("action", sa.Unicode(length=20), nullable=False),
        sa.Column("skip_reason", sa.Unicode(length=30), nullable=True),
        sa.Column("pinned_refs", sa.Integer(), nullable=True),
        sa.Column("rows_planned", sa.Integer(), nullable=False),
        sa.Column("rows_deleted", sa.Integer(), nullable=False),
        sa.Column("as_of", _as_of(), nullable=False),
        sa.Column("grain", sa.Unicode(length=10), nullable=False),
        sa.Column("fingerprint", sa.Unicode(length=64), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("checksum_qty_pcs", sa.Numeric(28, 3), nullable=False),
        sa.Column("checksum_mass_g", sa.Numeric(28, 3), nullable=False),
        # Одна версия участвует в прогоне не более одного раза.
        sa.PrimaryKeyConstraint("run_id", "capture_id"),
        sa.ForeignKeyConstraint(
            ["run_id"], ["capture_purge_run.run_id"], name="fk_capture_purge_item_run"
        ),
    )
    op.create_index(
        "ix_capture_purge_item_capture", "capture_purge_item", ["capture_id", "run_id"]
    )


def downgrade() -> None:
    # Обратный порядок: позиции ссылаются на прогоны, поэтому сначала позиции.
    op.drop_index("ix_capture_purge_item_capture", table_name="capture_purge_item")
    op.drop_table("capture_purge_item")
    op.drop_index("ix_capture_purge_run_started", table_name="capture_purge_run")
    op.drop_table("capture_purge_run")
    # Обычный DROP COLUMN: колонка не участвует ни в ключе, ни в индексе, ни в ограничении.
    op.drop_column("capture_batch", "rows_purged_at")
