"""Модели БД app_fin_plan_db.

Заготовка сервиса содержит раздел «Справочники» — три базовых справочника
финансового планирования. Схема намеренно плоская: заготовка задаёт каркас
(типы, миграции, CRUD, UI), прикладные сущности плана добавляются отдельными
спецификациями.

Строковые поля — NVARCHAR (Unicode), т.к. значения на русском.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, Unicode, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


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
