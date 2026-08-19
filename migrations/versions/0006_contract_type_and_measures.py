"""Шестое измерение «Вид договора» и меры по показателю (F9.1).

Контракт регистра v1.1.0 → v1.2.0 (MINOR, см.
specs/010-vid-dogovora-i-mery/contracts/measures-and-contract-type.md):

  - справочник `dict_plan_contract_type` (2 значения) + колонка `contract_type_code` в регистре;
    уникальный ключ версии расширяется с 5 до 6 измерений;
  - справочник мер `dict_plan_measure` (единица, аддитивность) и связка
    `plan_indicator_measure` — правило «какие меры осмысленны у показателя» становится ДАННЫМИ;
  - три новые меры `revenue` / `margin` (рубли) и `turnover_months` (месяцы), все nullable;
    обязательность `mass_g` СНЯТА (строка «Плана оборачиваемости» массы не несёт);
  - пополнение `dict_plan_indicator` (+3 показателя) и `dict_plan_direction` (+«ОСП»).

**БЭКФИЛЛ.** В регистре есть данные (на боевом контуре 1350 строк). Колонка добавляется
nullable, заполняется ЯВНЫМ `UPDATE` со сверкой числа затронутых строк и только потом
доводится до `NOT NULL`. `ADD COLUMN NOT NULL DEFAULT` дал бы тот же результат молча: если
предусловие окажется другим, миграция всё равно отрапортует успех. Тот же приём, что в `0003`
(там `rowcount != 1` останавливает миграцию, чтобы «успешный no-op» не оставил справочник без
канонного значения).

**ДВА ДИАЛЕКТА.** SQLite (тесты) не умеет ни `ALTER TABLE … DROP CONSTRAINT`, ни
`ALTER COLUMN`, а `uq_plan_output_fact_version` создан миграцией `0002` ВНУТРИ `CREATE TABLE` —
снять его без пересборки таблицы нельзя в принципе. Поэтому финальный шаг ветвится: MS SQL —
прямые `ALTER`, SQLite — `batch_alter_table` (пересборка таблицы). Пересобирать таблицу на
боевом MS SQL ради единообразия было бы хуже: переливка данных вместо правки метаданных.

⚠️ Следствие, которое тест не закрывает: на SQLite перестройка уникального индекса — это
создание новой таблицы и переливка строк, на MS SQL — изменение индекса на месте. Тест
доказывает ПОСТУСЛОВИЯ (число строк, состав ключа, значения), но не механику; поведение
MS SQL на боевых данных проверяется на приёмке (specs/010-vid-dogovora-i-mery/quickstart.md).

Миграция **только online**: читает состояние БД (предусловия и число затронутых строк),
поэтому offline-режим `alembic upgrade --sql` для неё не применим — как для `0003`.

Revision ID: 0006_contract_type_and_measures
Revises: 0005_capture_purge
Create Date: 2026-08-19
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_contract_type_and_measures"
down_revision: str | None = "0005_capture_purge"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# --- стартовые данные -------------------------------------------------------

#: Значение по умолчанию шестого измерения. Дублируется в `app.planning.measures`
#: (`DEFAULT_CONTRACT_TYPE`) — совпадение закреплено тестом, иначе объявление и запись
#: разъедутся молча.
DEFAULT_CONTRACT_TYPE = "С покупателем"

#: Вид договора: `code == name`, кириллица — как у остальных локальных справочников.
CONTRACT_TYPES: tuple[str, ...] = ("С давальцем", DEFAULT_CONTRACT_TYPE)

#: Меры: код = ИМЯ КОЛОНКИ регистра (латиница) — по нему валидация записи находит значение в
#: строке. Валюта денежных мер (рубль) фиксируется контрактом, а не строкой справочника.
MEASURES: tuple[tuple[str, str, str, bool], ...] = (
    ("mass_g", "Масса, г", "грамм", True),
    ("revenue", "Выручка", "рубль", True),
    ("margin", "Маржа", "рубль", True),
    # Отношение, а не количество: сумма месяцев не является бизнес-величиной.
    ("turnover_months", "Оборачиваемость, мес", "месяц", False),
)

NEW_INDICATORS: tuple[str, ...] = ("План остатков", "План оборачиваемости", "План продаж")

#: Новое направление. ⚠️ НЕ возврат канона, уведённого миграцией `0003` («ОСП заявки» →
#: «ОПТ заявки», «Остатки ОСП» → «ОПТ остатки»), а отдельное девятое направление: в справочнике
#: «ОСП» соседствует с «ОПТ *», и оператор должен видеть разницу при выборе.
NEW_DIRECTIONS: tuple[str, ...] = ("ОСП",)

#: Объявление «показатель → допустимые меры» (6 строк).
INDICATOR_MEASURES: tuple[tuple[str, str], ...] = (
    ("План выпуска", "mass_g"),
    ("План остатков", "mass_g"),
    ("План оборачиваемости", "turnover_months"),
    ("План продаж", "mass_g"),
    ("План продаж", "revenue"),
    ("План продаж", "margin"),
)

#: Новые меры регистра (все nullable — какие осмысленны, определяет показатель).
NEW_MEASURE_COLUMNS: tuple[tuple[str, int, int], ...] = (
    ("revenue", 18, 2),
    ("margin", 18, 2),
    # Месяцы, не деньги: единицы, редко десятки — (9,2) с запасом.
    ("turnover_months", 9, 2),
)

_DIMENSIONS_5 = (
    "period",
    "indicator_code",
    "plan_kind_code",
    "direction_code",
    "analytic_group_code",
)
_UQ_COLUMNS_5 = ("load_batch_id", *_DIMENSIONS_5)
_UQ_COLUMNS_6 = ("load_batch_id", *_DIMENSIONS_5, "contract_type_code")
_IX_COLUMNS_5 = (*_DIMENSIONS_5, "load_batch_id")
_IX_COLUMNS_6 = (*_DIMENSIONS_5, "contract_type_code", "load_batch_id")

_UQ_NAME = "uq_plan_output_fact_version"
_IX_NAME = "ix_plan_output_fact_dims"
_FK_CONTRACT_TYPE = "fk_plan_output_fact_contract_type"

_FACT = sa.table(
    "plan_output_fact",
    sa.column("contract_type_code", sa.Unicode),
    sa.column("mass_g", sa.Numeric),
    sa.column("revenue", sa.Numeric),
    sa.column("margin", sa.Numeric),
    sa.column("turnover_months", sa.Numeric),
    sa.column("indicator_code", sa.Unicode),
    sa.column("direction_code", sa.Unicode),
)


def _timestamps() -> list[sa.Column]:
    """Служебные поля аудита — как в справочниках 0001/0002."""
    return [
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
    ]


def _fact_row_count() -> int:
    return (
        op.get_bind()
        .execute(sa.select(sa.func.count()).select_from(_FACT))
        .scalar_one()
    )


def _assert_absent(table: str, codes: Sequence[str]) -> None:
    """Остановиться, если добавляемые значения справочника уже есть.

    Молчаливое «уже есть» здесь опаснее падения: справочник — контракт, и совпадение кода
    означает, что БД не в том состоянии, из которого эта миграция умеет добавлять.
    """
    tbl = sa.table(table, sa.column("code", sa.Unicode))
    present = (
        op.get_bind()
        .execute(sa.select(tbl.c.code).where(tbl.c.code.in_(list(codes))))
        .scalars()
        .all()
    )
    if present:
        raise RuntimeError(
            f"В {table} уже есть значения {sorted(present)}: справочник не в том состоянии, "
            "из которого эта миграция умеет добавлять. Нужна ручная сверка."
        )


def _seed(table: str, rows: list[dict[str, object]]) -> None:
    columns = [sa.column(name, sa.Unicode) for name in rows[0]]
    op.bulk_insert(sa.table(table, *columns), rows)


def upgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    # 1) Справочники-родители FK.
    op.create_table(
        "dict_plan_contract_type",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.Unicode(length=50), nullable=False),
        sa.Column("name", sa.Unicode(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_dict_plan_contract_type_code"),
    )
    op.create_index(
        "ix_dict_plan_contract_type_code", "dict_plan_contract_type", ["code"]
    )

    op.create_table(
        "dict_plan_measure",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.Unicode(length=50), nullable=False),
        sa.Column("name", sa.Unicode(length=255), nullable=False),
        sa.Column("unit", sa.Unicode(length=50), nullable=False),
        sa.Column("is_additive", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_dict_plan_measure_code"),
    )
    op.create_index("ix_dict_plan_measure_code", "dict_plan_measure", ["code"])

    _seed(
        "dict_plan_contract_type",
        [{"code": code, "name": code} for code in CONTRACT_TYPES],
    )
    op.bulk_insert(
        sa.table(
            "dict_plan_measure",
            sa.column("code", sa.Unicode),
            sa.column("name", sa.Unicode),
            sa.column("unit", sa.Unicode),
            sa.column("is_additive", sa.Boolean),
        ),
        [
            {"code": code, "name": name, "unit": unit, "is_additive": additive}
            for code, name, unit, additive in MEASURES
        ],
    )

    # 2) Пополнение существующих справочников — ДО связки (родитель её FK).
    _assert_absent("dict_plan_indicator", NEW_INDICATORS)
    _assert_absent("dict_plan_direction", NEW_DIRECTIONS)
    _seed("dict_plan_indicator", [{"code": c, "name": c} for c in NEW_INDICATORS])
    _seed("dict_plan_direction", [{"code": c, "name": c} for c in NEW_DIRECTIONS])

    # 3) Объявление «показатель → допустимые меры» — правило данными, а не соглашением.
    op.create_table(
        "plan_indicator_measure",
        sa.Column("indicator_code", sa.Unicode(length=50), nullable=False),
        sa.Column("measure_code", sa.Unicode(length=50), nullable=False),
        *_timestamps(),
        sa.PrimaryKeyConstraint("indicator_code", "measure_code"),
        sa.ForeignKeyConstraint(
            ["indicator_code"],
            ["dict_plan_indicator.code"],
            name="fk_plan_indicator_measure_indicator",
        ),
        sa.ForeignKeyConstraint(
            ["measure_code"],
            ["dict_plan_measure.code"],
            name="fk_plan_indicator_measure_measure",
        ),
    )
    op.bulk_insert(
        sa.table(
            "plan_indicator_measure",
            sa.column("indicator_code", sa.Unicode),
            sa.column("measure_code", sa.Unicode),
        ),
        [
            {"indicator_code": indicator, "measure_code": measure}
            for indicator, measure in INDICATOR_MEASURES
        ],
    )

    # 4) Колонки регистра: сначала nullable — так добавление не зависит ни от данных, ни от
    #    редакции сервера (на MS SQL Standard `ADD COLUMN NOT NULL DEFAULT` перезаписывает
    #    таблицу целиком).
    op.add_column(
        "plan_output_fact",
        sa.Column("contract_type_code", sa.Unicode(length=50), nullable=True),
    )
    for name, precision, scale in NEW_MEASURE_COLUMNS:
        op.add_column(
            "plan_output_fact",
            sa.Column(name, sa.Numeric(precision=precision, scale=scale), nullable=True),
        )

    # 5) БЭКФИЛЛ существующих строк — явно и со сверкой числа строк.
    before = _fact_row_count()
    updated = bind.execute(
        _FACT.update().values(contract_type_code=DEFAULT_CONTRACT_TYPE)
    ).rowcount
    if updated != before:
        raise RuntimeError(
            f"Бэкфилл вида договора затронул {updated} строк из {before}: колонка через шаг "
            "станет NOT NULL, и оставшийся NULL уронил бы ALTER уже после части изменений. "
            "Требуется ручная сверка состояния регистра."
        )

    # 6) Доводка схемы до целевой. Индекс измерений снимаем ДО пересборки таблицы: на SQLite
    #    batch-режим иначе попытается воссоздать его в прежнем составе.
    op.drop_index(_IX_NAME, table_name="plan_output_fact")
    if is_sqlite:
        with op.batch_alter_table("plan_output_fact") as batch:
            batch.alter_column(
                "contract_type_code",
                existing_type=sa.Unicode(length=50),
                nullable=False,
                server_default=DEFAULT_CONTRACT_TYPE,
            )
            batch.alter_column(
                "mass_g",
                existing_type=sa.Numeric(precision=18, scale=2),
                nullable=True,
            )
            batch.drop_constraint(_UQ_NAME, type_="unique")
            batch.create_unique_constraint(_UQ_NAME, list(_UQ_COLUMNS_6))
            batch.create_foreign_key(
                _FK_CONTRACT_TYPE,
                "dict_plan_contract_type",
                ["contract_type_code"],
                ["code"],
            )
    else:
        op.alter_column(
            "plan_output_fact",
            "contract_type_code",
            existing_type=sa.Unicode(length=50),
            nullable=False,
            server_default=DEFAULT_CONTRACT_TYPE,
        )
        op.alter_column(
            "plan_output_fact",
            "mass_g",
            existing_type=sa.Numeric(precision=18, scale=2),
            nullable=True,
        )
        op.drop_constraint(_UQ_NAME, "plan_output_fact", type_="unique")
        op.create_unique_constraint(_UQ_NAME, "plan_output_fact", list(_UQ_COLUMNS_6))
        op.create_foreign_key(
            _FK_CONTRACT_TYPE,
            "plan_output_fact",
            "dict_plan_contract_type",
            ["contract_type_code"],
            ["code"],
        )
    op.create_index(_IX_NAME, "plan_output_fact", list(_IX_COLUMNS_6))

    after = _fact_row_count()
    if after != before:
        raise RuntimeError(
            f"Число строк регистра изменилось при перестройке схемы: было {before}, стало "
            f"{after}. Это потеря или размножение данных — миграция откатывается."
        )


def _assert_downgrade_preconditions() -> None:
    """Остановиться, если откат исказил бы данные. ВСЕ условия — до первого `ALTER`.

    Почему до, а не по ходу: `ALTER COLUMN … NOT NULL` на строках с `NULL` упал бы сам, но уже
    после части изменений и с сообщением про констрейнт вместо причины; снятие колонки вида
    договора не упало бы ВОВСЕ — оно молча схлопнуло бы разные факты в дубли по пяти измерениям;
    снятие колонок новых мер тоже не упало бы — оно молча удалило бы выручку и маржу.
    """
    bind = op.get_bind()
    without_mass = bind.execute(
        sa.select(sa.func.count()).select_from(_FACT).where(_FACT.c.mass_g.is_(None))
    ).scalar_one()
    if without_mass:
        raise RuntimeError(
            f"В plan_output_fact есть {without_mass} строк без массы (показатели, у которых "
            "масса не осмысленна). Возврат `mass_g` в NOT NULL означал бы либо потерю этих "
            "строк, либо запись массы 0, которой в источнике не было. Требуется отдельное "
            "решение, а не автоматический откат."
        )

    other_types = (
        bind.execute(
            sa.select(_FACT.c.contract_type_code)
            .where(_FACT.c.contract_type_code != DEFAULT_CONTRACT_TYPE)
            .distinct()
        )
        .scalars()
        .all()
    )
    if other_types:
        raise RuntimeError(
            f"В plan_output_fact есть строки с видом договора {sorted(other_types)}: снятие "
            "измерения схлопнуло бы разные плановые факты в дубли по пяти измерениям. "
            "Требуется отдельное решение (перенос строк корректирующей версией)."
        )

    # Новые меры: `drop_column` уносит их значения БЕЗ ошибки — то есть тихая потеря данных,
    # ровно то, что принцип III запрещает. Симметрично проверке массы выше.
    for name, _, _ in NEW_MEASURE_COLUMNS:
        filled = bind.execute(
            sa.select(sa.func.count())
            .select_from(_FACT)
            .where(_FACT.c[name].isnot(None))
        ).scalar_one()
        if filled:
            raise RuntimeError(
                f"В plan_output_fact есть {filled} строк с заполненной мерой {name}: откат снял "
                "бы колонку и удалил эти значения молча. Требуется отдельное решение."
            )

    # Значения справочников, добавленные этой миграцией, тоже проверяем ЗДЕСЬ, а не после DDL:
    # иначе сообщение про справочник придёт, когда полтаблицы уже перестроено, и корректность
    # будет держаться на откате DDL-транзакции, а не на порядке проверок.
    _assert_no_facts_referencing("indicator_code", NEW_INDICATORS)
    _assert_no_facts_referencing("direction_code", NEW_DIRECTIONS)


def _assert_no_facts_referencing(column: str, codes: Sequence[str]) -> None:
    """Не удалять значение справочника, на которое ссылается регистр (приём миграции 0003)."""
    bind = op.get_bind()
    used = bind.execute(
        sa.select(sa.func.count())
        .select_from(_FACT)
        .where(_FACT.c[column].in_(list(codes)))
    ).scalar_one()
    if used:
        raise RuntimeError(
            f"В plan_output_fact есть {used} строк со значениями {list(codes)} в {column}: "
            "удаление значения справочника изменило бы смысл уже загруженных данных."
        )


def _delete_seed(table: str, codes: Sequence[str]) -> None:
    tbl = sa.table(table, sa.column("code", sa.Unicode))
    deleted = op.get_bind().execute(
        tbl.delete().where(tbl.c.code.in_(list(codes)))
    ).rowcount
    if deleted != len(codes):
        raise RuntimeError(
            f"Ожидалось удалить {len(codes)} строк из {table}, удалено {deleted}. "
            "Справочник не в том состоянии, из которого эта миграция умеет откатываться."
        )


def downgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    _assert_downgrade_preconditions()
    before = _fact_row_count()

    op.drop_index(_IX_NAME, table_name="plan_output_fact")
    if is_sqlite:
        with op.batch_alter_table("plan_output_fact") as batch:
            batch.drop_constraint(_FK_CONTRACT_TYPE, type_="foreignkey")
            batch.drop_constraint(_UQ_NAME, type_="unique")
            batch.create_unique_constraint(_UQ_NAME, list(_UQ_COLUMNS_5))
            batch.drop_column("contract_type_code")
            batch.alter_column(
                "mass_g",
                existing_type=sa.Numeric(precision=18, scale=2),
                nullable=False,
            )
    else:
        op.drop_constraint(_FK_CONTRACT_TYPE, "plan_output_fact", type_="foreignkey")
        op.drop_constraint(_UQ_NAME, "plan_output_fact", type_="unique")
        op.create_unique_constraint(_UQ_NAME, "plan_output_fact", list(_UQ_COLUMNS_5))
        # `mssql_drop_default=True` — ОБЯЗАТЕЛЬНО: `alter_column(server_default=…)` создал на
        # MS SQL БЕЗЫМЯННЫЙ default-констрейнт (`DF__plan_outp__…`), и он держит колонку —
        # простой `DROP COLUMN` сервер отклонит («The object DF__… is dependent on column»).
        # Alembic сбрасывает такой констрейнт только по этому флагу (alembic/ddl/mssql.py).
        # На SQLite ветка выше снимает колонку пересборкой таблицы, поэтому тест на SQLite этот
        # отказ увидеть НЕ МОЖЕТ — тот самый класс «SQLite не доказывает механику MS SQL».
        op.drop_column("plan_output_fact", "contract_type_code", mssql_drop_default=True)
        op.alter_column(
            "plan_output_fact",
            "mass_g",
            existing_type=sa.Numeric(precision=18, scale=2),
            nullable=False,
        )
    op.create_index(_IX_NAME, "plan_output_fact", list(_IX_COLUMNS_5))

    for name, _, _ in NEW_MEASURE_COLUMNS:
        op.drop_column("plan_output_fact", name)

    after = _fact_row_count()
    if after != before:
        raise RuntimeError(
            f"Число строк регистра изменилось при откате схемы: было {before}, стало {after}."
        )

    # Справочные значения — в обратном порядке зависимостей: сначала связка, затем справочники.
    op.drop_table("plan_indicator_measure")
    # Предусловия «на эти значения не ссылается регистр» проверены в
    # `_assert_downgrade_preconditions()` до первого DDL.
    _delete_seed("dict_plan_indicator", NEW_INDICATORS)
    _delete_seed("dict_plan_direction", NEW_DIRECTIONS)

    op.drop_index("ix_dict_plan_measure_code", table_name="dict_plan_measure")
    op.drop_table("dict_plan_measure")
    op.drop_index(
        "ix_dict_plan_contract_type_code", table_name="dict_plan_contract_type"
    )
    op.drop_table("dict_plan_contract_type")
