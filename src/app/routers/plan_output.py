"""Регистр «План выпуска» — точка входа загрузки (F4).

  POST /plan-output/load — загрузить утверждённый Excel-план новой версией регистра.

Тонкий адаптер: принять форму → разобрать файл (F3) → записать версию (`planning.writer`) →
перевести доменный отказ в HTTP-код. Прикладной логики здесь нет.

Гард навешен НА РОУТЕР в `app.main` (принцип VI): забытый `RequiredUser` в сигнатуре нового
хендлера не должен молча открыть путь записи наружу.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import CurrentUser, RequiredUser
from app.planning.models import ParsingError
from app.planning.parser import parse_plan_output
from app.planning.queries import plan_output_dictionaries
from app.planning.reconciliation import (
    ReconciliationNotFoundError,
    ReconciliationRejectedError,
    report_to_jsonable,
    run_reconciliation,
)
from app.planning.writer import LoadRejectedError, write_plan_version
from db.session import get_session

log = logging.getLogger("fin_plan.plan_output")

router = APIRouter()

PlanKindParam = Literal["Годовой", "Оперативный"]


@router.get("/dictionaries", status_code=status.HTTP_200_OK)
async def get_plan_output_dictionaries(
    _user: CurrentUser = RequiredUser,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Плановые справочники (`code`/`name`/`is_active`) для списков формы загрузки (F7).

    Только чтение — эти справочники НЕ входят в CRUD-реестр `dictionaries_meta.py` (решение
    оператора F7): `direction`/`plan_kind`/`indicator` меняются миграцией, `analytic_group` —
    зеркало внешнего источника; правка вручную через UI сломала бы обе гарантии.
    """
    return await plan_output_dictionaries(session)


def _loaded_by(user: CurrentUser) -> str:
    """Автор загрузки — из токена, клиент задать его не может (принцип III: аудируемость)."""
    return user.email.strip() or f"id:{user.id}"


@router.post("/load", status_code=status.HTTP_201_CREATED)
async def load_plan_output(
    file: UploadFile = File(..., description="Excel-файл плана выпуска (.xlsx)"),
    year: int = Form(..., ge=2000, le=2100, description="Год планового периода"),
    plan_kind: PlanKindParam = Form(..., description="Вид плана: Годовой или Оперативный"),
    as_of: date | None = Form(
        default=None, description="Дата версии плана; перекрывает «На ДД.ММ» из файла"
    ),
    user: CurrentUser = RequiredUser,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Загрузить план новой версией регистра.

    Успех — 201 и сводка версии. Отказ по содержимому файла — 400 с причиной; регистр при этом
    не меняется (транзакция «всё или ничего», принцип III). 422 остаётся за проверкой формы
    запроса самим FastAPI — так клиент отличает «запрос не той формы» от «файл не принят».
    """
    content = await file.read()
    try:
        rows, meta = parse_plan_output(
            content,
            plan_kind=plan_kind,
            year=year,
            source_file=file.filename or "",
        )
        result = await write_plan_version(
            session,
            rows,
            meta,
            loaded_by=_loaded_by(user),
            as_of_override=as_of,
        )
    except (ParsingError, LoadRejectedError) as exc:
        log.warning(
            "Загрузка плана отклонена: файл=%r, год=%s, вид=%s, причина=%s",
            file.filename,
            year,
            plan_kind,
            exc,
        )
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    log.info(
        "Загружена версия плана %s: строк=%s, файл=%r, автор=%s",
        result.load_batch_id,
        result.row_count,
        result.source_file,
        result.loaded_by,
    )
    return {
        "load_batch_id": result.load_batch_id,
        "row_count": result.row_count,
        "as_of": result.as_of,
        "param_year": result.param_year,
        "param_plan_kind": result.param_plan_kind,
        "loaded_at": result.loaded_at,
        "loaded_by": result.loaded_by,
        "source_file": result.source_file,
    }


@router.post("/reconcile", status_code=status.HTTP_200_OK)
async def reconcile_plan_output(
    file: UploadFile = File(..., description="Excel-файл плана выпуска (.xlsx) — источник сверки"),
    load_batch_id: int = Form(..., description="Идентификатор проверяемой версии загрузки"),
    _user: CurrentUser = RequiredUser,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Сверить источник с ТЕКУЩЕЙ версией регистра — только чтение (F5, принцип IV).

    Год и вид плана для разбора файла берутся ИЗ ЗАПИСИ ЖУРНАЛА `load_batch_id`, а не из формы
    (Clarifications specs/004-sverka-s-istochnikom/spec.md) — устраняет класс ошибок «файл сверяется
    не с тем годом/видом плана». Успех — всегда `200`, независимо от того, найдены расхождения или
    нет (расхождение — часть штатного отчёта, принцип IV: не тихий успех). `404` — версия не найдена;
    `400` — файл не принят (та же причина, что отклонила бы загрузку, либо несопоставленная метка
    измерения); регистр/журнал сверка не изменяет ни в одном из случаев.
    """
    content = await file.read()
    try:
        report = await run_reconciliation(
            session, load_batch_id=load_batch_id, file_bytes=content
        )
    except ReconciliationNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except (ParsingError, ReconciliationRejectedError) as exc:
        log.warning(
            "Сверка плана отклонена: файл=%r, load_batch_id=%s, причина=%s",
            file.filename,
            load_batch_id,
            exc,
        )
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    log.info(
        "Сверка плана выполнена: load_batch_id=%s, статус=%s, расхождений=%s",
        report.load_batch_id,
        report.status,
        len(report.row_discrepancies),
    )
    return report_to_jsonable(report)
