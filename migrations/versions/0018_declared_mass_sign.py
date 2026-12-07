"""Знак массы строк declared-регистра (030/П.2, приёмка 027): минус у корректировок.

Живая приёмка 07.12: «клиент заказал меньше» — ручная корректировка обязана уметь
минус. `mass_g` корректировки — аддитивная ДЕЛЬТА в свёртке (ЕщеЗаяв = ПП − ЗУ + КМ,
фронт и сервер уже складывают со знаком), но CHECK ревизии 0013
`ck_declared_input_row_mass_non_negative` (mass_g >= 0) запрещал запись минуса
на уровне схемы: приложение отбивало 422 ещё ДО констрейнта — наследие
консервативного контракта 019.

Правило знака (бриф 030, П.2):

- корректировка (`period = request_period`) — ЛЮБОЙ знак (дельта; 0 — отмена);
- перенос (`period != request_period`) — строго `> 0` (масса — итог-абсолют);
- 0 валиден всегда.

Инвариант ЗАМЕНЯЕТСЯ (второй CHECK не заводится — канон 0011/0017):
`(period = request_period) OR (mass_g > 0)` под именем
`ck_declared_input_row_mass_sign_rule`. БЭКФИЛЛА НЕТ: прежние строки (mass_g >= 0)
удовлетворяют новому правилу автоматически — `WITH CHECK ADD` не отвергает ни одну
лежащую строку.

**Ветвление по диалекту** — как в 0011/0012/0017: MS SQL (снятие и добавление CHECK
отдельными инструкциями, `WITH CHECK ADD` валидирует лежащие строки) и SQLite
(`batch_alter_table`). Порядок шагов не создаёт промежуточного состояния: между
DROP и ADD нет ни одной вставки.

**Откат** возвращает прежний литерал ДОСЛОВНО (ревизия 0013) и отказывает ДО DDL,
если в регистре есть хоть одна строка с минусом — иначе откат молча запретил бы
живые данные (принцип III, канон 0013: «ни строки, ни заголовка, ни аудита»).

Литералы CHECK — константы модуля, синхронны `db.models` тройной сверкой теста
(грабля F8.3); владелец инварианта — головная ревизия (канон 0017).

**ГРАБЛЯ 10635 (`ONLINE = ON` после `UPDATE` при LOB) НЕ ПРИМЕНЯЕТСЯ:** миграция не
содержит `UPDATE` и не перестраивает индексы — только замена CHECK.

Revision ID: 0018_declared_mass_sign
Revises: 0017_capture_sales
Create Date: 2026-12-07
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.engine import Connection

revision: str = "0018_declared_mass_sign"
down_revision: str | None = "0017_capture_sales"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "declared_input_row"

#: Прежний CHECK (ревизия 0013, ДОСЛОВНО) — откат возвращает его.
CHECK_PREVIOUS = "mass_g >= 0"
CHECK_PREVIOUS_NAME = "ck_declared_input_row_mass_non_negative"

#: Новый инвариант знака (030/П.2): корректировка — любой знак; перенос — строго > 0.
CHECK_CONDITION = "(period = request_period) OR (mass_g > 0)"
CHECK_CONSTRAINT_NAME = "ck_declared_input_row_mass_sign_rule"


def _is_mssql(bind: Connection) -> bool:
    """Единственное место, решающее «диалект умеет прямой ALTER/drop CHECK вне batch»."""
    return bind.dialect.name == "mssql"


def _negative_rows(bind: Connection) -> int:
    """Строки, живущие только при новом правиле: откат запретил бы их молча.

    Минус легален только у корректировок, но прежний CHECK (mass_g >= 0) запрещает
    минус у ЛЮБОЙ строки — считаем все отрицательные, независимо от второй оси.
    """
    return int(
        bind.execute(
            sa.text("SELECT COUNT(*) FROM declared_input_row WHERE mass_g < 0")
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
    negative = _negative_rows(bind)
    if negative:
        raise RuntimeError(
            f"declared_input_row содержит {negative} строк с минусом у переноса:"
            " откат вернул бы CHECK mass_g >= 0 и запретил бы живые данные."
            " Требуется отдельное решение, а не тихая потеря (принцип III)."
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
            batch.create_check_constraint(
                CHECK_PREVIOUS_NAME, sa.text(CHECK_PREVIOUS)
            )
