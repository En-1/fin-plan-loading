"""Прокси-логин → retail_users. Позволяет фронтенду не знать URL identity-сервиса.

POST /api/v1/fin-plan/auth/login  → retail_users POST /auth/login

Выход из сессии выполняется на клиенте (удаление токена) — сервис не хранит
сессий, JWT самодостаточен и живёт до exp. Эндпоинт /auth/logout существует
для единообразия и аудита клиентского выхода.
"""
from __future__ import annotations

import httpx
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, EmailStr

from app.auth import CurrentUser, RequiredUser
from app.config import get_settings

router = APIRouter()


class LoginIn(BaseModel):
    email: EmailStr
    password: str


@router.post("/auth/login")
async def login_proxy(body: LoginIn) -> dict:
    settings = get_settings()
    if not settings.retail_users_base_url:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "RETAIL_USERS_BASE_URL не настроен — обратитесь к администратору",
        )
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.post(
                f"{settings.retail_users_base_url.rstrip('/')}/auth/login",
                json={"email": body.email, "password": body.password},
            )
    except httpx.RequestError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"retail_users недоступен: {exc}",
        ) from exc

    if r.status_code == 401:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Неверный email или пароль")
    if r.status_code == 403:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Аккаунт отключён")
    if not r.is_success:
        raise HTTPException(r.status_code, r.text)
    return r.json()


@router.get("/auth/me")
async def me(user: CurrentUser = RequiredUser) -> dict:
    """Текущий пользователь по предъявленному токену (проверка сессии в UI)."""
    return {
        "id": user.id,
        "email": user.email,
        "role": user.role,
        "services": user.services,
    }


@router.post("/auth/logout")
async def logout(user: CurrentUser = RequiredUser) -> dict:
    """Выход из сессии.

    JWT stateless — отзыв делает identity-сервис, поэтому здесь только
    подтверждение: клиент обязан удалить токен из своего хранилища.
    """
    return {"status": "logged_out", "user_id": user.id}
