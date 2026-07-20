"""JWT-валидация retail_users (ADR-0001).

Принципы:
- Только RS256 (асимметричная подпись retail_users).
- Публичный ключ берётся:
  1) ПРЕДПОЧТИТЕЛЬНО — из JWKS retail_users (env RETAIL_USERS_JWKS_URL): ключ
     ищется по `kid` из заголовка JWT и кешируется. Кеш обновляется при промахе
     по `kid` И по истечении часа (у retail_users kid статический — "main", так
     что ротация ключа промах не вызовет; см. _JWKS_TTL_S).
     retail_users генерит пару сам — раздача PEM не нужна.
  2) FALLBACK — PEM из env RETAIL_USERS_JWT_PUBLIC_KEY, иначе из файла
     RETAIL_USERS_JWT_PUBLIC_KEY_PATH (для сред без JWKS).
- Обязательные claims: exp, sub, services.
- claim services должен содержать settings.retail_users_service_code ("fin_plan" —
  через подчёркивание, в отличие от имени сервиса fin-plan).
- 401 — отсутствует/битый/просроченный токен / неизвестный kid;
- 403 — токен валиден, но нет 'fin_plan' в services;
- 500/503 — публичный ключ/JWKS не настроены/недоступны (configuration error).
"""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import httpx
from fastapi import Depends, Header, HTTPException, status
from jose import ExpiredSignatureError, JWTError, jwt

from app.config import get_settings

log = logging.getLogger("auth")


@dataclass
class CurrentUser:
    id: int
    email: str
    services: list[str]
    role: str | None = None


# ── PEM-режим (fallback) ─────────────────────────────────────────────────────
@lru_cache(maxsize=1)
def _load_public_key() -> str:
    """PEM публичного ключа из env/файла (fallback, если JWKS не задан)."""
    settings = get_settings()
    if settings.retail_users_jwt_public_key:
        return settings.retail_users_jwt_public_key.replace("\\n", "\n")

    path = os.environ.get("RETAIL_USERS_JWT_PUBLIC_KEY_PATH", "").strip()
    if path:
        p = Path(path)
        if not p.exists():
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"RETAIL_USERS_JWT_PUBLIC_KEY_PATH does not exist: {path}",
            )
        return p.read_text(encoding="utf-8")

    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Neither RETAIL_USERS_JWKS_URL nor RETAIL_USERS_JWT_PUBLIC_KEY(_PATH) configured",
    )


# ── JWKS-режим (предпочтительный) ────────────────────────────────────────────
_jwks_cache: dict[str | None, dict] = {}

# Кеш живёт час — столько же, сколько кеширует ключи сам retail_users.
# Только промаха по kid недостаточно: если ключ ротируют, СОХРАНИВ прежний kid
# (у retail_users он статический — "main"), промаха не будет никогда, и сервис
# продолжит проверять подпись устаревшим ключом, отвергая все токены с 401 до
# перезапуска. TTL делает такую ротацию самовосстанавливающейся.
_JWKS_TTL_S = 3600.0
# Не долбим retail_users на каждом запросе, если он лежит, а кеш ещё есть.
_JWKS_RETRY_AFTER_FAIL_S = 60.0

_jwks_fetched_at = 0.0   # момент последнего УСПЕШНОГО обновления
_jwks_attempted_at = 0.0  # момент последней попытки (успешной или нет)


def _jwks_is_stale() -> bool:
    return (time.monotonic() - _jwks_fetched_at) > _JWKS_TTL_S


