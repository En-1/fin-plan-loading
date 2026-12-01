"""fin-plan — точка входа FastAPI.

Запуск: uvicorn app.main:app --host 0.0.0.0 --port 8080
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware

from app.auth import current_user
from app.config import get_settings
from app.routers import (
    auth_proxy,
    capture,
    declared_inputs,
    dictionaries,
    health,
    plan_output,
    plan_versions,
    planning_screen,
)

logger = logging.getLogger("fin_plan.app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    logging.basicConfig(level=settings.log_level.upper())
    app.state.settings = settings
    yield


app = FastAPI(
    title="fin-plan",
    version="0.1.0",
    description="Управление финансовым планом",
    lifespan=lifespan,
)

# Сжатие ответов: SPA-бандл и крупные JSON-списки справочников.
app.add_middleware(GZipMiddleware, minimum_size=512)

API_PREFIX = "/api/v1/fin-plan"

# /healthz, /readyz, /version — без авторизации (Docker healthcheck, CI, Traefik).
app.include_router(health.router, tags=["health"])
# /auth/login — без авторизации по определению; /auth/me и /auth/logout
# защищают себя сами через RequiredUser в сигнатуре хендлера.
app.include_router(auth_proxy.router, prefix=API_PREFIX, tags=["auth"])
# Прикладные роутеры закрываем гардом НА УРОВНЕ РОУТЕРА: забытый RequiredUser
# в сигнатуре нового хендлера не должен молча открывать публичный эндпоинт.
app.include_router(
    dictionaries.router,
    prefix=f"{API_PREFIX}/dictionaries",
    tags=["dictionaries"],
    dependencies=[Depends(current_user)],
)
# Регистр «План выпуска»: единственный путь записи плановых показателей (принцип II).
app.include_router(
    plan_output.router,
    prefix=f"{API_PREFIX}/plan-output",
    tags=["plan-output"],
    dependencies=[Depends(current_user)],
)
# Регистр выборки: приём захвата входных данных ФинПлана (F8.1). Отдельный от планового
# контур — конституция v1.2.0, принцип I требует узнаваемо разделять таблицы и пути
# разных проектов. Гард тоже на роутере: путь записи не должен открыться по забывчивости.
app.include_router(
    capture.router,
    prefix=f"{API_PREFIX}/capture",
    tags=["capture"],
    dependencies=[Depends(current_user)],
)

# Регистр объявленных входов (Ш6.1): редактируемые оператором величины, входящие в
# расчёт (корректировки/переносы). Ручной ввод живёт здесь и только здесь (конституция
# v1.3.0); гард на роутере — путь записи не открывается по забывчивости (П5).
app.include_router(
    declared_inputs.router,
    prefix=f"{API_PREFIX}/declared-inputs",
    tags=["declared-inputs"],
    dependencies=[Depends(current_user)],
)


# Снимок операндов экрана «План выпуска» (Э2-1): агрегирующий read-only GET — факты
# слепка, declared current, базис и годовой одним согласованным ответом (ФД 023 §13).
# Гард на роутере (П5): GET — внутренняя поверхность SPA, наружного контракта нет.
app.include_router(
    planning_screen.router,
    prefix=f"{API_PREFIX}/planning",
    tags=["planning"],
    dependencies=[Depends(current_user)],
)

# Версии плана из экрана (Э2-2, окно 027): запись версии «Сохранить» (П.1) и
# согласование (П.2) — write-путь `app.planning.screen_version`, свёртка сервером
# (`app.planning.formulas`). Гард на роутере (П5/принцип VI): путь записи не
# открывается по забывчивости.
app.include_router(
    plan_versions.router,
    prefix=f"{API_PREFIX}/planning",
    tags=["planning"],
    dependencies=[Depends(current_user)],
)


# --- Web UI (SPA, vite build) -------------------------------------------------
# web/dist собирается стадией `frontend` в Dockerfile и копируется в образ рядом
# с src/ (в контейнере → /app/web/dist). Монтируем ПОСЛЕ API-роутеров, поэтому
# /api/*, /healthz, /readyz, /version, /docs сохраняют приоритет. Если сборки нет
# (чистый dev без npm) — корень редиректит на /docs. SPA на react-router
# (history mode), поэтому есть fallback на index.html для клиентских маршрутов.
_WEB_DIST = Path(__file__).resolve().parents[2] / "web" / "dist"
_WEB_INDEX = _WEB_DIST / "index.html"
_RESERVED_ROOTS = frozenset(
    {"healthz", "readyz", "version", "docs", "redoc", "openapi.json", "favicon.ico"}
)


def _mount_web_ui() -> None:
    """Подключить SPA, если она собрана; иначе — мягкий редирект корня на /docs."""
    if not _WEB_INDEX.is_file():

        @app.get("/", include_in_schema=False)
        async def _root_to_docs() -> RedirectResponse:
            return RedirectResponse(url="/docs")

        return

    assets_dir = _WEB_DIST / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/", include_in_schema=False)
    async def _spa_root() -> FileResponse:
        return FileResponse(_WEB_INDEX)

    @app.get("/{full_path:path}", include_in_schema=False)
    async def _spa_fallback(full_path: str) -> FileResponse:
        # API и служебные пути отдаём как 404 (JSON), остальное — index.html SPA.
        head = full_path.split("/", 1)[0]
        if full_path.startswith(("api/", "assets/")) or head in _RESERVED_ROOTS:
            raise HTTPException(status.HTTP_404_NOT_FOUND)
        return FileResponse(_WEB_INDEX)


_mount_web_ui()
