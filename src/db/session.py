"""Async SQLAlchemy session factory для app_fin_plan_db.

Используется как FastAPI Depends. В тестах перекрывается на in-memory SQLite
через dependency_overrides.

БД приложения — MS SQL Server. Один DATABASE_URL на оба драйвера: alembic
работает по нему как есть (mssql+pyodbc), приложение приводит его к
async-эквиваленту (mssql+aioodbc). Оба поверх ODBC Driver 18 (см. Dockerfile).

Второй движок — синхронный (`get_capture_engine` / `get_capture_session`): им пользуется
только публикация захвата (`capture/writer.py`), которую роутер выполняет в рабочем потоке.
Причина — `fast_executemany`: на `mssql+aioodbc` он не работает (слотированная обёртка
курсора без `__dict__`, `docs/pitfalls.md`), а на синхронном `pyodbc` порция строк уходит
одним `executemany`. Механизм задаёт переключатель `CAPTURE_LOAD_WRITER`; оба его
положения идут через этот же движок, откат — смена окружения и рестарт (specs/039).
Кэш движка — модульный, сбрасывается вместе с остальными в `reset_engine()`.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import Engine, create_engine
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session

from app.config import get_settings

_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None
_capture_engine: Engine | None = None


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


def _coerce_sync_url(url: str) -> str:
    """Преобразовать URL в sync-эквивалент — обратное `_coerce_async_url`.

    mssql+aioodbc://... | mssql://... -> mssql+pyodbc://... (query-параметры сохраняются)
    sqlite+aiosqlite://...            -> sqlite://...
    Если URL уже sync (+pyodbc / sqlite), не меняем.
    """
    scheme = url.split("://", 1)[0]
    if scheme in ("mssql+aioodbc", "mssql"):
        return "mssql+pyodbc://" + url.split("://", 1)[1]
    if scheme == "sqlite+aiosqlite":
        return "sqlite://" + url.split("://", 1)[1]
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


def get_capture_engine() -> Engine:
    """Синхронный движок публикации захвата — кэш на процесс (specs/039, contracts §2).

    MS SQL: пул `pool_size=1, max_overflow=1` — под одну одновременную публикацию.
    Overflow нужен, чтобы вторая публикация того же ключа дошла до UNIQUE и разрешила
    гонку контрактом (200/409), а не ждала соединение до таймаута пула (500). Флаг
    `fast_executemany` и слушатель размеров параметров — только на положении
    `fast_executemany`; `insertmanyvalues` идёт через тот же движок страницами INSERT.
    SQLite (тесты): `StaticPool` и `check_same_thread=False` — сессия работает в потоке
    `run_in_threadpool`, параметры пула к SQLite не применяются.
    """
    global _capture_engine
    if _capture_engine is None:
        url = _coerce_sync_url(get_settings().database_url)
        fast = get_settings().capture_load_writer == "fast_executemany"
        scheme = url.split("://", 1)[0]
        if scheme == "mssql+pyodbc":
            kwargs: dict[str, Any] = {"pool_pre_ping": True, "pool_size": 1, "max_overflow": 1}
            if fast:
                kwargs["fast_executemany"] = True
            _capture_engine = create_engine(url, **kwargs)
        elif scheme == "sqlite":
            from sqlalchemy.pool import StaticPool

            _capture_engine = create_engine(
                url, poolclass=StaticPool, connect_args={"check_same_thread": False}
            )
        else:
            raise RuntimeError(
                f"Синхронный движок захвата не поддерживает драйвер {scheme!r}: "
                "ожидается mssql+pyodbc или sqlite"
            )
        if fast:
            # Импорт на месте, не в шапке: модуль тянет pyodbc, который нужен только на
            # этом пути; остальное приложение работает и без него (хост без unixODBC).
            from app.capture.insert_sizes import bind_capture_param_sizes

            bind_capture_param_sizes(_capture_engine)
    return _capture_engine


async def get_capture_session() -> AsyncIterator[Session]:
    """FastAPI Depends: синхронная сессия публикации для рабочего потока.

    Закрывается в `finally` при любом исходе: соединение возвращается в пул вместе
    с блокировками незавершённой транзакции.
    """
    session = Session(get_capture_engine(), expire_on_commit=False)
    try:
        yield session
    finally:
        session.close()


def reset_engine() -> None:
    """Для тестов — сбросить кешированные engine после изменения settings."""
    global _engine, _sessionmaker, _capture_engine
    if _capture_engine is not None:
        _capture_engine.dispose()
    _engine = None
    _sessionmaker = None
    _capture_engine = None
