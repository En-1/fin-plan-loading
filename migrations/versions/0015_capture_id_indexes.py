"""Индексы пиннинга ретенции: `capture_id` у загрузок плана и строк регистра входов.

Пути доступа источников закреплённости (`capture/retention.py:225-239`) шли сканом:
`WHERE capture_id IN (…)` по `load_batch` и `declared_input_row` без единого индекса на
колонке. Замер 18.11 (окно 021): `declared_input_row` пуст, `capture_purge_run` — 18 строк,
сегодня бесплатно; append-only рост регистра с Э2 делает сканы заметными, поэтому индексы
добавлены превентивно (бэклог 021, should_fix verify+review круг 1).

Оба индекса — одиночные, не UNIQUE: закрепитель — сам факт ссылки, а не её форма;
дублей ссылок SQL допускает (несколько загрузок на один слепок), и уникальность здесь
меняла бы контракт записи. Литералы синхронны моделям (`db.models.LoadBatch`,
`db.models.DeclaredInputRow`) — тройная сверка тестом
`test_migration_0015_capture_id_indexes.py` (грабля F8.3: пока миграция — единственный
источник боевой схемы).

Ветвления по диалекту нет: `CREATE INDEX` на одной bigint-колонке кросс-диалектно.
ГРАБЛЯ 10635 (`ONLINE = ON` после UPDATE при LOB) НЕ ПРИМЕНЯЕТСЯ: миграция не содержит
UPDATE и не перестраивает существующие индексы — колонка без LOB.

Откат — чистые `DROP INDEX`: индекс не хранит свидетельств (принцип III не задействован),
guard-остановка канонов 0011/0013/0014 (тихая потеря данных/правила) здесь не нужна —
деградация плана запроса видна и решаема повторным накатом, это не потеря.

Revision ID: 0015_capture_id_indexes
Revises: 0014_purge_run_balances_limit
Create Date: 2026-11-24
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0015_capture_id_indexes"
down_revision: str | None = "0014_purge_run_balances_limit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Литералы синхронны моделям: состав (колонка) и имена — тройная сверка тестом
#: `test_migration_0015_capture_id_indexes.py`.
LOAD_BATCH_INDEX = "ix_load_batch_capture"
DECLARED_ROW_INDEX = "ix_declared_input_row_capture"


def upgrade() -> None:
    op.create_index(LOAD_BATCH_INDEX, "load_batch", ["capture_id"])
    op.create_index(DECLARED_ROW_INDEX, "declared_input_row", ["capture_id"])


def downgrade() -> None:
    op.drop_index(DECLARED_ROW_INDEX, table_name="declared_input_row")
    op.drop_index(LOAD_BATCH_INDEX, table_name="load_batch")
