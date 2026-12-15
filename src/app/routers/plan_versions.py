"""Версии плана из экрана (Э2-2, окно 027) — точки входа.

  POST /planning/versions            — записать версию из экрана «Сохранить» (П.1)
  POST /planning/versions/{id}/approve — согласовать версию (П.2, идемпотентен)

Тонкий адаптер: принять форму → отдать домену (`app.planning.screen_version`) →
перевести доменный исход в HTTP-код. Прикладной логики здесь нет. Коды отказа
симметричны declared-inputs: 422 — дефект содержимого, 409 — stale (`fresh_operands`)
и client_ref_conflict, 404 — версия не найдена. Гард навешан на роутер в `app.main`
(П5); оба эндпоинта требуют `RequiredUser`.
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import CurrentUser, RequiredUser
from app.declared_inputs.models import (
    DeclaredClientRefConflictError,
    DeclaredRejectedError,
    DeclaredStaleBasisError,
)
from app.planning.screen_version import (
    approve_plan_version,
    parse_plan_version_body,
    publish_plan_version,
)
from db.session import get_session

log = logging.getLogger("fin_plan.plan_versions")

router = APIRouter()


class PlanVersionPayload(BaseModel):
    """Тело записи версии из экрана: операнды-ссылки + параметры среза.

    `months`/`locks`/`ost_assign` — параметры СРЕЗА записи (какие месяцы и с какими
    замками фиксировала витрина): это режим расчёта, не плановые числа — итог считает
    сервер от операндов, числа фронта не принимаются.
    """

    model_config = ConfigDict(extra="forbid")

    client_ref: str = Field(
        ..., max_length=64, description="Ключ отправки: идемпотентность повторной записи"
    )
    capture_id: int = Field(..., ge=1, description="Слепок-основа (F18)")
    basis_batch_id: int | None = Field(
        default=None, ge=1, description="Базис версии; NULL — ГФП-фолбэк «План прошлый»"
    )
    parent_batch_id: int | None = Field(
        default=None,
        ge=1,
        description=(
            "Родитель записи (034): версия оси, поверх которой пишем — основа"
            " stale-409; NULL — без stale-защиты оси"
        ),
    )
    declared_batch_ids: list[int] = Field(
        default_factory=list,
        description="Набор входов версии (батчи declared-регистра); может быть пуст",
    )
    months: list[str] = Field(
        ..., description="Окно записи: ISO-даты первых дней месяцев, подряд"
    )
    locks: list[bool] = Field(
        ..., description="Замки месяцев окна (true = открыт), длина = months"
    )
    ost_assign: str | None = Field(
        default=None,
        description="Месяц отнесения остатков (В2), ISO; NULL — остатки не входят",
    )
    plan_identity: str | None = Field(
        default=None,
        max_length=64,
        description="Identity цепочки версий: передана — корректировка, нет — новый план",
    )
    comment: str | None = Field(
        default=None, max_length=500, description="Комментарий версии (селект базиса)"
    )


def _loaded_by(user: CurrentUser) -> str:
    """Автор записи — из токена; клиент задать его не может (принцип III)."""
    return user.email.strip() or f"id:{user.id}"


def _accepted_to_jsonable(result: Any) -> dict[str, Any]:
    return {
        "version_id": result.version_id,
        "load_batch_id": result.load_batch_id,
        "created": result.created,
        "client_ref": result.client_ref,
        "plan_identity": result.plan_identity,
        "status": result.status,
        "row_count": result.row_count,
        "row_count_orders": result.row_count_orders,
        "row_count_output": result.row_count_output,
        "created_at": result.created_at,
        "created_by": result.created_by,
    }


@router.post("/versions", response_model=None, status_code=status.HTTP_200_OK)
async def create_plan_version(
    payload: PlanVersionPayload,
    user: CurrentUser = RequiredUser,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Записать версию плана из экрана: новая версия либо идемпотентный повтор.

    Успех — 200 (создано и повтор одинаковым кодом: ключ отправки одноразовый).
    Итог (План новый/Плановый выпуск) считает СЕРВЕР от операндов — свёртка формул
    ФД §4; строка плана заказов — реальные коды направлений, плана выпуска — «Итого».
    """
    document = payload.model_dump()
    try:
        body = parse_plan_version_body(document)
        result = await publish_plan_version(session, body, loaded_by=_loaded_by(user))
    except DeclaredRejectedError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, exc.message) from exc
    except DeclaredStaleBasisError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "code": "stale_basis",
                "detail": exc.message,
                "fresh_operands": exc.fresh_operands,
            },
        ) from exc
    except DeclaredClientRefConflictError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"code": "client_ref_conflict", "detail": exc.message},
        ) from exc
    return _accepted_to_jsonable(result)


@router.post(
    "/versions/{version_id}/approve", response_model=None, status_code=status.HTTP_200_OK
)
async def approve_version(
    version_id: int,
    user: CurrentUser = RequiredUser,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Согласовать версию (черновик → согласованный); повтор идемпотентен.

    Строки версии не меняются. Вычищенная версия (строки скрыты) согласованию не
    подлежит — 422; несуществующая — 404. Тела у запроса нет: автор действия —
    из токена, клиент задать не может.
    """
    try:
        result = await approve_plan_version(
            session, version_id, approved_by=_loaded_by(user)
        )
    except DeclaredRejectedError as exc:
        message = exc.message
        if "не найдена" in message:
            raise HTTPException(status.HTTP_404_NOT_FOUND, message) from exc
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, message) from exc
    return {
        "version_id": result.version_id,
        "load_batch_id": result.load_batch_id,
        "status": result.status,
        "approved": result.approved,
    }
