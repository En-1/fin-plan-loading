"""Регистр объявленных входов — точки входа (Ш6.1, фича 019).

  POST /declared-inputs/load          — объявить пачку правок (корректировки/переносы)
  GET  /declared-inputs/batches       — список версий
  GET  /declared-inputs/batches/rows  — строки версии постранично
  GET  /declared-inputs/current       — действующие значения полных ключей
  GET  /declared-inputs/audit         — цепочка правок по полному ключу и/или версии

Тонкий адаптер: принять форму → отдать домену (`app.declared_inputs`) → перевести
доменный исход в HTTP-код. Прикладной логики здесь нет.

Коды отказа по содержимому — **422**, как у `/capture/*`: клиент здесь — UI оператора
и будущие потребители расчёта, различие «форма»/«содержимое» несёт структура detail
(FastAPI — форма, строка — содержимое). Гард навешен на роутер в `app.main` (принцип
VI/П5); write дополнительно требует `RequiredUser`.

Пагинация и границы limit — по образцу `/capture`: списки версий 1..50, построчные
чтения 1..1000.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import CurrentUser, RequiredUser
from app.declared_inputs.models import (
    DeclaredClientRefConflictError,
    DeclaredRejectedError,
    DeclaredStaleBasisError,
    parse_declared_body,
)
from app.declared_inputs.queries import (
    audit_to_jsonable,
    batch_to_jsonable,
    fetch_audit,
    fetch_current,
    fetch_rows,
    get_batch,
    list_batches,
    row_to_jsonable,
)
from app.declared_inputs.writer import publish_declared
from db.session import get_session

log = logging.getLogger("fin_plan.declared_inputs")

router = APIRouter()


class DeclaredRowPayload(BaseModel):
    """Строка правки. Масса — строкой с 3 знаками: масштаб — часть контракта мер."""

    model_config = ConfigDict(extra="forbid")

    period: str = Field(..., description="Период выпуска, ISO, первый день месяца")
    request_period: str = Field(
        ..., description="Период получения заявки (вторая ось), ISO, первый день месяца"
    )
    direction_code: str = Field(..., max_length=50)
    analytic_group_code: str = Field(..., max_length=5)
    mass_g: str = Field(
        ...,
        description=(
            "Масса, граммы, 3 знака. Корректировка (period == request_period) —"
            " аддитивная дельта, знак допустим, 0 — отмена; перенос — знаковая"
            " масса (минус = обратный перенос), 0 запрещён"
        ),
    )
    origin: str = Field(..., max_length=10, description="manual | calculated")
    capture_id: int = Field(..., ge=1, description="Слепок витрины факта заявок (целиком)")
    load_batch_id: int = Field(..., ge=1, description="Версия плана-базиса")
    external_ref: str = Field(
        ...,
        max_length=400,
        description=(
            "Ссылка на внешнее согласование (Р-7). Опционально: пустая строка"
            " допустима (031/П.3) — основание не задано"
        ),
    )


class DeclaredLoadPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_ref: str = Field(
        ..., max_length=64, description="Ключ отправки: идемпотентность повторной отправки"
    )
    reverts_batch_id: int | None = Field(
        default=None, ge=1, description="Откат: версия, чья правка возвращается"
    )
    #: 032/П.1: метка формирования — пара (базис, слепок) контекста экрана.
    #: Опциональна (пачки до 032 без метки), только парой; сервер проверяет
    #: существование ссылок (422). Scoped-выдача снимка режет входы по метке.
    basis_batch_id: int | None = Field(
        default=None,
        ge=1,
        description="Базис формирования (выбранный план, load_batch) в момент записи",
    )
    capture_id: int | None = Field(
        default=None,
        ge=1,
        description="Слепок экрана (capture_id snapshot) в момент записи",
    )
    rows: list[DeclaredRowPayload]


def _loaded_by(user: CurrentUser) -> str:
    """Автор правки — из токена; клиент задать его не может (принцип III)."""
    return user.email.strip() or f"id:{user.id}"


def _accepted_to_jsonable(result: Any) -> dict[str, Any]:
    return {
        "batch_id": result.batch_id,
        "created": result.created,
        "client_ref": result.client_ref,
        "row_count": result.row_count,
        "status": "accepted",
        "loaded_at": result.loaded_at,
        "loaded_by": result.loaded_by,
    }


@router.post("/load", response_model=None, status_code=status.HTTP_200_OK)
async def load_declared_inputs(
    payload: DeclaredLoadPayload,
    user: CurrentUser = RequiredUser,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Объявить пачку правок: новая версия регистра либо идемпотентный повтор."""
    document = payload.model_dump()
    try:
        body = parse_declared_body(document)
        result = await publish_declared(session, body, loaded_by=_loaded_by(user))
    except DeclaredRejectedError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, exc.message) from exc
    except DeclaredStaleBasisError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"code": "stale_basis", "detail": exc.message, "fresh_operands": exc.fresh_operands},
        ) from exc
    except DeclaredClientRefConflictError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"code": "client_ref_conflict", "detail": exc.message},
        ) from exc
    return _accepted_to_jsonable(result)


