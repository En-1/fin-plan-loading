"""Справочники — метаданные и CRUD.

Все эндпоинты требуют валидный JWT retail_users (RequiredUser).

  GET    /dictionaries/meta              — описание справочников для UI
  GET    /dictionaries/{name}            — список записей (поиск + пагинация)
  POST   /dictionaries/{name}            — создать запись
  PUT    /dictionaries/{name}/{item_id}  — изменить запись
  DELETE /dictionaries/{name}/{item_id}  — удалить запись

Формы на фронтенде строятся по /meta, поэтому валидация полей здесь опирается
на тот же мета-реестр (app.dictionaries_meta) — один источник правды.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import CurrentUser, RequiredUser
from app.dictionaries_meta import DICT_REGISTRY, DictField, DictSpec, meta_payload
from db.session import get_session

router = APIRouter()


def _spec(name: str) -> DictSpec:
    spec = DICT_REGISTRY.get(name)
    if spec is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Справочник '{name}' не найден")
    return spec


def _clean_number(spec_field: DictField, value: Any) -> Decimal:
    """Число поля на проводе: Decimal(str(value)) — без двоичной погрешности
    float. Не-число, NaN/∞ и выход за границы поля → 422: иначе MS SQL отвечает
    500, а доля 5 вместо 0.05 уводит плановый выпуск в минус (033/REQ-3,
    review к.1)."""
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        number = None
    if number is None or not number.is_finite():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Поле '{spec_field.label_ru}': ожидается число, получено {value!r}",
        )
    low, high = spec_field.min_value, spec_field.max_value
    if (low is not None and number < low) or (high is not None and number > high):
        bounds = " ".join(
            part
            for part in (f"от {low}" if low is not None else "", f"до {high}" if high is not None else "")
            if part
        )
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Поле '{spec_field.label_ru}': допустимо {bounds}",
        )
    return number


def _serialize(spec: DictSpec, row: Any) -> dict[str, Any]:
    data: dict[str, Any] = {"id": row.id}
    for f in spec.fields:
        data[f.key] = getattr(row, f.key)
    return data


def _clean_payload(spec: DictSpec, payload: dict[str, Any], *, partial: bool) -> dict[str, Any]:
    """Оставить только известные поля, проверить обязательные и значения select."""
    fields = spec.field_map()
    unknown = set(payload) - set(fields)
    if unknown:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Неизвестные поля: {', '.join(sorted(unknown))}",
        )

    cleaned: dict[str, Any] = {}
    for key, spec_field in fields.items():
        if key not in payload:
            if not partial and spec_field.required:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    f"Поле '{spec_field.label_ru}' обязательно",
                )
            continue

        value = payload[key]
        if isinstance(value, str):
            value = value.strip()
        if value in ("", None):
            if spec_field.required:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    f"Поле '{spec_field.label_ru}' обязательно",
                )
            value = None
        elif spec_field.type == "boolean":
            value = bool(value)
        elif spec_field.type == "number":
            # 033/REQ-3 (review к.1): число проверяется на проводе — не-число и
            # выход за границы поля → 422; в модель уходит Decimal.
            value = _clean_number(spec_field, value)
        elif spec_field.type == "select":
            allowed = {o.value for o in spec_field.options}
            if str(value) not in allowed:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    f"Поле '{spec_field.label_ru}': допустимы {', '.join(sorted(allowed))}",
                )
        cleaned[key] = value
    return cleaned


@router.get("/meta")
async def get_meta(user: CurrentUser = RequiredUser) -> dict:
    """Описание справочников: состав, поля, русские подписи, подсказки."""
    return {"dictionaries": meta_payload()}


@router.get("/{name}")
async def list_items(
    name: str,
    q: str = Query("", description="Поиск по коду и наименованию"),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    user: CurrentUser = RequiredUser,
    session: AsyncSession = Depends(get_session),
) -> dict:
    spec = _spec(name)
    model = spec.model

    stmt = select(model)
    count_stmt = select(func.count()).select_from(model)
    if q:
        pattern = f"%{q.strip()}%"
        # Поиск по текстовым полям справочника (обычно код + наименование).
        text_cols = [
            getattr(model, f.key) for f in spec.fields if f.type == "text"
        ]
        if text_cols:
            condition = or_(*[c.like(pattern) for c in text_cols])
            stmt = stmt.where(condition)
            count_stmt = count_stmt.where(condition)

    total = (await session.execute(count_stmt)).scalar_one()
    stmt = stmt.order_by(getattr(model, spec.order_by)).limit(limit).offset(offset)
    rows = (await session.execute(stmt)).scalars().all()

    return {
        "name": spec.name,
        "title_ru": spec.title_ru,
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [_serialize(spec, r) for r in rows],
    }


@router.post("/{name}", status_code=status.HTTP_201_CREATED)
async def create_item(
    name: str,
    payload: dict[str, Any],
    user: CurrentUser = RequiredUser,
    session: AsyncSession = Depends(get_session),
) -> dict:
    spec = _spec(name)
    data = _clean_payload(spec, payload, partial=False)
    row = spec.model(**data)
    session.add(row)
    try:
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        # Единственное уникальное ограничение в справочниках — код.
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Запись с таким кодом уже существует"
        ) from e
    await session.refresh(row)
    return _serialize(spec, row)


@router.put("/{name}/{item_id}")
async def update_item(
    name: str,
    item_id: int,
    payload: dict[str, Any],
    user: CurrentUser = RequiredUser,
    session: AsyncSession = Depends(get_session),
) -> dict:
    spec = _spec(name)
    row = await session.get(spec.model, item_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Запись не найдена")

    data = _clean_payload(spec, payload, partial=True)
    for key, value in data.items():
        setattr(row, key, value)
    try:
        await session.commit()
    except IntegrityError as e:
        await session.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Запись с таким кодом уже существует"
        ) from e
    await session.refresh(row)
    return _serialize(spec, row)


# При 204 тела быть не должно. response_model задаём ЯВНО: иначе FastAPI выведет
# его из аннотации `-> None` как NoneType (а он «истинный») и откажется
# регистрировать маршрут с ошибкой «Status code 204 must not have a response body».
@router.delete(
    "/{name}/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
    response_class=Response,
)
async def delete_item(
    name: str,
    item_id: int,
    user: CurrentUser = RequiredUser,
    session: AsyncSession = Depends(get_session),
) -> None:
    spec = _spec(name)
    row = await session.get(spec.model, item_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Запись не найдена")
    await session.delete(row)
    await session.commit()
