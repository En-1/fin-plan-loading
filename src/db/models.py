"""Модели БД app_fin_plan_db.

Заготовка сервиса содержит раздел «Справочники» — три базовых справочника
финансового планирования. Схема намеренно плоская: заготовка задаёт каркас
(типы, миграции, CRUD, UI), прикладные сущности плана добавляются отдельными
спецификациями.

Строковые поля — NVARCHAR (Unicode), т.к. значения на русском.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Unicode,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def _bigint_identity() -> object:
    """BIGINT-идентификатор для append-only таблиц.

    На MS SQL — BIGINT IDENTITY; на SQLite (тесты) BIGINT PRIMARY KEY не является
    алиасом rowid и не автоинкрементится, поэтому там подменяем на INTEGER.
    """
    return BigInteger().with_variant(Integer(), "sqlite")


def _loaded_at_type() -> object:
    """DATETIME2 на MS SQL; DATETIME на SQLite (тесты)."""
    return DateTime(timezone=False).with_variant(mssql.DATETIME2(), "mssql")


class TimestampMixin:
    """Служебные поля аудита. server_default — время СУБД, не приложения."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=False),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class Cfo(Base, TimestampMixin):
    """Центр финансовой ответственности."""

    __tablename__ = "dict_cfo"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(Unicode(50), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(Unicode(255), nullable=False)
    parent_code: Mapped[str | None] = mapped_column(Unicode(50), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class BudgetItem(Base, TimestampMixin):
    """Статья бюджета (доход / расход)."""

    __tablename__ = "dict_budget_item"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(Unicode(50), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(Unicode(255), nullable=False)
    # income | expense — тип статьи; валидируется на уровне API (см. DICT_REGISTRY).
    kind: Mapped[str] = mapped_column(Unicode(20), nullable=False, default="expense")
    group_name: Mapped[str | None] = mapped_column(Unicode(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Currency(Base, TimestampMixin):
    """Валюта."""

    __tablename__ = "dict_currency"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(Unicode(3), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(Unicode(255), nullable=False)
    symbol: Mapped[str | None] = mapped_column(Unicode(10), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


# ---------------------------------------------------------------------------
# Регистр «План выпуска» (F2) — справочники измерений, журнал загрузок, факт.
# Схема — контракт (принцип I); версионируемая append-only загрузка (принцип III).
# Финализация имён/типов из data-model.md (specs/001-registr-plan-vypuska).
# ---------------------------------------------------------------------------


class PlanIndicator(Base, TimestampMixin):
    """Показатель плана (локальный справочник). Старт: {«План выпуска»}."""

    __tablename__ = "dict_plan_indicator"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(Unicode(50), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(Unicode(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class PlanKind(Base, TimestampMixin):
    """Вид плана (локальный справочник). {Годовой, Оперативный}.

    Имя коллидирует с `Справочники.КлассификаторВидовПланов` источника (там —
    продуктовые линии); наша ось — тип планового цикла, не продуктовая линия.
    """

    __tablename__ = "dict_plan_kind"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(Unicode(50), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(Unicode(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class PlanDirection(Base, TimestampMixin):
    """Направление (локальный справочник). Вкл. сентинел «Итого».

    «Итого» — сентинел оперативного плана без разбивки по направлению; это НЕ
    агрегат годового файла «ИТОГ» (тот не грузится вовсе).
    """

    __tablename__ = "dict_plan_direction"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(Unicode(50), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(Unicode(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class AnalyticGroup(Base, TimestampMixin):
    """Аналитическая группа — ЛОКАЛЬНОЕ ЗЕРКАЛО источника.

    Источник: `bigsoft5_bi_storage.dbo.Справочники.АналитическиеГруппы`
    (read-only, отдельный сервер — учётка/топология в research.md/skeleton-map).
    FK через границу серверов невозможен → зеркало по натуральному ключу `Код`
    (NVARCHAR(5)); синхронизация зеркала с источником — вне F2.
    """

    __tablename__ = "dict_analytic_group"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(Unicode(5), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(Unicode(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class LoadBatch(Base):
    """Журнал загрузок / версия (append-only) — аудит и версионирование (III).

    Одна запись = одна загрузка = одна версия. Текущая версия строки регистра
    определяется через `max(loaded_at)` по кортежу измерений (status — аудит
    исхода загрузки, НЕ флаг активной версии). Тай-брейк текущей версии на
    чтении (F4) — по `(loaded_at, id)`; `id` монотонен (append-only).

    Авторитетный дефолт реальной БД — SYSDATETIME() (DATETIME2, 100 нс), его
    ставит миграция 0002; грубый CURRENT_TIMESTAMP (~3.3 мс) рисковал бы ничьёй
    `max(loaded_at)`. Здесь server_default=func.now() — лишь кросс-диалектный
    fallback для create_all в тестах (принцип V: схему реальной БД владеет alembic).
    """

    __tablename__ = "load_batch"

    id: Mapped[int] = mapped_column(
        _bigint_identity(), primary_key=True, autoincrement=True
    )
    loaded_at: Mapped[datetime] = mapped_column(
        _loaded_at_type(), server_default=func.now(), nullable=False
    )
    loaded_by: Mapped[str] = mapped_column(Unicode(255), nullable=False)
    source_file: Mapped[str] = mapped_column(Unicode(400), nullable=False)
    param_year: Mapped[int] = mapped_column(Integer, nullable=False)
    param_plan_kind: Mapped[str] = mapped_column(Unicode(50), nullable=False)
    as_of: Mapped[date | None] = mapped_column(Date, nullable=True)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Unicode(20), nullable=False)


class PlanOutputFact(Base):
    """Регистр «План выпуска»: масса по кортежу 5 измерений в версии загрузки.

    Натуральный ключ строки — кортеж 5 измерений В РАМКАХ версии (`load_batch_id`);
    физической UNIQUE на 5 измерений без версии нет (иначе повторная загрузка
    версии невозможна). Ресурс этапа 1 — только `mass_g`; схема расширяема
    добавлением столбцов-мер (MINOR по контракту).
    """

    __tablename__ = "plan_output_fact"

    id: Mapped[int] = mapped_column(
        _bigint_identity(), primary_key=True, autoincrement=True
    )
    period: Mapped[date] = mapped_column(Date, nullable=False)
    indicator_code: Mapped[str] = mapped_column(
        Unicode(50),
        ForeignKey("dict_plan_indicator.code", name="fk_plan_output_fact_indicator"),
        nullable=False,
    )
    plan_kind_code: Mapped[str] = mapped_column(
        Unicode(50),
        ForeignKey("dict_plan_kind.code", name="fk_plan_output_fact_plan_kind"),
        nullable=False,
    )
    direction_code: Mapped[str] = mapped_column(
        Unicode(50),
        ForeignKey("dict_plan_direction.code", name="fk_plan_output_fact_direction"),
        nullable=False,
    )
    analytic_group_code: Mapped[str] = mapped_column(
        Unicode(5),
        ForeignKey(
            "dict_analytic_group.code", name="fk_plan_output_fact_analytic_group"
        ),
        nullable=False,
    )
    mass_g: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    load_batch_id: Mapped[int] = mapped_column(
        _bigint_identity(),
        ForeignKey("load_batch.id", name="fk_plan_output_fact_load_batch"),
        nullable=False,
    )

    __table_args__ = (
        # Идемпотентность версии: без дублей кортежа измерений внутри одной загрузки.
        UniqueConstraint(
            "load_batch_id",
            "period",
            "indicator_code",
            "plan_kind_code",
            "direction_code",
            "analytic_group_code",
            name="uq_plan_output_fact_version",
        ),
        # Выборка текущей версии (max(loaded_at) через join к load_batch).
        Index(
            "ix_plan_output_fact_dims",
            "period",
            "indicator_code",
            "plan_kind_code",
            "direction_code",
            "analytic_group_code",
            "load_batch_id",
        ),
        # Явный access-path FK/истории по версии — требование F2 (data-model §1).
        # Префикс uq-индекса технически покрывает чтение по load_batch_id, так что
        # индекс избыточен; оставлен намеренно, а стоимость на записи ничтожна:
        # путь записи — разовая пакетная загрузка, не OLTP (plan.md, Scale/Scope).
        Index("ix_plan_output_fact_load_batch", "load_batch_id"),
    )