def _fetch_jwks() -> None:
    """Скачать JWKS retail_users и обновить кеш {kid: jwk}.

    Сетевая ошибка при НЕпустом кеше — не критична (используем кеш). Если кеш
    пуст и JWKS недоступен — 503 (явный сигнал, а не «битый токен»).
    """
    global _jwks_fetched_at, _jwks_attempted_at

    _jwks_attempted_at = time.monotonic()
    url = get_settings().retail_users_jwks_url
    try:
        r = httpx.get(url, timeout=5.0)
        r.raise_for_status()
        keys = r.json().get("keys", [])
    except Exception as e:  # noqa: BLE001
        if _jwks_cache:
            log.warning("JWKS refetch failed, using cached keys: %s", e)
            return
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, f"JWKS unavailable: {e}"
        ) from e
    new: dict[str | None, dict] = {k["kid"]: k for k in keys if k.get("kid")}
    if not new and keys:  # один ключ без kid — доступен по None
        new[None] = keys[0]
    _jwks_cache.clear()
    _jwks_cache.update(new)
    _jwks_fetched_at = time.monotonic()


def _refresh_if_stale() -> None:
    """Обновить просроченный кеш, но не чаще, чем раз в минуту при сбоях."""
    if not _jwks_is_stale():
        return
    if _jwks_cache and (time.monotonic() - _jwks_attempted_at) < _JWKS_RETRY_AFTER_FAIL_S:
        return
    _fetch_jwks()


def _jwk_for_kid(kid: str | None) -> dict:
    _refresh_if_stale()
    if kid in _jwks_cache:
        return _jwks_cache[kid]
    _fetch_jwks()  # промах → возможно ротация ключа, обновим кеш
    if kid in _jwks_cache:
        return _jwks_cache[kid]
    if len(_jwks_cache) == 1:  # единственный ключ — используем даже при несовпадении kid
        return next(iter(_jwks_cache.values()))
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"Unknown JWT kid: {kid}")


def reset_public_key_cache() -> None:
    """Утилита для тестов — сбросить кеши PEM и JWKS."""
    global _jwks_fetched_at, _jwks_attempted_at
    _load_public_key.cache_clear()
    _jwks_cache.clear()
    _jwks_fetched_at = 0.0
    _jwks_attempted_at = 0.0


def ensure_auth_config() -> None:
    """Проверка конфигурации для /readyz (без сети): JWKS-URL ИЛИ PEM должны быть заданы."""
    if get_settings().retail_users_jwks_url:
        return
    _load_public_key()  # PEM-режим: бросит 500, если не настроен


def _resolve_key(token: str) -> Any:
    """Вернуть ключ для проверки подписи: JWK по kid (JWKS) или PEM (fallback)."""
    if get_settings().retail_users_jwks_url:
        kid = jwt.get_unverified_header(token).get("kid")
        return _jwk_for_kid(kid)
    return _load_public_key()


def verify_jwt(token: str) -> dict:
    """Распарсить JWT, проверить подпись и срок. Бросает HTTPException."""
    try:
        key = _resolve_key(token)
        payload = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            options={"require": ["exp", "sub", "services"]},
        )
    except ExpiredSignatureError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token expired") from e
    except JWTError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"Invalid token: {e}") from e
    return payload


async def current_user(authorization: str = Header(default="")) -> CurrentUser:
    """FastAPI Depends. 401 / 403 в зависимости от причины отказа."""
    settings = get_settings()
    if not authorization:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authorization header missing")
    if not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Bearer token required")
    token = authorization[7:].strip()
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Empty bearer token")

    payload = verify_jwt(token)

    services_raw = payload.get("services") or []
    if not isinstance(services_raw, list):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Claim 'services' must be a list")
    services = [str(s) for s in services_raw]

    if settings.retail_users_service_code not in services:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"No access: service_code '{settings.retail_users_service_code}'"
            f" not in JWT claim 'services'",
        )

    try:
        user_id = int(payload["sub"])
    except (TypeError, ValueError) as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid 'sub' claim") from e

    return CurrentUser(
        id=user_id,
        email=str(payload.get("email", "")),
        services=services,
        role=payload.get("role"),
    )


# Удобный alias для роутеров: from app.auth import RequiredUser
RequiredUser = Depends(current_user)
