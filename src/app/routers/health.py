"""Health / readiness / version эндпоинты.

/healthz — всегда 200, если процесс жив (liveness, используется Docker HEALTHCHECK).
/readyz  — 200 если БД ping OK + источник JWT-ключа настроен. 503 иначе.
/version — JSON {version, git_sha, build_time}.
"""
from __future__ import annotations

from datetime import UTC, datetime
from os import getenv

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import text

from app.auth import ensure_auth_config
from db.session import get_engine

router = APIRouter()


@router.get("/healthz")
async def healthz() -> dict:
    """Liveness — всегда 200, если процесс жив."""
    return {"status": "ok"}


@router.get("/readyz")
async def readyz() -> dict:
    """Readiness — 200 если БД доступна и JWT-ключ настроен. Иначе 503."""
    checks: dict[str, str] = {}

    try:
        engine = get_engine()
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["db"] = "ok"
    except Exception as e:  # noqa: BLE001
        checks["db"] = f"fail: {type(e).__name__}: {e}"

    # JWT: настроен ли источник публичного ключа (JWKS-URL или PEM) — без сети.
    try:
        ensure_auth_config()
        checks["jwt_key"] = "ok"
    except HTTPException as e:
        checks["jwt_key"] = f"fail: {e.detail}"
    except Exception as e:  # noqa: BLE001
        checks["jwt_key"] = f"fail: {type(e).__name__}: {e}"

    if any(v != "ok" for v in checks.values()):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"status": "not_ready", "checks": checks},
        )
    return {"status": "ready", "checks": checks}


@router.get("/version")
async def version() -> dict:
    """Информация о сборке (SHA коммита виден в проде — требование стандарта)."""
    return {
        "version": "0.1.0",
        "git_sha": getenv("GIT_SHA", "unknown"),
        "build_time": getenv("BUILD_TIME", datetime.now(UTC).isoformat()),
    }