@router.get("/batches", response_model=None)
async def list_declared_batches(
    limit: int = Query(10, ge=1, le=50, description="Сколько версий вернуть"),
    offset: int = Query(0, ge=0, description="Смещение"),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Версии регистра свежими первыми."""
    batches, total = await list_batches(session, limit=limit, offset=offset)
    return {
        "items": [batch_to_jsonable(batch) for batch in batches],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/batches/rows", response_model=None)
async def list_declared_rows(
    batch_id: int = Query(..., ge=1, description="Версия"),
    limit: int = Query(100, ge=1, le=1000, description="Размер страницы"),
    offset: int = Query(0, ge=0, description="Смещение страницы"),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Строки версии в порядке публикации (row_no), с внешней ссылкой согласования."""
    batch = await get_batch(session, batch_id)
    if batch is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"версия {batch_id} не найдена")
    rows, total = await fetch_rows(session, batch_id, limit=limit, offset=offset)
    return {
        "items": [row_to_jsonable(row, external_ref=external_ref) for row, external_ref in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


def _parse_month_query(value: str | None, name: str) -> date | None:
    if value is None:
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, f"{name}: не ISO-дата: {value!r}"
        ) from None
    if parsed.day != 1:
        # Та же месячная сетка, что и write-путь: иначе `period=2026-12-15` молча
        # вернул бы пустой результат вместо указания на опечатку (review, Круг 1, N4).
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"{name}: ожидается первый день месяца, получено {value!r}",
        )
    return parsed


@router.get("/current", response_model=None)
async def list_current_values(
    period: str | None = Query(None, description="Фильтр: период выпуска"),
    request_period: str | None = Query(None, description="Фильтр: период получения заявки"),
    direction_code: str | None = Query(None, max_length=50),
    analytic_group_code: str | None = Query(None, max_length=5),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Действующие значения: последняя правка каждого полного ключа."""
    rows, total = await fetch_current(
        session,
        period=_parse_month_query(period, "period"),
        request_period=_parse_month_query(request_period, "request_period"),
        direction_code=direction_code,
        analytic_group_code=analytic_group_code,
        limit=limit,
        offset=offset,
    )
    return {
        "items": [row_to_jsonable(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/audit", response_model=None)
async def list_declared_audit(
    period: str | None = Query(None),
    request_period: str | None = Query(None),
    direction_code: str | None = Query(None, max_length=50),
    analytic_group_code: str | None = Query(None, max_length=5),
    batch_id: int | None = Query(None, ge=1),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Цепочка правок по полному ключу и/или версии, свежие первыми."""
    items, total = await fetch_audit(
        session,
        period=_parse_month_query(period, "period"),
        request_period=_parse_month_query(request_period, "request_period"),
        direction_code=direction_code,
        analytic_group_code=analytic_group_code,
        batch_id=batch_id,
        limit=limit,
        offset=offset,
    )
    return {
        "items": [audit_to_jsonable(item) for item in items],
        "total": total,
        "limit": limit,
        "offset": offset,
    }
