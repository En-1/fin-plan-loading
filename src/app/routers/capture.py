"""Регистр выборки — точки входа (F8.1, удаление — F8.2).

  POST   /capture/load                — опубликовать версию захвата (meta + CSV.gz)
  GET    /capture/batches             — список версий, фильтр по гранулярности
  GET    /capture/batches/rows        — строки версии постранично
  POST   /capture/retention           — прогон ретенции (по умолчанию СУХОЙ)
  DELETE /capture/batches/{capture_id} — удалить версию целиком (по умолчанию ПРЕДПРОСМОТР)

Тонкий адаптер: принять форму → отдать домену (`app.capture`) → перевести доменный исход
в HTTP-код. Прикладной логики здесь нет.

**У обеих точек удаления значение по умолчанию направлено в безопасную сторону**: без
`confirm` выполняется сухой прогон. Это единственная защита, которая работает при забытом
параметре, — клиент, не знающий о нём, получает предпросмотр, а не необратимое удаление.

Гард навешен НА РОУТЕР в `app.main` (принцип VI): забытый `RequiredUser` в сигнатуре
нового хендлера не должен молча открыть путь записи наружу.

**Коды отказа по содержимому — 422, а не 400**, в отличие от `plan-output/load`. Это прямое
требование согласованного с владельцем данных контракта, а не небрежность: клиент здесь —
ночной автомат, разбирающий коды. Дефект ФОРМЫ запроса отдаёт тот же 422, но со стандартной
структурой FastAPI `detail: [...]` — по ней клиент и различает «запрос не той формы» от
«содержимое не принято». Зафиксировано в plan.md → Complexity Tracking.
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.auth import CurrentUser, RequiredUser
from app.capture.models import (
    ACTION_SKIPPED,
    GRAINS,
    CaptureAccepted,
    CaptureConflictError,
    CapturePinnedError,
    CaptureRejectedError,
    PurgeItemResult,
    PurgeOutcome,
    parse_capture_meta,
    shortened,
)
from app.capture.purge import execute_plan
from app.capture.queries import (
    CaptureGrainMismatchError,
    CaptureNotFoundError,
    batch_to_jsonable,
    count_capture_rows,
    decimal_to_str,
    fetch_capture_rows,
    latest_capture_batches,
    resolve_capture_version,
    row_to_jsonable,
)
from app.capture.retention import plan_retention, plan_version_deletion
from app.capture.writer import publish_capture
from app.config import get_settings
from db.session import get_capture_session, get_session

log = logging.getLogger("fin_plan.capture")

router = APIRouter()

GrainParam = Query(None, description="Гранулярность: summary, detail, balances или sales")

#: Предел части `meta`. Она читается в память целиком (в отличие от `rows`), поэтому предел
#: обязателен; по контракту это несколько килобайт JSON, здесь запас на порядки.
META_MAX_BYTES = 1 * 1024 * 1024


def _loaded_by(user: CurrentUser) -> str:
    """Автор публикации — из токена; клиент задать его не может (принцип III)."""
    return user.email.strip() or f"id:{user.id}"


def _validated_grain(grain: str | None) -> str | None:
    if grain is not None and grain not in GRAINS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Неизвестная гранулярность «{shortened(grain)}»: допустимы {', '.join(GRAINS)}",
        )
    return grain


def _accepted_to_jsonable(result: CaptureAccepted) -> dict[str, Any]:
    return {
        "capture_id": result.capture_id,
        "created": result.created,
        "as_of": result.as_of.isoformat(),
        "grain": result.grain,
        "fingerprint": result.fingerprint,
        "row_count": result.row_count,
        "checksums": {
            "qty_pcs": str(result.checksum_qty_pcs),
            "mass_g": str(result.checksum_mass_g),
            "mass_fine_g": decimal_to_str(result.checksum_mass_fine_g),
            "cost_rub": decimal_to_str(result.checksum_cost_rub),
        },
        "status": result.status,
        "loaded_at": result.loaded_at.isoformat(),
        "loaded_by": result.loaded_by,
        "unknown_analytic_group_codes": list(result.unknown_analytic_group_codes),
    }


def _form_defect(field: str, message: str) -> HTTPException:
    """Дефект ФОРМЫ запроса — структурой FastAPI, чтобы клиент отличал его от содержимого.

    Части читаются вручную (`request.form()`), а не объявленными параметрами, потому что
    `meta` контракт допускает и файловой частью (`curl -F "meta=@meta.json"` — так его шлёт
    задание), и обычным полем формы. Объявленный параметр принял бы ровно одно из двух и
    отвечал бы 422 на второй, совершенно корректный по контракту, запрос.
    """
    return HTTPException(
        status.HTTP_422_UNPROCESSABLE_ENTITY,
        [{"type": "missing_part", "loc": ["body", field], "msg": message}],
    )


def _meta_bytes(part: Any) -> str | bytes:
    """Часть `meta` как есть — принимается и файловой частью, и полем формы.

    Байты НЕ декодируются здесь: разбор кодировки принадлежит домену, и он отвечает за
    дефект внятной причиной («meta должен быть в кодировке UTF-8»). Декодирование с
    заменой битых байтов сделало бы ту ветку недостижимой, а испорченный текст —
    например в `source_diagnostics` — тихо доехал бы до регистра и до потребителя.

    Размер ограничен: в отличие от `rows`, эта часть читается в память целиком, и без
    предела клиент, перепутавший части местами, прислал бы сюда весь недельный набор.
    """
    if part is None:
        raise _form_defect("meta", "Часть meta обязательна: метаданные версии в формате JSON")
    raw: str | bytes = part if isinstance(part, str) else part.file.read(META_MAX_BYTES + 1)
    # Предел объявлен в байтах, поэтому строковая часть измеряется в её кодировке, а не
    # в символах: на кириллице иначе реальный предел оказался бы вдвое больше заявленного.
    size = len(raw) if isinstance(raw, bytes) else len(raw.encode("utf-8"))
    if size > META_MAX_BYTES:
        raise _form_defect(
            "meta",
            f"Часть meta больше допустимых {META_MAX_BYTES} байт: похоже, части перепутаны "
            "местами (набор строк ожидается в части rows)",
        )
    return raw


def _rows_stream(part: Any) -> Any:
    if part is None or isinstance(part, str) or not hasattr(part, "file"):
        raise _form_defect("rows", "Часть rows обязательна: набор строк CSV, сжатый gzip")
    return part.file


@router.post(
    "/load",
    status_code=status.HTTP_201_CREATED,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["meta", "rows"],
                        "properties": {
                            "meta": {
                                "type": "string",
                                "description": "Метаданные версии (JSON): файловой частью или полем формы",
                            },
                            "rows": {
                                "type": "string",
                                "format": "binary",
                                "description": "Набор строк захвата: CSV, сжатый gzip",
                            },
                        },
                    }
                }
            },
        }
    },
)
async def load_capture(
    request: Request,
    response: Response,
    user: CurrentUser = RequiredUser,
    session: Session = Depends(get_capture_session),
) -> dict:
    """Опубликовать версию захвата — одной транзакцией, «всё или ничего».

    `201` — создана новая версия; `200` — идемпотентный повтор с тем же `capture_id`;
    `409` — конфликт на занятом моменте; `422` — дефект содержимого с координатами.
    После отказа любого кода регистр не меняется: ни версии, ни строк, ни записи об отказе.

    Набор строк НЕ читается в память целиком: часть `rows` — файловый объект, который
    Starlette уже сохранил на диск, и он разбирается потоково (`research.md` R-3).

    Форма читается через `async with`: части, ушедшие во временные файлы, закрываются
    детерминированно. Недельный набор — десятки МБ на диске, и полагаться на то, что их
    подберёт сборщик мусора, значит копить временные файлы ночь за ночью.

    Публикация выполняется в рабочем потоке (`run_in_threadpool`) над синхронной сессией
    захвата: вставка идёт через `fast_executemany` на `pyodbc`, а цикл событий не блокируется.
    """
    async with request.form() as form:
        rows_part = form.get("rows")
        meta = _meta_bytes(form.get("meta"))
        stream = _rows_stream(rows_part)
        filename = getattr(rows_part, "filename", None)
        try:
            document = parse_capture_meta(meta)
            result = await run_in_threadpool(
                publish_capture, session, document, stream, loaded_by=_loaded_by(user)
            )
        except CaptureRejectedError as exc:
            log.warning(
                "Публикация захвата отклонена: файл=%r, причина=%s (%s)",
                filename,
                exc.message,
                exc.code,
            )
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, exc.as_detail()
            ) from exc
        except CaptureConflictError as exc:
            log.warning(
                "Конфликт публикации захвата: capture_id=%s, причина=%s (%s)",
                exc.capture_id,
                exc.message,
                exc.code,
            )
            raise HTTPException(status.HTTP_409_CONFLICT, exc.as_detail()) from exc

    if not result.created:
        # Повтор после таймаута — штатный исход автоматического ночного клиента, а не
        # ошибка: возвращаем существующую версию тем же телом, но кодом 200.
        response.status_code = status.HTTP_200_OK
    log.info(
        "Публикация захвата: capture_id=%s, создана=%s, as_of=%s, grain=%s, строк=%s",
        result.capture_id,
        result.created,
        result.as_of,
        result.grain,
        result.row_count,
    )
    return _accepted_to_jsonable(result)


@router.get("/batches", status_code=status.HTTP_200_OK)
async def get_capture_batches(
    grain: str | None = GrainParam,
    limit: int = Query(10, ge=1, le=50, description="Сколько версий вернуть"),
    offset: int = Query(0, ge=0, description="Смещение"),
    _user: CurrentUser = RequiredUser,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Версии от самой свежей к более старым — только чтение.

    Выражает обе обязательные операции выбора: «последняя» (`limit=1`) и «последняя
    заданной гранулярности» (`grain=…&limit=1`).
    """
    total, batches = await latest_capture_batches(
        session, grain=_validated_grain(grain), limit=limit, offset=offset
    )
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [batch_to_jsonable(b) for b in batches],
    }


