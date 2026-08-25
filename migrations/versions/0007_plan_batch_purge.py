"""Удаление версии планового регистра: признак очистки строк и журнал удалений (F10).

Контракт регистра v1.3.0 → v1.4.0 (MINOR, см.
specs/013-udalenie-versii-plana/contracts/plan-purge-endpoint.md §3): добавляется АТРИБУТ
версии; состав измерений, состав мер и правило чтения «текущий план = `max(loaded_at)`» не
меняются — именно поэтому запросы потребителей править не нужно.

Добавляет:

  - `load_batch.rows_purged_at` — момент, когда строки версии были удалены ИЛИ НАЧАЛИ
    удаляться; NULL означает «строки на месте». Существующие версии получают NULL, переливки
    данных нет;
  - `plan_batch_purge` — прогон удаления (кто, когда, какая версия, режим, размер порции,
    последствие для «текущего плана», фактически удалённые строки). Создаётся ДЛЯ КАЖДОГО
    прогона, включая сухой и включая прогон, которому нечего удалять.

**БЭКФИЛЛА НЕТ, и это не упущение.** Колонка nullable и без `DEFAULT`: `NULL` — содержательное
значение «строки на месте», а не заглушка. Поэтому грабля «`ADD COLUMN NOT NULL DEFAULT`
заполняет строки МОЛЧА» (см. «Грабли» CLAUDE.md) здесь не срабатывает по построению — нечего
заполнять и нечего сверять. Ср. `0006`, где бэкфилл 1350 строк пришлось делать явным `UPDATE`
со сверкой `rowcount`.

**ВЕТВЛЕНИЯ ПО ДИАЛЕКТУ НЕТ, и это тоже осознанно.** Ветвление нужно там, где меняются
ограничения или nullability СУЩЕСТВУЮЩЕЙ колонки: `ALTER TABLE … DROP CONSTRAINT` и
`ALTER COLUMN` на SQLite не существуют (`0006` ветвится именно поэтому). Здесь добавляется
НОВАЯ nullable-колонка, не участвующая ни в одном ключе, индексе и ограничении, — ровно случай
`0005`, где обычный `op.drop_column` работает и на SQLite (3.35+), без `batch_alter_table`.

**FK `plan_batch_purge.load_batch_id → load_batch.id` — ЕСТЬ.** Прямая противоположность
`capture_purge_item.capture_id`, где внешнего ключа сознательно НЕТ. Причина различия одна и
та же — удаляется ли запись версии:

  - версия ЗАХВАТА удаляется целиком (явное удаление), и FK сделал бы это невозможным:
    `DELETE FROM capture_batch` упёрся бы в ссылку из аудита;
  - запись версии ПЛАНА не удаляется никогда — метаданные сохраняются, включая случай нулевого
    числа строк. Поэтому то самое поведение, которое там было блокирующим, здесь ЖЕЛАЕМОЕ: FK
    технически запрещает нарушить требование задним числом.

Наличие FK закреплено ПОЗИТИВНОЙ ассерцией в `tests/test_migration_0007_plan_purge.py`: без неё
следующая правка схемы снимет ключ «по аналогии с захватом», не заметив, что причина там была
обратной.

`load_batch.status` в схеме НЕ меняется: он аудит исхода загрузки, а не жизненного цикла строк.
Промежуточное состояние «очищается» опознаётся самой отметкой `rows_purged_at` (она ставится до
первой порции), а не отдельным значением статуса — второй признак дублировал бы первый.

Миграция чисто структурная — offline-режим (`alembic upgrade --sql`) для неё применим.

Revision ID: 0007_plan_batch_purge
Revises: 0006_contract_type_and_measures
Create Date: 2026-08-24
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mssql

revision: str = "0007_plan_batch_purge"
down_revision: str | None = "0006_contract_type_and_measures"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _bigint() -> sa.types.TypeEngine:
    """BIGINT на MS SQL; INTEGER на SQLite (там BIGINT PK не автоинкрементится)."""
    return sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def _moment() -> sa.types.TypeEngine:
    """DATETIME2 на MS SQL; DATETIME на SQLite. Тот же тип, что у `load_batch.loaded_at`.

    Совпадение типа с `loaded_at` существенно: обе отметки сравниваются между собой при разборе
    «когда загрузили и когда очистили», и расхождение точности дало бы отрицательную разницу
    (та же грабля, из-за которой существует `db_now()` вместо `func.now()`).
    """
    return sa.DateTime().with_variant(mssql.DATETIME2(), "mssql")


def upgrade() -> None:
    # 1. Признак очистки на версии. Nullable без DEFAULT — существующие версии получают NULL,
    #    что и означает «строки на месте».
    op.add_column("load_batch", sa.Column("rows_purged_at", _moment(), nullable=True))

    # 2. Журнал удалений планового регистра. Один уровень (в отличие от пары
    #    capture_purge_run/capture_purge_item): прогона по множеству версий не существует —
    #    одна версия за вызов, список решает человек.
    op.create_table(
        "plan_batch_purge",
        sa.Column("purge_id", _bigint(), autoincrement=True, nullable=False),
        sa.Column("load_batch_id", _bigint(), nullable=False),
        sa.Column("mode", sa.Unicode(length=10), nullable=False),
        sa.Column("requested_by", sa.Unicode(length=255), nullable=False),
        sa.Column(
            "started_at",
            _moment(),
            # В СКОБКАХ обязательно: иначе на пиннутой sqlalchemy 2.0.36 ломается разбор
            # выражения для SQLite (грабля F2, fix-коммит f9d5519).
            server_default=sa.text("(SYSDATETIME())"),
            nullable=False,
        ),
        # NULL = прогон не завершён (идёт либо прерван). Единственное назначение поля.
        sa.Column("finished_at", _moment(), nullable=True),
        sa.Column("chunk_rows", sa.Integer(), nullable=False),
        # Последствие для «текущего плана», посчитанное ДО удаления. Хранится значениями, а не
        # выводится запросом: это состояние регистра на момент решения, и пересчитать его потом
        # невозможно — регистр другой, а удалённой версии в нём нет.
        sa.Column("rows_total", sa.Integer(), nullable=False),
        sa.Column("rows_in_current_plan", sa.Integer(), nullable=False),
        sa.Column("tuples_reverting", sa.Integer(), nullable=False),
        sa.Column("tuples_disappearing", sa.Integer(), nullable=False),
        # ФАКТИЧЕСКИ удалено: 0 для сухого прогона, NULL до финализации, меньше rows_total при
        # прерывании.
        sa.Column("rows_deleted", sa.Integer(), nullable=True),
        # Дочистка версии после прерванного прогона. server_default нужен только на случай,
        # если таблица когда-нибудь получит строки не от сервиса; сервис ставит значение всегда.
        sa.Column(
            "resumed", sa.Boolean(), server_default=sa.text("0"), nullable=False
        ),
        sa.PrimaryKeyConstraint("purge_id"),
        # FK — см. докстринг модуля. Без ON DELETE: удалять `load_batch` нельзя, и ключ это
        # закрепляет технически.
        sa.ForeignKeyConstraint(
            ["load_batch_id"], ["load_batch.id"], name="fk_plan_batch_purge_load_batch"
        ),
    )
    # Журнал читается вопросом «что происходило с версией N».
    op.create_index(
        "ix_plan_batch_purge_batch", "plan_batch_purge", ["load_batch_id", "started_at"]
    )


def downgrade() -> None:
    # Обратный порядок. Ни одной строки регистра и ни одной записи `load_batch` downgrade не
    # удаляет: он снимает СПОСОБНОСТЬ различать очищенные версии, а не данные. Побочный эффект,
    # который нужно назвать вслух: после откатa версия, у которой строки были удалены, станет
    # неотличима от версии, которая всегда была пустой, — свидетельство останется только в логах
    # сервиса. Поэтому откат этой миграции на боевом контуре осмыслен лишь как часть общего
    # откатa релиза, а не как самостоятельное действие.
    op.drop_index("ix_plan_batch_purge_batch", table_name="plan_batch_purge")
    op.drop_table("plan_batch_purge")
    # Обычный DROP COLUMN: колонка не участвует ни в ключе, ни в индексе, ни в ограничении.
    op.drop_column("load_batch", "rows_purged_at")
