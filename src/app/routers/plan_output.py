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
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import CurrentUser, RequiredUser
from app.config import get_settings
from app.planning.export import build_batches_workbook
from app.planning.layouts import INDICATOR_CODE
from app.planning.models import ParsingError
from app.planning.parser import parse_plan_output
from app.planning.purge import (
    PlanBatchAlreadyPurgedError,
    PlanBatchNotFoundError,
    PlanPurgeAlreadyRunningError,
    PurgeOutcome,
    execute_purge,
    plan_version_purge,
)
from app.planning.queries import (
    BatchNotFoundError,
    batch_indicators,
    batch_row_to_jsonable,
    batch_summary_to_jsonable,
    capture_exists,
    count_batch_rows,
    fetch_batch_rows,
    latest_load_batches,
    plan_output_dictionaries,
    purged_batches,
    select_measure_columns,
    validate_batch_ids,
)
from app.planning.reconciliation import (
    ReconciliationNotFoundError,
    ReconciliationPurgedError,
    ReconciliationRejectedError,
    report_to_jsonable,
    run_reconciliation,
)
from app.planning.template import build_plan_template
from app.planning.writer import LoadRejectedError, write_plan_version
from db.models import CaptureBatch
from db.session import get_session

log = logging.getLogger("fin_plan.plan_output")

router = APIRouter()

PlanKindParam = Literal["Годовой", "Оперативный"]

#: F9.2: показатель — явный параметр загрузки/шаблона, а не вывод из титульной строки файла.
#: Дефолт «План выпуска» на `/load` — обратная совместимость с вызовами до этой фичи.
#: Локальный справочник `dict_plan_indicator` меняется только миграцией (как `dict_plan_kind`
#: выше) — согласованность со схемой закрыта тестом.
IndicatorParam = Literal["План выпуска", "План остатков", "План оборачиваемости", "План продаж"]

_INDICATOR_FILENAME_SLUGS: dict[str, str] = {
    INDICATOR_CODE: "vypusk",
    "План остатков": "ostatki",
    "План оборачиваемости": "oborachivaemost",
    "План продаж": "prodazhi",
}

#: Сентинел оперативного плана в `dict_plan_direction.code` — не блок годового шаблона (это ось
#: «без разбивки по направлению», не направление). См. `parser._OPERATIONAL_SENTINEL_DIRECTION`.
_OPERATIONAL_DIRECTION_SENTINEL = "Итого"

_TEMPLATE_FILENAME_SLUGS: dict[str, str] = {"Годовой": "godovoy", "Оперативный": "operativny"}


