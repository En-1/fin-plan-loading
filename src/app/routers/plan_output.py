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

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import CurrentUser, RequiredUser
from app.planning.export import build_batches_workbook
from app.planning.models import ParsingError
from app.planning.parser import parse_plan_output
from app.planning.queries import (
    BatchNotFoundError,
    batch_row_to_jsonable,
    batch_summary_to_jsonable,
    count_batch_rows,
    fetch_batch_rows,
    latest_load_batches,
    plan_output_dictionaries,
    validate_batch_ids,
)
from app.planning.reconciliation import (
    ReconciliationNotFoundError,
    ReconciliationRejectedError,
    report_to_jsonable,
    run_reconciliation,
)
from app.planning.template import build_plan_template
from app.planning.writer import LoadRejectedError, write_plan_version
from db.session import get_session

log = logging.getLogger("fin_plan.plan_output")

router = APIRouter()

PlanKindParam = Literal["Годовой", "Оперативный"]

#: Сентинел оперативного плана в `dict_plan_direction.code` — не блок годового шаблона (это ось
#: «без разбивки по направлению», не направление). См. `parser._OPERATIONAL_SENTINEL_DIRECTION`.
_OPERATIONAL_DIRECTION_SENTINEL = "Итого"

_TEMPLATE_FILENAME_SLUGS: dict[str, str] = {"Годовой": "godovoy", "Оперативный": "operativny"}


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


@router.get("/template", status_code=status.HTTP_200_OK)
async def get_plan_output_template(
    plan_kind: PlanKindParam = Query(..., description="Вид плана шаблона"),
    _user: CurrentUser = RequiredUser,
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Пустой `.xlsx`-шаблон для вида плана, построенный из ТЕКУЩИХ активных справочников (F7.2).

    Переиспользует `plan_output_dictionaries()` (тот же набор, что `/dictionaries`) — не заводит
    отдельный SQL-запрос (`research.md` R5). Гарантия: файл, заполненный массой, проходит `/load`
    без отказа по подписи измерения — закреплено round-trip тестом.
    """
    dictionaries = await plan_output_dictionaries(session)
    analytic_groups = [g["name"] for g in dictionaries["analytic_group"] if g["is_active"]]
    directions = [
        d["name"]
        for d in dictionaries["direction"]
        if d["is_active"] and d["code"] != _OPERATIONAL_DIRECTION_SENTINEL
    ]
    content = build_plan_template(plan_kind, directions=directions, analytic_groups=analytic_groups)
    filename = f"shablon-{_TEMPLATE_FILENAME_SLUGS[plan_kind]}.xlsx"
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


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


def _parse_batch_ids(raw: str) -> list[int]:
    """`"1,2,3"` → `[1, 2, 3]`; 1–3 закреплённых `id` версий (F7.1, `research.md` R4)."""
    parts = [p.strip() for p in raw.split(",") if p.strip() != ""]
    if not parts:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "batch_ids не может быть пустым"
        )
    if len(parts) > 3:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "batch_ids допускает не более 3 значений"
        )
    try:
        return [int(p) for p in parts]
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "batch_ids должен быть списком целых чисел через запятую",
        ) from exc


@router.get("/batches", status_code=status.HTTP_200_OK)
async def get_load_batches(
    limit: int = Query(1, ge=1, le=3, description="Сколько последних загрузок вернуть"),
    plan_kind: PlanKindParam | None = Query(None, description="Ограничить видом плана"),
    indicator_code: str | None = Query(None, description="Ограничить показателем"),
    _user: CurrentUser = RequiredUser,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """N последних версий регистра, ПОДХОДЯЩИХ под фильтр (F7.1/F7.2) — резолв в конкретные `id`.

    `plan_kind`/`indicator_code` — опциональные фильтры (F7.2, `contracts/batches-filters-v1.md`):
    `limit` считается СРЕДИ подходящих версий, не среди всех с последующим отбрасыванием
    (FR-008 спеки 007). Дальнейшие вызовы (`/batches/rows`, `/batches/export`) принимают эти `id`
    и ЭТИ ЖЕ фильтры явно, а не повторяют резолв (`research.md` R4 спеки 006).
    """
    batches = await latest_load_batches(
        session, limit, plan_kind=plan_kind, indicator_code=indicator_code
    )
    return {"batches": [batch_summary_to_jsonable(b) for b in batches]}


@router.get("/batches/rows", status_code=status.HTTP_200_OK)
async def get_batch_rows(
    batch_ids: str = Query(..., description="Id версий через запятую, 1–3 значения"),
    limit: int = Query(100, ge=1, le=1000, description="Размер страницы"),
    offset: int = Query(0, ge=0, description="Смещение страницы"),
    plan_kind: PlanKindParam | None = Query(None, description="Ограничить видом плана"),
    indicator_code: str | None = Query(None, description="Ограничить показателем"),
    _user: CurrentUser = RequiredUser,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Плоские строки закреплённых версий, постранично (F7.1) — только чтение.

    `total` — сумма строк, ПОДХОДЯЩИХ под фильтр, среди указанных `batch_ids`, не только текущей
    страницы. `plan_kind`/`indicator_code` — те же фильтры, что резолвили `batch_ids` на
    `/batches` (F7.2, `contracts/batches-filters-v1.md`).
    """
    ids = _parse_batch_ids(batch_ids)
    try:
        await validate_batch_ids(session, ids)
    except BatchNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc

    total = await count_batch_rows(session, ids, plan_kind=plan_kind, indicator_code=indicator_code)
    rows = await fetch_batch_rows(
        session, ids, limit=limit, offset=offset, plan_kind=plan_kind, indicator_code=indicator_code
    )
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [batch_row_to_jsonable(r) for r in rows],
    }


@router.get("/batches/export", status_code=status.HTTP_200_OK)
async def export_batches(
    batch_ids: str = Query(..., description="Id версий через запятую, 1–3 значения"),
    plan_kind: PlanKindParam | None = Query(None, description="Ограничить видом плана"),
    indicator_code: str | None = Query(None, description="Ограничить показателем"),
    _user: CurrentUser = RequiredUser,
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Выгрузить ПОЛНЫЙ набор строк закреплённых версий файлом `.xlsx` (F7.1), без пагинации.

    Тот же набор строк (с теми же `plan_kind`/`indicator_code`), что `/batches/rows` вернул бы
    без `limit`/`offset` — «показано» и «выгружено» не должны расходиться (FR-007/FR-010 спек
    006/007).
    """
    ids = _parse_batch_ids(batch_ids)
    try:
        await validate_batch_ids(session, ids)
    except BatchNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc

    rows = await fetch_batch_rows(session, ids, plan_kind=plan_kind, indicator_code=indicator_code)
    content = build_batches_workbook(rows)
    filename = f"plan-vypuska-{date.today().isoformat()}.xlsx"
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