@router.get("/batches/rows", status_code=status.HTTP_200_OK)
async def get_capture_rows(
    capture_id: int | None = Query(None, description="Версия; без неё — последняя"),
    grain: str | None = GrainParam,
    source_code: str | None = Query(None, description="Ограничить источником"),
    limit: int = Query(100, ge=1, le=1000, description="Размер страницы"),
    offset: int = Query(0, ge=0, description="Смещение страницы"),
    _user: CurrentUser = RequiredUser,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Строки версии постранично — только чтение.

    Разрешённая версия всегда возвращается полем `capture_id`: клиент, читающий несколько
    страниц, обязан передавать его явно начиная со второй, иначе между страницами может
    приземлиться новая публикация и страницы окажутся из разных версий.
    """
    try:
        batch = await resolve_capture_version(
            session, capture_id=capture_id, grain=_validated_grain(grain)
        )
    except CaptureNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except CaptureGrainMismatchError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc

    total = await count_capture_rows(session, batch, source_code=source_code)
    items = await fetch_capture_rows(
        session, batch, source_code=source_code, limit=limit, offset=offset
    )
    return {
        "capture_id": batch.capture_id,
        "grain": batch.grain,
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [row_to_jsonable(row, batch.grain) for row in items],
    }


class RetentionRequest(BaseModel):
    """Параметры прогона ретенции. Тело целиком необязательное: `{}` = всё по умолчанию.

    `confirm` по умолчанию **ложь**, и это не косметика: клиент, не знающий про параметр,
    обязан получить предпросмотр, а не удаление.

    `confirm` — СТРОГО логический (`StrictBool`): удаляет только литеральный `true`. Без
    строгости `{"confirm": 1}`, `"yes"` и `"on"` приводились бы к истине и удаляли данные, и
    флаг необратимой операции оказался бы мягче лимитов, которые уже строгие. Любое иное
    значение даёт `422` — тоже безопасный исход: не удалено ничего.

    Лимиты `None` означают «взять из настроек сервиса»; отличать это от «передан 0» нужно
    потому, что 0 — дефект запроса, а не «удалить всю историю».
    """

    model_config = ConfigDict(extra="forbid")

    # СТРОГИЕ целые. Без `strict` pydantic приводит `true` к `1`, и запрос
    # `{"summary_limit": true, "confirm": true}` означал бы «хранить одну версию», то есть
    # уничтожил бы почти всю историю гранулярности. Доменная проверка `bool` в
    # `validate_purge_params` до этого не доходит: приведение случается раньше неё.
    summary_limit: StrictInt | None = None
    detail_limit: StrictInt | None = None
    balances_limit: StrictInt | None = None
    sales_limit: StrictInt | None = None
    chunk_rows: StrictInt | None = None
    confirm: StrictBool = False


def _outcome_to_jsonable(outcome: PurgeOutcome) -> dict[str, Any]:
    """Отчёт прогона. Меры и суммы — СТРОКОЙ: через `float` третий знак терялся бы.

    Сохранённые характеристики версии отдаются у каждой позиции, а не только у явного
    удаления: для удалённой версии в регистре их больше нет, и ответ — единственное, что
    оператор увидит сразу.
    """
    body: dict[str, Any] = {
        "run_id": outcome.run_id,
        "operation": outcome.operation,
        "mode": outcome.mode,
        "chunk_rows": outcome.chunk_rows,
        "started_at": outcome.started_at.isoformat(),
        "finished_at": outcome.finished_at.isoformat() if outcome.finished_at else None,
        "versions_purged": outcome.versions_purged,
        "versions_skipped": outcome.versions_skipped,
        "rows_deleted": outcome.rows_deleted,
        "items": [_item_to_jsonable(item) for item in outcome.items],
    }
    if outcome.summary_limit is not None or outcome.detail_limit is not None:
        body["limits"] = {
            "summary": outcome.summary_limit,
            "detail": outcome.detail_limit,
            "balances": outcome.balances_limit,
            "sales": outcome.sales_limit,
        }
    return body


def _item_to_jsonable(item: PurgeItemResult) -> dict[str, Any]:
    version = item.candidate.version
    payload: dict[str, Any] = {
        "capture_id": version.capture_id,
        "as_of": version.as_of.isoformat(),
        "grain": version.grain,
        "fingerprint": version.fingerprint,
        "row_count": version.row_count,
        "checksums": {
            "qty_pcs": str(version.checksum_qty_pcs),
            "mass_g": str(version.checksum_mass_g),
            "mass_fine_g": decimal_to_str(version.checksum_mass_fine_g),
        },
        "action": item.action,
        "rows_planned": item.candidate.rows_planned,
        "rows_deleted": item.rows_deleted,
    }
    if item.candidate.resumed:
        # Версия взята на ДОЧИСТКУ после прерванного прогона, а не по лимиту. Отличие
        # существенно для оператора: она попала бы в план даже при щедром лимите.
        payload["resumed"] = True
    if item.action == ACTION_SKIPPED:
        payload["skip_reason"] = item.candidate.skip_reason
    if version.pinned_refs:
        # Число ссылок отдаётся ВСЕГДА, когда они есть, а не только при пропуске. Иначе
        # единственный случай, когда закреплённая версия всё же теряет строки — дочистка
        # после прерванного прогона (FR-006a), — приходил бы оператору без упоминания
        # пострадавшего плана. Точки чтения журнала у сервиса нет, поэтому этот ответ и
        # есть единственная программная поверхность, на которой он такое узнает.
        payload["pinned_refs"] = len(version.pinned_refs)
    return payload


@router.post("/retention", status_code=status.HTTP_200_OK)
async def run_retention(
    request: RetentionRequest | None = None,
    user: CurrentUser = RequiredUser,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Прогон ретенции по опубликованному правилу.

    **Без `confirm: true` — сухой прогон**: кандидаты посчитаны, регистр не изменён. Отбор
    кандидатов у сухого и реального прогона выполняет один и тот же код, поэтому
    расхождение «предпросмотр показал одно, удалило другое» невозможно по построению.

    Строки истёкших версий удаляются, метаданные и контрольные суммы **сохраняются**.
    Версия, на которую ссылается загрузка плана, не удаляется и попадает в отчёт с
    причиной пропуска. Каждый прогон — включая прогон, которому нечего удалять, — пишется
    в журнал удалений.

    `422` — лимит или размер порции меньше 1: правило, оставляющее ноль версий, ретенцией
    не является.
    """
    params = request or RetentionRequest()
    settings = get_settings()
    try:
        plan = await plan_retention(
            session,
            summary_limit=params.summary_limit
            if params.summary_limit is not None
            else settings.capture_retention_summary_limit,
            detail_limit=params.detail_limit
            if params.detail_limit is not None
            else settings.capture_retention_detail_limit,
            balances_limit=params.balances_limit
            if params.balances_limit is not None
            else settings.capture_retention_balances_limit,
            sales_limit=params.sales_limit
            if params.sales_limit is not None
            else settings.capture_retention_sales_limit,
            chunk_rows=params.chunk_rows
            if params.chunk_rows is not None
            else settings.capture_purge_chunk_rows,
        )
    except CaptureRejectedError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, exc.as_detail()) from exc

    outcome = await execute_plan(
        session, plan, confirm=params.confirm, requested_by=_loaded_by(user)
    )
    return _outcome_to_jsonable(outcome)


