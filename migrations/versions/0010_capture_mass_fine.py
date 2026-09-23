"""Мера «масса в чистоте» в регистре захвата (F8.4).

Контракт регистра захвата — MINOR (см. `specs/008-registr-zahvata-vyborki/contracts/
capture-csv-format.md` 1.1.0, `capture-load-endpoint.md` 1.1.0, `capture-read-endpoints.md`
1.2.0, `specs/009-retenciya-registra-zahvata/contracts/capture-purge-endpoints.md` 1.1.0):
новая необязательная мера, которую считает ФинПлан на лету из 1С и кладёт в слепок готовой
(ADR-0006). Приложение её не вычисляет — только хранит и суммирует.

Добавляет три nullable-колонки, БЕЗ бэкфилла:

  - `capture_row.mass_fine_g` — `NUMERIC(18,3)`, симметрично `mass_g` той же таблицы;
  - `capture_batch.checksum_mass_fine_g` — `NUMERIC(28,3)`, симметрично `checksum_qty_pcs`/
    `checksum_mass_g`;
  - `capture_purge_item.checksum_mass_fine_g` — `NUMERIC(28,3)`, снимок характеристики версии
    на момент удаления. Построчной меры здесь нет и не будет (ADR-0006, поправка 1): таблица
    ведёт аудит по версии, а не по строке.

**БЭКФИЛЛА НЕТ, и это не упущение.** Пробы за прошлые слепки взять неоткуда: `NULL` у всех
185 091 существующей строки (`capture_id` 35 и 36 на дату ADR-0006, число подлежит пересчёту
на дату применения) означает «версия принята до расширения контракта», а не «чистого металла
нет» и не «сумма равна нулю» (ADR-0006, «Семантика NULL»). Грабля «`ADD COLUMN NOT NULL
DEFAULT` заполняет строки МОЛЧА» здесь не срабатывает по построению — нечего заполнять и
нечего сверять `rowcount`.

**ВЕТВЛЕНИЯ ПО ДИАЛЕКТУ НЕТ.** Все три колонки — новые, nullable, без `DEFAULT`, не участвуют
ни в одном ключе, индексе или ограничении: `op.add_column`/`op.drop_column` работают одинаково
на MS SQL и на SQLite, без `batch_alter_table` (тот же случай, что `0007`/`0008`).

**`ALTER INDEX … REBUILD (ONLINE = ON)` — ГРАБЛЯ ПРОВЕРЕНА И НЕ ПРИМЕНЯЕТСЯ.** Обе таблицы
(`capture_batch`, `capture_row`) несут LOB-колонки и уже пострадали от этой ошибки в F8.3
(ошибка 10635 — `docs/pitfalls.md`). Грабля срабатывает, когда `ALTER INDEX ... REBUILD WITH
(ONLINE = ON)` идёт ПОСЛЕ `UPDATE` в одной транзакции. Эта миграция не содержит ни одного
`UPDATE` (бэкфилла нет) и не перестраивает ни одного индекса вовсе: `ADD COLUMN NULL` без
`DEFAULT` — метаданная операция на MS SQL Enterprise, не требующая сканирования или
перестроения существующих строк, и не меняющая `data_compression` уже сжатых F8.3 индексов.
Вывод (`research.md` §7): грабля к этой ревизии не относится, и это решение зафиксировано
явно, а не по умолчанию — в отличие от `0004`/`0005`/`0009`, эта ревизия НЕ ветвится по
диалекту нигде.

**Откат защищён от тихой потери данных** (канон `0008_mass_fine_measure.py::downgrade`):
`downgrade()` отказывает, если хотя бы одна из трёх колонок несёт заполненное значение —
`DROP COLUMN` без этой проверки стёр бы боевые данные молча.

Revision ID: 0010_capture_mass_fine
Revises: 0009_capture_hygiene
Create Date: 2026-09-23
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.engine import Connection

revision: str = "0010_capture_mass_fine"
down_revision: str | None = "0009_capture_hygiene"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: (таблица, колонка) — порядок ОБЯЗАН быть согласован upgrade()/downgrade() (downgrade — в
#: обратном порядке добавления, канон существующих миграций регистра).
_NEW_COLUMNS: tuple[tuple[str, str], ...] = (
    ("capture_row", "mass_fine_g"),
    ("capture_batch", "checksum_mass_fine_g"),
    ("capture_purge_item", "checksum_mass_fine_g"),
)


def _assert_columns_empty(bind: Connection) -> None:
    """Остановиться, если откат снял бы колонку с заполненными данными.

    Тихая потеря боевых значений при `DROP COLUMN` запрещена принципом III — тот же приём,
    что `0008_mass_fine_measure.py::downgrade` (там — единственная колонка и таблица, здесь —
    три сразу, поэтому проверка одна на все).
    """
    offenders: list[str] = []
    for table, column in _NEW_COLUMNS:
        filled = bind.execute(
            sa.text(f"SELECT COUNT(*) FROM {table} WHERE {column} IS NOT NULL")
        ).scalar_one()
        if filled:
            offenders.append(f"{table}.{column}={filled}")
    if offenders:
        raise RuntimeError(
            "Откат снял бы колонку(и) с заполненными данными, а не пустышку: "
            f"{', '.join(offenders)}. Требуется отдельное решение, а не молчаливая потеря "
            "боевых значений (принцип III)."
        )


def upgrade() -> None:
    op.add_column(
        "capture_row", sa.Column("mass_fine_g", sa.Numeric(precision=18, scale=3), nullable=True)
    )
    op.add_column(
        "capture_batch",
        sa.Column("checksum_mass_fine_g", sa.Numeric(precision=28, scale=3), nullable=True),
    )
    op.add_column(
        "capture_purge_item",
        sa.Column("checksum_mass_fine_g", sa.Numeric(precision=28, scale=3), nullable=True),
    )


def downgrade() -> None:
    bind = op.get_bind()
    _assert_columns_empty(bind)

    op.drop_column("capture_purge_item", "checksum_mass_fine_g")
    op.drop_column("capture_batch", "checksum_mass_fine_g")
    op.drop_column("capture_row", "mass_fine_g")
