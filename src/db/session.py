"""Async SQLAlchemy session factory для app_fin_plan_db.

Используется как FastAPI Depends. В тестах перекрывается на in-memory SQLite
через dependency_overrides.

БД приложения — MS SQL Server. Один DATABASE_URL на оба драйвера: alembic
работает по нему как есть (mssql+pyodbc), приложение приводит его к
async-эквиваленту (mssql+aioodbc). Оба поверх ODBC Driver 18 (см. Dockerfile).
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import get_settings

_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def _coerce_async_url(url: str) -> str:
    """Преобразовать sync URL в async-эквивалент.

    mssql://... | mssql+pyodbc://... -> mssql+aioodbc://... (query-параметры,
    включая driver=ODBC+Driver+18+for+SQL+Server, сохраняются как есть)
    sqlite://...                     -> sqlite+aiosqlite://...
    Если URL уже async (+aioodbc / +aiosqlite), не меняем.
    """
    scheme = url.split("://", 1)[0]
    if scheme == "mssql+pyodbc":
        return "mssql+aioodbc://" + url.split("://", 1)[1]
    if scheme == "mssql":
        return "mssql+aioodbc://" + url[len("mssql://") :]
    if scheme == "sqlite":
        return "sqlite+aiosqlite://" + url[len("sqlite://") :]
    return url


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        url = _coerce_async_url(get_settings().database_url)
        kwargs: dict[str, Any] = {"echo": False, "future": True}
        if url.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False}
            # in-memory sqlite: одна общая БД на все соединения (тесты + app).
            if ":memory:" in url or url.endswith("sqlite+aiosqlite://"):
                from sqlalchemy.pool import StaticPool

                kwargs["poolclass"] = StaticPool
        else:
            # MSSQL — внешний сервер: проверяем соединение перед выдачей из пула
            # (разрывы по сети / рестарты сервера).
            kwargs["pool_pre_ping"] = True
        _engine = create_async_engine(url, **kwargs)
    return _engine


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    global _sessionmaker
    if _sessionmaker is None:
        _sessionmaker = async_sessionmaker(
            get_engine(), expire_on_commit=False, class_=AsyncSession
        )
    return _sessionmaker


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI Depends."""
    sm = get_sessionmaker()
    async with sm() as session:
        yield session


def reset_engine() -> None:
    """Для тестов — сбросить кешированный engine после изменения settings."""
    global _engine, _sessionmaker
    _engine = None
    _sessionmaker = None
