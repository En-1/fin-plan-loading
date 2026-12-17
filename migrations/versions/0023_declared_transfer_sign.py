"""Знак переноса строк declared-регистра (033/П.6, REQ-6): минус = обратный перенос.

Живая приёмка 17.12: владелец планирует не по месяцам, а суммой за горизонт —
обратный перенос (X+1 → X) обязан вводиться одним числом со знаком, без
перестановки осей. Парсер 019 уже не требует `mass_g > 0` (033/П.6), но CHECK
ревизии 0018 `ck_declared_input_row_mass_sign_rule`
`(period = request_period) OR (mass_g > 0)` запрещает минус у переноса на уровне
схемы: приложение примет строку и упадёт на INSERT (IntegrityError → 500),
вместо честного контракта «перенос — знаковая величина».

Правило знака (бриф 033, REQ-6):

- корректировка (`period = request_period`) — ЛЮБОЙ знак, 0 = отмена (не менялось);
- перенос (`period != request_period`) — ЗНАКОВАЯ величина: минус = обратный
  перенос X+1 → X (математика `transfer_cell`: to +M, from −M — знак массы сам
  разворачивает клетки); 0 запрещён — пустого итога не бывает.

Инвариант ЗАМЕНЯЕТСЯ (канон 0011/0017/0018, второй CHECK не заводится):
`(period = request_period) OR (mass_g <> 0)` под именем
`ck_declared_input_row_mass_signed`. БЭКФИЛЛА НЕТ: прежние строки удовлетворяют
новому правилу автоматически (у лежащих переносов mass_g > 0 ⊂ mass_g <> 0;
нулей у переносов 0018 не допускал) — `WITH CHECK ADD` не отвергает ни одной
лежащей строки.

**Ветвление по диалекту** — как в 0011/0012/0017/0018: MS SQL (снятие и
добавление CHECK отдельными инструкциями, `WITH CHECK ADD` валидирует лежащие
строки) и SQLite (`batch_alter_table`). Порядок шагов не создаёт промежуточного
состояния: между DROP и ADD нет ни одной вставки.

**Откат** возвращает литерал 0018 ДОСЛОВНО и отказывает ДО DDL, если в регистре
есть хоть один минус-перенос — иначе откат молча запретил бы живые данные
(принцип III, канон 0013: «ни строки, ни заголовка, ни аудита»).

Литералы CHECK — константы модуля, синхронны `db.models` сверкой теста 0023
(грабля F8.3); владелец инварианта — головная ревизия (канон 0017): 0023
принял эстафету у 0018, чей тест стал историческим.

**ГРАБЛЯ 10635 (`ONLINE = ON` после `UPDATE` при LOB) НЕ ПРИМЕНЯЕТСЯ:** миграция не
содержит `UPDATE` и не перестраивает индексы — только замена CHECK.

Revision ID: 0023_declared_transfer_sign
Revises: 0022_dict_scrap_rate
Create Date: 2026-12-17
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.engine import Connection

revision: str = "0023_declared_transfer_sign"
down_revision: str | None = "0022_dict_scrap_rate"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "declared_input_row"

#: Прежний CHECK (ревизия 0018, ДОСЛОВНО) — откат возвращает его.
CHECK_PREVIOUS = "(period = request_period) OR (mass_g > 0)"
CHECK_PREVIOUS_NAME = "ck_declared_input_row_mass_sign_rule"

#: Новый инвариант знака (033/П.6): корректировка — любой знак; перенос —
#: знаковая величина, 0 запрещён (минус = обратный перенос X+1 → X).
CHECK_CONDITION = "(period = request_period) OR (mass_g <> 0)"
CHECK_CONSTRAINT_NAME = "ck_declared_input_row_mass_signed"


def _is_mssql(bind: Connection) -> bool:
    """Единственное место, решающее «диалект умеет прямой ALTER/drop CHECK вне batch»."""
    return bind.dialect.name == "mssql"


def _negative_transfer_rows(bind: Connection) -> int:
    """Строки, живущие только при новом правиле: откат запретил бы их молча.

    Минус легален у корректировок и с 0018; живой ТОЛЬКО при 0023 — минус у
    ПЕРЕНОСА (оси различны): прежний CHECK требует у него строго `> 0`.
    """
    return int(
        bind.execute(
            sa.text(
                "SELECT COUNT(*) FROM declared_input_row"
                " WHERE period != request_period AND mass_g < 0"
            )
        ).scalar_one()
    )


def upgrade() -> None:
    bind = op.get_bind()
    if _is_mssql(bind):
        op.drop_constraint(CHECK_PREVIOUS_NAME, TABLE, type_="check")
        op.execute(
            sa.text(
                f"ALTER TABLE {TABLE} WITH CHECK ADD CONSTRAINT "
                f"{CHECK_CONSTRAINT_NAME} CHECK ({CHECK_CONDITION})"
            )
        )
    else:
        with op.batch_alter_table(TABLE) as batch:
            batch.drop_constraint(CHECK_PREVIOUS_NAME, type_="check")
            batch.create_check_constraint(
                CHECK_CONSTRAINT_NAME, sa.text(CHECK_CONDITION)
            )


def downgrade() -> None:
    bind = op.get_bind()
    negative = _negative_transfer_rows(bind)
    if negative:
        raise RuntimeError(
            f"declared_input_row содержит {negative} минус-переносов"
            " (period != request_period, mass_g < 0): откат вернул бы CHECK 0018"
            " и запретил бы живые данные. Требуется отдельное решение,"
            " а не тихая потеря (принцип III)."
        )
    if _is_mssql(bind):
        op.drop_constraint(CHECK_CONSTRAINT_NAME, TABLE, type_="check")
        op.execute(
            sa.text(
                f"ALTER TABLE {TABLE} WITH CHECK ADD CONSTRAINT "
                f"{CHECK_PREVIOUS_NAME} CHECK ({CHECK_PREVIOUS})"
            )
        )
    else:
        with op.batch_alter_table(TABLE) as batch:
            batch.drop_constraint(CHECK_CONSTRAINT_NAME, type_="check")
            batch.create_check_constraint(CHECK_PREVIOUS_NAME, sa.text(CHECK_PREVIOUS))
