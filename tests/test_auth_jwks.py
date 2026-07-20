"""JWKS-режим: поиск ключа по kid, кеш, TTL и поведение при сбое retail_users."""
from __future__ import annotations

import pytest
from fastapi import HTTPException
from jose import jwt

from app import auth
from tests.conftest import PRIVATE_PEM, PUBLIC_PEM, make_token

JWKS_URL = "https://retail-users.srv-services.darlok.ru/.well-known/jwks.json"
PROTECTED = "/api/v1/fin-plan/dictionaries/meta"


def _jwk(kid: str = "main") -> dict:
    """JWK из тестового публичного ключа — как его отдаёт retail_users."""
    from jose import jwk as jose_jwk

    data = jose_jwk.construct(PUBLIC_PEM, algorithm="RS256").to_dict()
    # to_dict отдаёт bytes; приводим к str, как в реальном JSON-ответе.
    out = {k: (v.decode() if isinstance(v, bytes) else v) for k, v in data.items()}
    out.update({"kid": kid, "use": "sig", "alg": "RS256"})
    return out


@pytest.fixture
def jwks_mode(monkeypatch):
    """Переключить проверку на JWKS вместо локального PEM."""
    monkeypatch.setenv("RETAIL_USERS_JWKS_URL", JWKS_URL)
    monkeypatch.setenv("RETAIL_USERS_JWT_PUBLIC_KEY", "")
    auth.reset_public_key_cache()
    from app.config import reset_settings_cache

    reset_settings_cache()
    yield
    auth.reset_public_key_cache()
    reset_settings_cache()


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


def test_key_is_resolved_by_kid(jwks_mode, monkeypatch):
    calls = {"n": 0}

    def fake_get(url, timeout=None):
        calls["n"] += 1
        return _FakeResponse({"keys": [_jwk("main")]})

    monkeypatch.setattr(auth.httpx, "get", fake_get)

    assert auth._jwk_for_kid("main")["kid"] == "main"
    assert calls["n"] == 1


def test_cache_prevents_repeated_fetches(jwks_mode, monkeypatch):
    calls = {"n": 0}

    def fake_get(url, timeout=None):
        calls["n"] += 1
        return _FakeResponse({"keys": [_jwk("main")]})

    monkeypatch.setattr(auth.httpx, "get", fake_get)

    for _ in range(5):
        auth._jwk_for_kid("main")
    assert calls["n"] == 1, "кеш обязан гасить повторные обращения к retail_users"


def test_stale_cache_is_refreshed_after_ttl(jwks_mode, monkeypatch):
    """Ключ ротировали, СОХРАНИВ kid — промаха не будет, спасает только TTL."""
    served = {"n": "old-modulus"}
    calls = {"n": 0}

    def fake_get(url, timeout=None):
        calls["n"] += 1
        key = _jwk("main")
        key["n"] = served["n"]
        return _FakeResponse({"keys": [key]})

    monkeypatch.setattr(auth.httpx, "get", fake_get)

    assert auth._jwk_for_kid("main")["n"] == "old-modulus"
    assert calls["n"] == 1

    # Ротация с тем же kid.
    served["n"] = "new-modulus"

    # Пока TTL не истёк — берём из кеша, старый ключ.
    assert auth._jwk_for_kid("main")["n"] == "old-modulus"
    assert calls["n"] == 1

    # Отматываем время за границу TTL.
    monkeypatch.setattr(
        auth.time, "monotonic", lambda: auth._jwks_fetched_at + auth._JWKS_TTL_S + 1
    )
    assert auth._jwk_for_kid("main")["n"] == "new-modulus"
    assert calls["n"] == 2, "по истечении TTL кеш обязан обновиться"


def test_unknown_kid_with_several_keys_is_401(jwks_mode, monkeypatch):
    monkeypatch.setattr(
        auth.httpx,
        "get",
        lambda url, timeout=None: _FakeResponse({"keys": [_jwk("a"), _jwk("b")]}),
    )
    with pytest.raises(HTTPException) as e:
        auth._jwk_for_kid("нет-такого")
    assert e.value.status_code == 401


def test_unavailable_jwks_with_empty_cache_is_503(jwks_mode, monkeypatch):
    """Пустой кеш + недоступный retail_users — это 503, а не «битый токен»."""

    def boom(url, timeout=None):
        raise auth.httpx.ConnectError("connection refused")

    monkeypatch.setattr(auth.httpx, "get", boom)
    with pytest.raises(HTTPException) as e:
        auth._jwk_for_kid("main")
    assert e.value.status_code == 503


def test_unavailable_jwks_falls_back_to_cache(jwks_mode, monkeypatch):
    """Если retail_users лёг, а кеш есть — сервис продолжает работать."""
    monkeypatch.setattr(
        auth.httpx,
        "get",
        lambda url, timeout=None: _FakeResponse({"keys": [_jwk("main")]}),
    )
    assert auth._jwk_for_kid("main")["kid"] == "main"

    def boom(url, timeout=None):
        raise auth.httpx.ConnectError("connection refused")

    monkeypatch.setattr(auth.httpx, "get", boom)
    monkeypatch.setattr(
        auth.time, "monotonic", lambda: auth._jwks_fetched_at + auth._JWKS_TTL_S + 1
    )
    assert auth._jwk_for_kid("main")["kid"] == "main", "должен отдаться кеш"


async def test_request_passes_in_jwks_mode(client, jwks_mode, monkeypatch):
    """Сквозная проверка: токен, подписанный ключом из JWKS, пропускается."""
    monkeypatch.setattr(
        auth.httpx,
        "get",
        lambda url, timeout=None: _FakeResponse({"keys": [_jwk("main")]}),
    )
    token = jwt.encode(
        {
            "sub": "7",
            "email": "user@karatov.co",
            "services": ["fin_plan"],
            "exp": jwt.get_unverified_claims(make_token())["exp"],
        },
        PRIVATE_PEM,
        algorithm="RS256",
        headers={"kid": "main"},
    )
    r = await client.get(PROTECTED, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