@router.delete("/batches/{capture_id}", status_code=status.HTTP_200_OK)
async def delete_capture_version(
    capture_id: int,
    confirm: bool = Query(
        False, description="true — удалять; иначе предпросмотр, ничего не удаляется"
    ),
    chunk_rows: int | None = Query(None, ge=1, description="Размер порции удаления строк"),
    user: CurrentUser = RequiredUser,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Удалить ОДНУ версию целиком — вместе со строками и метаданными.

    Это осознанное **отклонение** от правила «метаданные истёкшей версии сохраняются»
    (контракт правила §2). Оно применимо к версии, которой не должно было существовать:
    ошибочной или тестовой публикации. Для такой версии метаданные не свидетельство, а
    действующий дефект — версия продолжает отвечать на «последняя заданной гранулярности»
    неправильным ответом. Свидетельство при этом не теряется: характеристики версии
    переносятся в журнал удалений.

    Удаление **по фильтру не поддерживается вовсе**: у необратимой операции не может быть
    широкого действия по умолчанию. Идентификатор обязателен, и `confirm=true` — второй
    независимый сигнал: опечатка в идентификаторе даёт валидный запрос на НЕ ТУ версию.

    `404` — версии нет; `409 capture_pinned` — на версию ссылается загрузка плана
    (конфликт с состоянием регистра, а не вопрос прав: модели прав в сервисе нет).
    """
    settings = get_settings()
    try:
        plan = await plan_version_deletion(
            session,
            capture_id,
            chunk_rows=chunk_rows if chunk_rows is not None else settings.capture_purge_chunk_rows,
        )
    except CaptureRejectedError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, exc.as_detail()) from exc
    if plan is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"Версия захвата {capture_id} не найдена"
        )

    try:
        outcome = await execute_plan(
            session, plan, confirm=confirm, requested_by=_loaded_by(user)
        )
    except CapturePinnedError as exc:
        log.warning(
            "Удаление версии %s отклонено: закреплена ссылками %s",
            exc.capture_id,
            [(ref.source, ref.id) for ref in exc.pinned_refs],
        )
        raise HTTPException(status.HTTP_409_CONFLICT, exc.as_detail()) from exc
    return _outcome_to_jsonable(outcome)