@router.get("/dictionaries", status_code=status.HTTP_200_OK)
async def get_plan_output_dictionaries(
    _user: CurrentUser = RequiredUser,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Плановые справочники для списков формы загрузки и таблицы просмотра (F7; F9.3).

    Только чтение — эти справочники НЕ входят в CRUD-реестр `dictionaries_meta.py` (решение
    оператора F7): `direction`/`plan_kind`/`indicator`/`contract_type` меняются миграцией,
    `analytic_group` — зеркало внешнего источника; правка вручную через UI сломала бы обе гарантии.
    Форма ответа — `queries.plan_output_dictionaries()`: пять справочников `code`/`name`/
    `is_active`, плюс `measure` (единица, аддитивность) и `indicator_measure` (показатель → его
    меры) другой формы (F9.3).
    """
    return await plan_output_dictionaries(session)


@router.get("/template", status_code=status.HTTP_200_OK)
async def get_plan_output_template(
    plan_kind: PlanKindParam = Query(..., description="Вид плана шаблона"),
    indicator: IndicatorParam = Query(
        default=INDICATOR_CODE, description="Показатель шаблона (F9.2)"
    ),
    year: int | None = Query(
        default=None,
        description=(
            "Год предзаполнения периодов плоского шаблона «Плана выпуска» (F11.1); "
            "по умолчанию — текущий календарный год. Не используется для «Плана продаж» и "
            "блочных показателей."
        ),
    ),
    capture_id: int | None = Query(
        default=None,
        description=(
            "Метка батча-основы (F18): идентификатор слепка захвата, из которого файл "
            "формируется — попадает служебной строкой «Батч-основа: N» в первую строку "
            "листа и читается обратно при загрузке. Без параметра строки нет."
        ),
    ),
    _user: CurrentUser = RequiredUser,
    session: AsyncSession = Depends(get_session),
) -> Response:
    """Пустой `.xlsx`-шаблон для (вида плана, показателя), построенный из ТЕКУЩИХ активных
    справочников (F7.2; параметр показателя — F9.2; параметр года — F11.1).

    Переиспользует `plan_output_dictionaries()` (тот же набор, что `/dictionaries`) — не заводит
    отдельный SQL-запрос (`research.md` R5). Гарантия: файл, заполненный по своей раскладке,
    проходит `/load` тем же показателем без отказа по подписи измерения — закреплено round-trip
    тестом на каждый из четырёх показателей.
    """
    dictionaries = await plan_output_dictionaries(session)
    analytic_groups = [g["name"] for g in dictionaries["analytic_group"] if g["is_active"]]
    directions = [
        d["name"]
        for d in dictionaries["direction"]
        if d["is_active"] and d["code"] != _OPERATIONAL_DIRECTION_SENTINEL
    ]
    # 028/П.9(б): строка даты версии «На ДД.ММ.ГГГГ» — от as_of слепка-основы (полный год
    # обязателен: год параметра не должен подменять дату переходящего плана, инцидент 07.12).
    # Слепок не найден — строка не пишется: единственная точка валидации метки — приём /load
    # (канон F18: шаблон существование слепка НЕ проверяет; NULL as_of у слепка — та же ветка).
    as_of: date | None = None
    if capture_id is not None:
        as_of = (
            (
                await session.execute(
                    select(CaptureBatch.as_of).where(CaptureBatch.capture_id == capture_id)
                )
            )
            .scalar_one_or_none()
        )
    try:
        content = build_plan_template(
            plan_kind,
            indicator=indicator,
            directions=directions,
            analytic_groups=analytic_groups,
            year=year,
            capture_id=capture_id,
            as_of=as_of,
        )
    except ParsingError as exc:
        # FR-020 применяется и к шаблону, не только к разбору: «Оперативный» объявлен только для
        # «Плана выпуска» — иначе имя файла лгало бы о показателе, которого лист не несёт.
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    # «План выпуска» — имя файла БЕЗ слага показателя: контракт v1
    # (specs/007-shablony-i-filtry/contracts/template-endpoint-v1.md) фиксирует ровно
    # "shablon-godovoy.xlsx"/"shablon-operativny.xlsx" для уже развёрнутого эндпоинта; менять его
    # молча ради нового параметра — та же ошибка, что и с ОСП в шаблоне (research.md R8). Слаг
    # показателя добавляется только для трёх НОВЫХ значений, у которых прежнего имени не было.
    slug = _TEMPLATE_FILENAME_SLUGS[plan_kind]
    if indicator != INDICATOR_CODE:
        slug = f"{slug}-{_INDICATOR_FILENAME_SLUGS[indicator]}"
    filename = f"shablon-{slug}.xlsx"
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
    file: UploadFile = File(..., description="Excel-файл плана (.xlsx) — раскладка по показателю"),
    year: int = Form(..., ge=2000, le=2100, description="Год планового периода"),
    plan_kind: PlanKindParam = Form(..., description="Вид плана: Годовой или Оперативный"),
    indicator: IndicatorParam = Form(
        default=INDICATOR_CODE, description="Показатель загрузки (F9.2)"
    ),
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

    `indicator` — источник истины для показателя строк (F9.2, дефолт «План выпуска» ради обратной
    совместимости); титульная строка файла, если она есть, только сверяется с ним на разборе
    (`ParsingError` при явном расхождении), не переопределяет его.
    """
    content = await file.read()
    try:
        rows, meta = parse_plan_output(
            content,
            plan_kind=plan_kind,
            year=year,
            source_file=file.filename or "",
            indicator=indicator,
        )
    except ParsingError as exc:
        log.warning(
            "Загрузка плана отклонена: файл=%r, год=%s, вид=%s, показатель=%s, причина=%s",
            file.filename,
            year,
            plan_kind,
            indicator,
            exc,
        )
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    if meta.capture_id is not None and not await capture_exists(session, meta.capture_id):
        # F18: метка ссылается на несуществующий слепок — отказ ДО первой записи, регистр
        # нетронут (образец SC-002 спеки 017). 422, а не 400: файл разобран, непригодна
        # ссылка — конфликт с состоянием БД, тем же кодом, что и битые batch_ids формы.
        log.warning(
            "Загрузка плана отклонена: файл=%r, несуществующий слепок батча-основы %s",
            file.filename,
            meta.capture_id,
        )
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Слепок батча-основы {meta.capture_id} не найден (capture_batch) — загрузка "
            "отклонена целиком",
        )

    try:
        result = await write_plan_version(
            session,
            rows,
            meta,
            loaded_by=_loaded_by(user),
            as_of_override=as_of,
        )
    except LoadRejectedError as exc:
        log.warning(
            "Загрузка плана отклонена: файл=%r, год=%s, вид=%s, показатель=%s, причина=%s",
            file.filename,
            year,
            plan_kind,
            indicator,
            exc,
        )
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    if meta.skipped_preamble:
        # F9.2: «не молча» реализовано через метаданные разбора (парсер без побочных эффектов,
        # research.md R6), а видимость в аудите обеспечивает лог здесь — тем же приёмом, что
        # `write_plan_version` уже применяет к подстановке вида договора по умолчанию.
        log.info(
            "Пропущены строки преамбулы перед первой шапкой блока (файл=%r): %s",
            file.filename,
            meta.skipped_preamble,
        )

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
        # F18: факт применения метки виден оператору в теле, не только в БД — тем же
        # приёмом, что skipped_preamble ниже («не молча»). None = файл метки не нёс.
        "capture_id": result.capture_id,
        "param_year": result.param_year,
        "param_plan_kind": result.param_plan_kind,
        "loaded_at": result.loaded_at,
        "loaded_by": result.loaded_by,
        "source_file": result.source_file,
        # F9.3/REQ-8: то же, что уже уходит в лог выше — оператору эти факты доступны только через
        # тело ответа (лог сервиса недоступен извне, AR-6). `indicator` — уже существующий параметр
        # функции (включая случай дефолта), не новая логика.
        "indicator": indicator,
        "skipped_preamble": list(meta.skipped_preamble),
        "negative_margin_rows": result.negative_margin_rows,
    }


