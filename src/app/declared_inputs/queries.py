"""Чтение регистра объявленных входов: действующие значения, версии, строки, аудит.

Модуль знает про SQLAlchemy, но НЕ про FastAPI (веб-адаптер — роутер).

`current_value` — ЕДИНСТВЕННЫЙ источник «действующего значения» полного ключа: его
использует и write-путь (старое значение аудита), и read-API (`current`). Аудит и
чтение не могут разойтись по построению — тот же паттерн, что разделение отбора и
исполнения в ретенции захвата.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import Row, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import DeclaredInputAudit, DeclaredInputBatch, DeclaredInputRow

FullKey = tuple[date, date, str, str]


async def current_value(
    session: AsyncSession, full_key: FullKey
) -> Decimal | None:
    """Действующий АБСОЛЮТ полного ключа: строка с max(batch_id) (строки append-only,
    batch_id монотонен; дублей ключа в версии нет — тай-брейка не требуется).

    None — правок ключа не было вовсе (NULL ≠ 0: ноль — согласованный «пустой остаток»).
    """
    period, request_period, direction_code, analytic_group_code = full_key
    result = await session.execute(
        select(func.max(DeclaredInputRow.batch_id)).where(
            DeclaredInputRow.period == period,
            DeclaredInputRow.request_period == request_period,
            DeclaredInputRow.direction_code == direction_code,
            DeclaredInputRow.analytic_group_code == analytic_group_code,
        )
    )
    batch_id = result.scalar_one_or_none()
    if batch_id is None:
        return None
    mass = await session.execute(
        select(DeclaredInputRow.mass_g).where(
            DeclaredInputRow.batch_id == batch_id,
            DeclaredInputRow.period == period,
            DeclaredInputRow.request_period == request_period,
            DeclaredInputRow.direction_code == direction_code,
            DeclaredInputRow.analytic_group_code == analytic_group_code,
        )
    )
    return mass.scalar_one()


async def find_batch_by_client_ref(
    session: AsyncSession, client_ref: str
) -> DeclaredInputBatch | None:
    result = await session.execute(
        select(DeclaredInputBatch).where(DeclaredInputBatch.client_ref == client_ref)
    )
    return result.scalar_one_or_none()


async def get_batch(session: AsyncSession, batch_id: int) -> DeclaredInputBatch | None:
    result = await session.execute(
        select(DeclaredInputBatch).where(DeclaredInputBatch.id == batch_id)
    )
    return result.scalar_one_or_none()


def batch_to_jsonable(batch: DeclaredInputBatch) -> dict[str, Any]:
    return {
        "batch_id": batch.id,
        "client_ref": batch.client_ref,
        "row_count": batch.row_count,
        "status": batch.status,
        "loaded_at": batch.loaded_at.isoformat(),
        "loaded_by": batch.loaded_by,
        # 032/П.1: метка формирования (аудит видит контекст пачки; NULL — пачки
        # до 032, 032/П.5: только аудит, в scoped-выдаче их нет).
        "basis_batch_id": batch.basis_batch_id,
        "capture_id": batch.capture_id,
    }


async def list_batches(
    session: AsyncSession, *, limit: int = 10, offset: int = 0
) -> tuple[Sequence[DeclaredInputBatch], int]:
    """Версии свежими первыми + общее число (для пагинации)."""
    total = await session.scalar(select(func.count()).select_from(DeclaredInputBatch))
    result = await session.execute(
        select(DeclaredInputBatch)
        .order_by(DeclaredInputBatch.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return result.scalars().all(), total or 0


def row_to_jsonable(row: DeclaredInputRow, external_ref: str | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "period": row.period.isoformat(),
        "request_period": row.request_period.isoformat(),
        "direction_code": row.direction_code,
        "analytic_group_code": row.analytic_group_code,
        "mass_g": str(row.mass_g),
        "origin": row.origin,
        "capture_id": row.capture_id,
        "load_batch_id": row.load_batch_id,
        "batch_id": row.batch_id,
        "row_no": row.row_no,
    }
    if external_ref is not None:
        payload["external_ref"] = external_ref
    return payload


def audit_to_jsonable(audit: DeclaredInputAudit) -> dict[str, Any]:
    return {
        "batch_id": audit.batch_id,
        "period": audit.period.isoformat(),
        "request_period": audit.request_period.isoformat(),
        "direction_code": audit.direction_code,
        "analytic_group_code": audit.analytic_group_code,
        "old_mass_g": None if audit.old_mass_g is None else str(audit.old_mass_g),
        "new_mass_g": str(audit.new_mass_g),
        "external_ref": audit.external_ref,
        "reverts_batch_id": audit.reverts_batch_id,
        "loaded_at": audit.loaded_at.isoformat(),
        "loaded_by": audit.loaded_by,
    }


async def fetch_rows(
    session: AsyncSession, batch_id: int, *, limit: int = 100, offset: int = 0
) -> tuple[Sequence[Row[tuple[DeclaredInputRow, str | None]]], int]:
    """Строки версии по порядку публикации + external_ref из аудита (экрану Э2 хватает
    одного запроса) + общее число."""
    total = await session.scalar(
        select(func.count()).select_from(DeclaredInputRow).where(
            DeclaredInputRow.batch_id == batch_id
        )
    )
    result = await session.execute(
        select(DeclaredInputRow, DeclaredInputAudit.external_ref)
        .outerjoin(
            DeclaredInputAudit,
            (DeclaredInputAudit.batch_id == DeclaredInputRow.batch_id)
            & (DeclaredInputAudit.period == DeclaredInputRow.period)
            & (DeclaredInputAudit.request_period == DeclaredInputRow.request_period)
            & (DeclaredInputAudit.direction_code == DeclaredInputRow.direction_code)
            & (DeclaredInputAudit.analytic_group_code == DeclaredInputRow.analytic_group_code),
        )
        .where(DeclaredInputRow.batch_id == batch_id)
        .order_by(DeclaredInputRow.row_no)
        .limit(limit)
        .offset(offset)
    )
    return result.all(), total or 0


async def fetch_current(
    session: AsyncSession,
    *,
    period: date | None = None,
    request_period: date | None = None,
    direction_code: str | None = None,
    analytic_group_code: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> tuple[Sequence[DeclaredInputRow], int]:
    """Действующие значения: последняя строка каждого полного ключа.

    «Последняя» = max(batch_id) по ключу — то же правило, что `current_value`, одним
    запросом (коррелированный подзапрос); без второго прохода, чтобы страница и total
    жили одним снимком.
    """
    subq = (
        select(
            DeclaredInputRow.period.label("period"),
            DeclaredInputRow.request_period.label("request_period"),
            DeclaredInputRow.direction_code.label("direction_code"),
            DeclaredInputRow.analytic_group_code.label("analytic_group_code"),
            func.max(DeclaredInputRow.batch_id).label("max_batch"),
        )
        .group_by(
            DeclaredInputRow.period,
            DeclaredInputRow.request_period,
            DeclaredInputRow.direction_code,
            DeclaredInputRow.analytic_group_code,
        )
        .subquery()
    )
    join_condition = (
        (DeclaredInputRow.batch_id == subq.c.max_batch)
        & (DeclaredInputRow.period == subq.c.period)
        & (DeclaredInputRow.request_period == subq.c.request_period)
        & (DeclaredInputRow.direction_code == subq.c.direction_code)
        & (DeclaredInputRow.analytic_group_code == subq.c.analytic_group_code)
    )
    filters = []
    if period is not None:
        filters.append(DeclaredInputRow.period == period)
    if request_period is not None:
        filters.append(DeclaredInputRow.request_period == request_period)
    if direction_code is not None:
        filters.append(DeclaredInputRow.direction_code == direction_code)
    if analytic_group_code is not None:
        filters.append(DeclaredInputRow.analytic_group_code == analytic_group_code)

    total = await session.scalar(
        select(func.count())
        .select_from(DeclaredInputRow)
        .join(subq, join_condition)
        .where(*filters)
    )
    result = await session.execute(
        select(DeclaredInputRow)
        .join(subq, join_condition)
        .where(*filters)
        .order_by(
            DeclaredInputRow.period,
            DeclaredInputRow.request_period,
            DeclaredInputRow.direction_code,
            DeclaredInputRow.analytic_group_code,
        )
        .limit(limit)
        .offset(offset)
    )
    return result.scalars().all(), total or 0


async def fetch_audit(
    session: AsyncSession,
    *,
    period: date | None = None,
    request_period: date | None = None,
    direction_code: str | None = None,
    analytic_group_code: str | None = None,
    batch_id: int | None = None,
    limit: int = 100,
    offset: int = 0,
) -> tuple[Sequence[DeclaredInputAudit], int]:
    """Цепочка правок: фильтры по полному ключу и/или версии; свежие первыми."""
    filters = []
    if period is not None:
        filters.append(DeclaredInputAudit.period == period)
    if request_period is not None:
        filters.append(DeclaredInputAudit.request_period == request_period)
    if direction_code is not None:
        filters.append(DeclaredInputAudit.direction_code == direction_code)
    if analytic_group_code is not None:
        filters.append(DeclaredInputAudit.analytic_group_code == analytic_group_code)
    if batch_id is not None:
        filters.append(DeclaredInputAudit.batch_id == batch_id)

    total = await session.scalar(
        select(func.count()).select_from(DeclaredInputAudit).where(*filters)
    )
    result = await session.execute(
        select(DeclaredInputAudit)
        .where(*filters)
        .order_by(DeclaredInputAudit.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return result.scalars().all(), total or 0
