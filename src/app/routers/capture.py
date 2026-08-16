"""Регистр выборки — точки входа (F8.1).

  POST /capture/load          — опубликовать версию захвата (meta + CSV.gz)
  GET  /capture/batches       — список версий, фильтр по гранулярности
  GET  /capture/batches/rows  — строки версии постранично

Тонкий адаптер: принять форму → отдать домену (`app.capture`) → перевести доменный исход
в HTTP-код. Прикладной логики здесь нет.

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
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import CurrentUser, RequiredUser
from app.capture.models import (
    GRAINS,
    CaptureAccepted,
    CaptureConflictError,
    CaptureRejectedError,
    parse_capture_meta,
    shortened,
)
from app.capture.queries import (
    CaptureGrainMismatchError,
    CaptureNotFoundError,
    batch_to_jsonable,
    count_capture_rows,
    fetch_capture_rows,
    latest_capture_batches,
    resolve_capture_version,
    row_to_jsonable,
)
from app.capture.writer import publish_capture
from db.session import get_session

log = logging.getLogger("fin_plan.capture")

router = APIRouter()

GrainParam = Query(None, description="Гранулярность: summary или detail")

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
    session: AsyncSession = Depends(get_session),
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
    """
    async with request.form() as form:
        rows_part = form.get("rows")
        meta = _meta_bytes(form.get("meta"))
        stream = _rows_stream(rows_part)
        filename = getattr(rows_part, "filename", None)
        try:
            document = parse_capture_meta(meta)
            result = await publish_capture(
                session, document, stream, loaded_by=_loaded_by(user)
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

    total = await count_capture_rows(session, batch.capture_id, source_code=source_code)
    items = await fetch_capture_rows(
        session, batch.capture_id, source_code=source_code, limit=limit, offset=offset
    )
    return {
        "capture_id": batch.capture_id,
        "grain": batch.grain,
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [row_to_jsonable(row, batch.grain) for row in items],
    }