@router.post("/reconcile", status_code=status.HTTP_200_OK)
async def reconcile_plan_output(
    file: UploadFile = File(..., description="Excel-файл плана (.xlsx) — источник сверки"),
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
    except ReconciliationPurgedError as exc:
        # F10: `409`, а не `400` — запрос правильной формы, конфликт с СОСТОЯНИЕМ версии; тот же
        # код, что у повторного удаления. Ветка стоит ВЫШЕ общей: этот тип — подкласс
        # `ReconciliationRejectedError`, и порядок except здесь значим.
        log.warning("Сверка версии %s отклонена: %s", load_batch_id, exc)
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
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
    # F9.3/REQ-7: показатель версии выводится из строк регистра, не хранится (Р9) — один запрос
    # на весь список версий (research.md R3), не N+1.
    indicators = await batch_indicators(session, [b.id for b in batches])
    return {
        "batches": [
            batch_summary_to_jsonable(b, indicators.get(b.id, [])) for b in batches
        ]
    }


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
    # F10: строки очищенных версий не попадают ни в `items`, ни в `total` (условие — в запросе,
    # `queries`), поэтому их отсутствие обязано быть НАЗВАНО. Иначе «версия очищена» неотличимо
    # от «версия была пустой». Отказа нет: в смешанной выборке одна очищенная версия не должна
    # ломать просмотр остальных.
    purged = await purged_batches(session, ids)
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "purged_batch_ids": [batch["id"] for batch in purged],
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

    # F9.3/Р2/Р4: состав колонок мер — из данных, не из имени показателя (research.md R4,
    # contracts/measure-column-selection-rule.md). `indicator_codes` — по ФАКТУ отобранных строк,
    # не по параметру фильтра: смешанная выборка без фильтра тоже обязана получить все четыре меры.
    dictionaries = await plan_output_dictionaries(session)
    row_indicator_codes = sorted({r["indicator_code"] for r in rows})
    measure_columns = select_measure_columns(
        dictionaries["measure"], dictionaries["indicator_measure"], row_indicator_codes
    )
    # Один показатель, ЗНАКОМЫЙ слагу имени файла (тот же guard, что и ниже) → её берём для имени
    # ЛИСТА тоже (найдено `/speckit-review`, S2): без этой проверки строка из данных попала бы в
    # `sheet.title` напрямую, а openpyxl кидает `ValueError` на `\/?*[]` и >31 символе — 500 вместо
    # отказа. Показатель НЕ в карте (гипотетический пятый) → нейтральное «Планы», не падение.
    single_known_indicator = (
        row_indicator_codes[0]
        if len(row_indicator_codes) == 1 and row_indicator_codes[0] in _INDICATOR_FILENAME_SLUGS
        else None
    )
    # Имя ЛИСТА — по содержимому (найдено `/speckit-verify`, З-2): до этой правки лист ЛЮБОГО
    # показателя назывался «План выпуска» — та же ложь, что FR-012 уже устранил для имени файла,
    # только внутри самого файла.
    sheet_title = single_known_indicator or "Планы"
    # F10: если в выборке есть очищенная версия, книга получает лист «Очищенные версии». Без него
    # файл выглядел бы полной выгрузкой запрошенных версий, хотя часть данных в него не попала.
    content = build_batches_workbook(
        rows,
        measure_columns=measure_columns,
        sheet_title=sheet_title,
        purged_batches=await purged_batches(session, ids),
    )

    # Имя файла — по содержимому (Р7, research.md R6): один показатель среди отобранных строк →
    # его слаг (тот же список, что уже использует `/template`); иначе — нейтральное имя. Замена
    # прежнего хардкода "plan-vypuska-..." (лгал о содержимом для любого другого показателя).
    if single_known_indicator is not None:
        slug = _INDICATOR_FILENAME_SLUGS[single_known_indicator]
        filename = f"plan-{slug}-{date.today().isoformat()}.xlsx"
    else:
        filename = f"plan-{date.today().isoformat()}.xlsx"
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _purge_outcome_to_jsonable(outcome: PurgeOutcome) -> dict:
    """Отчёт прогона удаления. Пять чисел последствия — обязательны в ОБОИХ режимах.

    `batch` отдаётся целиком (а не только идентификатором): у оператора, который смотрит на
    ответ, должно быть под рукой то, по чему он опознаёт версию — файл, год, вид плана. Копии в
    журнале удалений при этом НЕТ: версия жива, и `JOIN` даёт эти поля всегда (data-model §2).
    """
    impact = outcome.impact
    batch = outcome.batch
    return {
        "purge_id": outcome.purge_id,
        "load_batch_id": outcome.load_batch_id,
        "mode": outcome.mode,
        "requested_by": outcome.requested_by,
        "started_at": outcome.started_at.isoformat(),
        "finished_at": outcome.finished_at.isoformat() if outcome.finished_at else None,
        "chunk_rows": outcome.chunk_rows,
        "resumed": outcome.resumed,
        "impact": {
            "rows_total": impact.rows_total,
            "rows_in_current_plan": impact.rows_in_current_plan,
            "tuples_reverting": impact.tuples_reverting,
            "tuples_disappearing": impact.tuples_disappearing,
            # Отдаётся ЯВНО, а не оставляется на вычитание получателю: именно по этому числу
            # оператор отличает «убираю мусор» от «меняю действующий план».
            "rows_shadowed": impact.rows_shadowed,
        },
        "rows_deleted": outcome.rows_deleted,
        "batch": {
            "source_file": batch.source_file,
            "param_year": batch.param_year,
            "param_plan_kind": batch.param_plan_kind,
            "as_of": batch.as_of.isoformat() if batch.as_of else None,
            # Объявленное при загрузке число строк, НЕ счётчик текущих: у очищенной версии здесь
            # по-прежнему 420, и это не рассинхрон, а два разных факта.
            "row_count": batch.row_count,
            "loaded_at": batch.loaded_at.isoformat(),
            "loaded_by": batch.loaded_by,
            "rows_purged_at": (
                batch.rows_purged_at.isoformat() if batch.rows_purged_at else None
            ),
        },
    }


@router.delete("/batches/{load_batch_id}", status_code=status.HTTP_200_OK)
async def delete_plan_version(
    load_batch_id: int,
    confirm: bool = Query(
        False, description="true — удалять строки; иначе сухой прогон, ничего не удаляется"
    ),
    chunk_rows: int | None = Query(None, ge=1, description="Размер порции удаления строк"),
    resume: bool = Query(
        False,
        description="true — дочистить версию, прогон по которой был прерван (отметка стоит, "
        "строки остались). Без флага такая версия даёт 409",
    ),
    user: CurrentUser = RequiredUser,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Удалить строки ОДНОЙ версии регистра. **Без `confirm=true` — сухой прогон** (F10).

    Сухой прогон отвечает не «сколько строк в версии», а «что изменится у потребителя»: сколько
    строк версии выигрывают правило «текущий план», сколько кортежей вернётся к более старой
    версии, сколько исчезнет совсем и сколько строк удаляется незаметно (их уже перекрыла более
    новая загрузка). Без этих чисел «удалить версию» и «изменить действующий план» неотличимы в
    момент решения — а это разные по последствиям действия.

    `confirm` по умолчанию **ложь**, и это не косметика: клиент, не знающий про параметр, обязан
    получить предпросмотр. Утвердительная форма для опасного действия означает, что урезанный
    или искажённый запрос может стать только безопаснее.

    **Удаление по фильтру не поддерживается вовсе**: ни маски имени файла, ни диапазона дат, ни
    списка версий. У необратимой операции не может быть широкого действия по умолчанию —
    идентификатор обязателен, и `confirm=true` служит вторым независимым сигналом: опечатка в
    идентификаторе даёт валидный запрос на НЕ ТУ версию.

    Метаданные версии сохраняются всегда (принцип III): запись журнала загрузок остаётся со всеми
    полями и получает отметку момента очистки. Кортежи удалённой версии автоматически
    возвращаются к предыдущей версии или исчезают из плана — запрос потребителя при этом НЕ
    меняется, поэтому и выбрано удаление строк, а не флаг деактивации версии.

    `404` — версии нет (в журнал удалений ничего не пишется: прогона не было).

    `409` — два разных состояния, и различать их важно: строки версии уже удалены (отметка стоит,
    строк ноль) — отказ окончательный; либо отметка стоит, а строки остались — прогон идёт либо
    был прерван. Второе лечится `resume=true`: тогда версия дочищается и помечается в отчёте
    признаком `resumed`. Флаг обязателен именно потому, что «идёт» и «прервано» сервис различить не
    может, и трактовать вызов как дочистку по умолчанию значило бы позволить второму прогону делить
    строки с первым.

    `422` — `chunk_rows` меньше 1 или больше настройки сервиса. Граница проверяется в ОБОИХ
    режимах, хотя на сухой прогон размер порции не влияет: ранний отказ единой формы лучше, чем
    запрос, который в одном режиме принимается, а в другом нет.
    """
    settings = get_settings()
    if chunk_rows is not None and chunk_rows > settings.plan_purge_chunk_rows:
        # Верхняя граница порции — не формальность (S3 ревью). Без неё клиент передаёт
        # `chunk_rows=1000000` и получает удаление ОДНОЙ транзакцией, то есть ровно то, ради
        # предотвращения чего порционность существует: порог эскалации блокировок MS SQL (~5000 на
        # объект) и раздувание журнала ОБЩЕЙ платформенной БД. Настройка задаёт максимум, а не
        # «значение по умолчанию, которое можно перебить»: ниже брать можно (диагностика, тесты),
        # выше — нельзя.
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"chunk_rows не может превышать {settings.plan_purge_chunk_rows}: "
            "большая порция снимает защиту от эскалации блокировок",
        )
    try:
        target = await plan_version_purge(
            session,
            load_batch_id,
            chunk_rows=chunk_rows if chunk_rows is not None else settings.plan_purge_chunk_rows,
            resume=resume,
        )
    except PlanBatchNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except (PlanBatchAlreadyPurgedError, PlanPurgeAlreadyRunningError) as exc:
        # Оба — конфликт с состоянием версии, а не вопрос прав и не «запрос не той формы».
        log.warning("Удаление версии плана %s отклонено: %s", load_batch_id, exc)
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    try:
        outcome = await execute_purge(
            session, target, confirm=confirm, requested_by=_loaded_by(user)
        )
    except PlanPurgeAlreadyRunningError as exc:
        # Тот же `409`, что у повторного удаления: конфликт с состоянием версии, а не вопрос прав.
        log.warning("Удаление версии плана %s отклонено: %s", load_batch_id, exc)
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    log.info(
        "Прогон удаления версии плана %s: режим=%s, строк=%s, в текущем плане=%s, вернётся=%s, "
        "исчезнет=%s, незаметно=%s, удалено=%s, дочистка=%s",
        outcome.load_batch_id,
        outcome.mode,
        outcome.impact.rows_total,
        outcome.impact.rows_in_current_plan,
        outcome.impact.tuples_reverting,
        outcome.impact.tuples_disappearing,
        outcome.impact.rows_shadowed,
        outcome.rows_deleted,
        outcome.resumed,
    )
    return _purge_outcome_to_jsonable(outcome)
