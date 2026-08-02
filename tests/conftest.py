"""Общие фикстуры тестов.

Окружение выставляется ДО импорта модулей приложения: Settings читает env при
первом обращении. БД тестов — in-memory SQLite, поэтому реальный MSSQL для
прогона не нужен и тесты не могут задеть боевые данные.
"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx import ASGITransport, AsyncClient
from jose import jwt
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

# --- окружение до импорта приложения ---------------------------------------
os.environ["DATABASE_URL"] = "sqlite+aiosqlite://"
os.environ["RETAIL_USERS_BASE_URL"] = "http://retail-users-test:8090"
# Код сервиса в retail_users — через ПОДЧЁРКИВАНИЕ (не как имя сервиса fin-plan).
os.environ["RETAIL_USERS_SERVICE_CODE"] = "fin_plan"
# Принудительно гасим JWKS-URL: верификация должна идти строго по локальному
# PEM, иначе тест уйдёт в сеть за ключом.
os.environ["RETAIL_USERS_JWKS_URL"] = ""

_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PRIVATE_PEM = _key.private_bytes(
    encoding=serialization.Encoding.PEM,
    format=serialization.PrivateFormat.PKCS8,
    encryption_algorithm=serialization.NoEncryption(),
).decode()
PUBLIC_PEM = (
    _key.public_key()
    .public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    .decode()
)
os.environ["RETAIL_USERS_JWT_PUBLIC_KEY"] = PUBLIC_PEM

# Импорт ПОСЛЕ установки env.
from app.auth import reset_public_key_cache  # noqa: E402
from app.config import reset_settings_cache  # noqa: E402
from app.main import app  # noqa: E402
from db.models import Base  # noqa: E402
from db.session import get_session  # noqa: E402
from tests.fixtures_planning import seed_dictionaries  # noqa: E402


def make_token(
    *,
    sub: str = "42",
    email: str = "user@karatov.co",
    services: list[str] | None = None,
    expires_in: timedelta = timedelta(hours=1),
    role: str | None = "analyst",
) -> str:
    """Собрать валидный RS256-токен, как его выпустил бы retail_users."""
    payload = {
        "sub": sub,
        "email": email,
        "services": ["fin_plan"] if services is None else services,
        "role": role,
        "exp": datetime.now(UTC) + expires_in,
    }
    return jwt.encode(payload, PRIVATE_PEM, algorithm="RS256")


@pytest.fixture(autouse=True)
def _reset_caches():
    """Каждый тест начинает с чистых кешей настроек и ключей."""
    reset_settings_cache()
    reset_public_key_cache()
    yield
    reset_settings_cache()
    reset_public_key_cache()


def _make_sqlite_engine():
    """In-memory SQLite со включённой проверкой внешних ключей.

    SQLite по умолчанию FK НЕ проверяет — без `PRAGMA foreign_keys=ON` негативные тесты записи
    в регистр (неизвестное направление и т.п.) проходили бы «успешно» и доказывали не то.
    """
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _record):  # noqa: ANN001
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


@pytest.fixture
async def db_sessionmaker():
    """In-memory SQLite со схемой из моделей.

    StaticPool — иначе каждое соединение получило бы свою пустую БД.
    """
    engine = _make_sqlite_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    await engine.dispose()


@pytest.fixture
async def planning_sessionmaker():
    """Тестовая БД регистра: схема из моделей + справочники, засеянные как в реальной.

    Состояние соответствует применённым миграциям `0002` + `0003` (канон направлений — «ОПТ»);
    согласованность фикстуры с миграциями закреплена `tests/test_migration_0003_directions.py`.
    """
    engine = _make_sqlite_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with sessionmaker() as session:
        await seed_dictionaries(session)
    yield sessionmaker
    await engine.dispose()


@asynccontextmanager
async def _asgi_client(sessionmaker):
    """HTTP-клиент поверх ASGI-приложения с подменённой сессией БД."""

    async def _override_session():
        async with sessionmaker() as session:
            yield session

    app.dependency_overrides[get_session] = _override_session
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
async def planning_client(planning_sessionmaker):
    """HTTP-клиент с засеянной БД регистра (для тестов загрузки плана)."""
    async with _asgi_client(planning_sessionmaker) as ac:
        yield ac


@pytest.fixture
async def client(db_sessionmaker):
    """HTTP-клиент с пустой БД (схема из моделей, без справочников)."""
    async with _asgi_client(db_sessionmaker) as ac:
        yield ac


@pytest.fixture
def auth_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {make_token()}"}
