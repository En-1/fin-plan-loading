"""Справочник «% планового брака» аналитических групп (033/П.3, REQ-3).

Новая таблица `dict_scrap_rate`: доля планового брака группы (ДОЛЯ, не проценты:
0.05 = 5%) для рабочего значения брака месяца as_of (REQ-4: max(факт,
фактЗапуск × %АГ)). Справочник БЕЗ периода — группа одна на строку,
уникальность по коду. Редактируется владельцем через экран справочников
(запись в `DICTIONARIES`, `dictionaries_meta.py` — паттерн «модель → миграция →
мета»); **СИД ПУСТ** — предустановленных долей нет, «отсутствие записи = 0%»
сразу живо (NULL-политика операндов, REQ-3: чтение не падает).

Схема — по паттерну 0001/0002 (справочник измерения): id PK, код группы
Unicode(5) FK → `dict_analytic_group.code` (unique-колонка допускает FK —
тот же приём, что у `plan_output_fact`/`declared_input_row` из 0002/0013),
rate NUMERIC(6,4) (доли до 0.9999, точность 0.0001), таймстемпы аудита.
Уникальность кода — UniqueConstraint (именованный, как `uq_dict_cfo_code` в
0001); отдельный индекс не нужен — unique сам создаёт индекс на обоих
диалектах, join-путь чтения один (снимок экрана, не OLTP).

FK-направление: таблица ССЫЛАЕТСЯ на справочник групп; обратных ссылок нет —
`dict_scrap_rate` никто не FK-ит. Поэтому «downgrade FK-защита» паттерна 0019
(не удалять значение, на которое ссылается регистр) здесь вырождается в защиту
ДАННЫХ (канон 0016): откат отказывает ДО DDL, если владелец уже задал хоть
одну долю — DROP таблицы молча потерял бы его редакцию. Пустая таблица
откатывается чисто.

Ветвления по диалекту нет: только CREATE/DROP TABLE (типы Numeric/Unicode
компилируются одинаково); компиляция DDL под `mssql.dialect()` — отдельным
тестом (грабля `func.now()`, канон 0016). Литералы FK/UNIQUE — константы
модуля, синхронны `db.models` сверкой теста (грабля F8.3).

Revision ID: 0022_dict_scrap_rate
Revises: 0021_plan_version_parent
Create Date: 2026-12-17
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022_dict_scrap_rate"
down_revision: str | None = "0021_plan_version_parent"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "dict_scrap_rate"

#: Имена констрейнтов — синхронны db.models (сверка тестом, грабля F8.3).
FK_NAME = "fk_dict_scrap_rate_analytic_group"
UNIQUE_NAME = "uq_dict_scrap_rate_group"


def _assert_no_rates() -> None:
    """Guard отката: живые доли владельца — остановка ДО DDL (канон 0016/0021).

    FK-защита паттерна 0019 неприменима буквально: на `dict_scrap_rate` нет
    обратных ссылок. Тихая потеря здесь — данные самого справочника (редакции
    владельца через экран), от них и защищаемся.
    """
    rows = op.get_bind().execute(sa.text(f"SELECT COUNT(*) FROM {TABLE}")).scalar()
    if rows:
        raise RuntimeError(
            f"{TABLE} содержит {rows} записей: откат миграции 0022 молча потеряет"
            " заданные владельцем доли брака — требуется явное решение владельца,"
            " не downgrade"
        )


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("analytic_group_code", sa.Unicode(length=5), nullable=False),
        sa.Column("rate", sa.Numeric(precision=6, scale=4), nullable=False),
        # DATETIME2 + SYSDATETIME() на MS SQL — канон 0001/0016 (аудит справочника).
        sa.Column(
            "created_at",
            sa.DateTime(timezone=False),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=False),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["analytic_group_code"],
            ["dict_analytic_group.code"],
            name=FK_NAME,
        ),
        sa.UniqueConstraint("analytic_group_code", name=UNIQUE_NAME),
    )


def downgrade() -> None:
    _assert_no_rates()
    op.drop_table(TABLE)
