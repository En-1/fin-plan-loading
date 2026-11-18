"""Журнал прогонов: применённый лимит `balances` — колонка `balances_limit` (Ш6.2/Б).

До Ш6.2 журнал отвечал «каким правилом сработал прогон» только для суточной и недельной
гранулярностей; для балансов лимит виден был лишь в HTTP-ответе момента. Правило
доказуемости (принцип III) требует след в самом журнале: через полгода на вопрос «каким
лимитом balances сработал августовский прогон» должна отвечать запись прогона, а не
история настроек (та же мотивация, что у `summary_limit`/`detail_limit` из F8.2).

Единственное изменение схемы — `ADD COLUMN balances_limit INT NULL`. Бэкфилла нет и быть
не может: у прогонов до Ш6.2 применённое значение нигде не зафиксировано, дописывать его
задним числом значило бы фабриковать свидетельство. NULL у старых прогонов — «правило
balances ещё не фиксировалось», это отдельное состояние, а не пустое значение (бэклог
окна 017, планирование 021).

Обе операции — обычный `ADD/DROP COLUMN` без индексов и CHECK: ветвления по диалекту не
требуется (канон 0013 — ветвление нужно там, где DROP ловится FK или пересборкой).

**Откат защищён от тихой потери свидетельства** (канон 0011/0013, принцип III):
`downgrade()` отказывает ДО любых DDL, если в журнале есть хоть один прогон с непустым
`balances_limit`, — терять зафиксированное применённое правило миграционным откатом
нельзя, это решение владельца, а не рутина. Пустая по значению колонка откатывается
чисто: терять нечего.

**ГРАБЛЯ 10635 (`ONLINE = ON` после `UPDATE` при LOB) НЕ ПРИМЕНЯЕТСЯ:** миграция не
содержит `UPDATE` и не перестраивает индексы.

Revision ID: 0014_capture_purge_run_balances_limit
Revises: 0013_declared_inputs
Create Date: 2026-11-18
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.engine import Connection

revision: str = "0014_capture_purge_run_balances_limit"
down_revision: str | None = "0013_declared_inputs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Литералы синхронны модели `db.models.CapturePurgeRun.balances_limit` (состав/тип/
#: nullable — тройная сверка тестом `test_migration_0014_purge_run_balances_limit.py`,
#: грабля F8.3: пока миграция — единственный источник боевой схемы).
TABLE_NAME = "capture_purge_run"
COLUMN_NAME = "balances_limit"


def _assert_no_applied_balances_rule(bind: Connection) -> None:
    """Остановиться, если откат уронил бы зафиксированное применённое правило.

    `DROP COLUMN` при живых значениях — тихая потеря свидетельства «каким лимитом
    balances сработал прогон» (принцип III). Отказ ДО любых DDL оставляет схему
    накатанной — точка принятия решения, а не полуоткат (канон 0011/0013).
    """
    applied = bind.execute(
        sa.text(
            f"SELECT COUNT(*) FROM {TABLE_NAME}"
            f" WHERE {COLUMN_NAME} IS NOT NULL"
        )
    ).scalar_one()
    if applied:
        raise RuntimeError(
            f"Откат удалил бы применённый лимит balances у {applied} прогонов журнала: "
            "терять зафиксированное правило откатом нельзя. Требуется отдельное "
            "решение, а не отказ посреди DDL (принцип III)."
        )


def upgrade() -> None:
    op.add_column(TABLE_NAME, sa.Column(COLUMN_NAME, sa.Integer(), nullable=True))


def downgrade() -> None:
    _assert_no_applied_balances_rule(op.get_bind())
    op.drop_column(TABLE_NAME, COLUMN_NAME)
