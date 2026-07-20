"""Проверка JWT-гарда: кто получает 401, кто 403, кто проходит."""
from __future__ import annotations

from datetime import timedelta

import pytest

from tests.conftest import make_token

PROTECTED = "/api/v1/fin-plan/dictionaries/meta"


async def test_no_header_returns_401(client):
    r = await client.get(PROTECTED)
    assert r.status_code == 401


async def test_missing_bearer_prefix_returns_401(client):
    r = await client.get(PROTECTED, headers={"Authorization": make_token()})
    assert r.status_code == 401


async def test_garbage_token_returns_401(client):
    r = await client.get(PROTECTED, headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code == 401


async def test_expired_token_returns_401(client):
    token = make_token(expires_in=timedelta(seconds=-30))
    r = await client.get(PROTECTED, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


async def test_token_without_service_code_returns_403(client):
    """Токен валиден, но доступ к fin_plan не выдан — это 403, а не 401."""
    token = make_token(services=["adops"])
    r = await client.get(PROTECTED, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 403


async def test_service_code_is_underscored_not_hyphenated(client):
    """Регрессия: код сервиса в retail_users — `fin_plan`, а не `fin-plan`.

    Имя сервиса, репозитория, образа и поддомена пишется через дефис, и легко
    machinally перепутать. Дефисный вариант доступа давать не должен.
    """
    token = make_token(services=["fin-plan"])
    r = await client.get(PROTECTED, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 403

    token_ok = make_token(services=["fin_plan"])
    r_ok = await client.get(PROTECTED, headers={"Authorization": f"Bearer {token_ok}"})
    assert r_ok.status_code == 200


async def test_valid_token_passes(client, auth_headers):
    r = await client.get(PROTECTED, headers=auth_headers)
    assert r.status_code == 200
    assert "dictionaries" in r.json()


async def test_me_returns_identity(client, auth_headers):
    r = await client.get("/api/v1/fin-plan/auth/me", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == 42
    assert body["email"] == "user@karatov.co"


async def test_logout_requires_auth(client):
    r = await client.post("/api/v1/fin-plan/auth/logout")
    assert r.status_code == 401


async def test_logout_confirms_for_valid_token(client, auth_headers):
    r = await client.post("/api/v1/fin-plan/auth/logout", headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["status"] == "logged_out"


@pytest.mark.parametrize("path", ["/healthz", "/version"])
async def test_health_endpoints_are_public(client, path):
    """Docker healthcheck и CI ходят без токена — эти пути должны быть открыты."""
    r = await client.get(path)
    assert r.status_code == 200
