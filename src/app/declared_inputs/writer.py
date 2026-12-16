"""Публикация правки в регистр объявленных входов — единственный путь записи (принцип II).

Модуль знает про SQLAlchemy, но НЕ про FastAPI/HTTP: веб-адаптер — `app.routers.declared_inputs`.

Гарантии принципа III (NON-NEGOTIABLE):

  - **транзакционность** — версия, строки и аудит пишутся ОДНОЙ транзакцией; отказ на
    любом шаге откатывает всё, регистр не тронут («ни строки, ни заголовка, ни аудита»);
  - **идемпотентность** — серверная, по `client_ref` (ключ отправки): повтор того же
    тела возвращает существующую версию; тот же ключ с ДРУГИМ телом — конфликт 409,
    не тихая замена;
  - **аудируемость** — каждая строка получает запись аудита: автор из токена, время
    ставит СУБД, старое значение вычисляет сервер (`current_value`), ссылка на внешнее
    согласование — из тела (Р-7);
  - **без тихой перезаписи** — история append-only: правка = новая версия; откат =
    новая правка, возвращающая прежний абсолют.

Сборка нагрузки на запись вынесена в ЧИСТУЮ `build_declared_payload` (без БД и без
времени) — она закрыта golden-master-тестом, как требует конституция для `[Δ]`-пути.
"""
from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.declared_inputs.models import (
    ORIGIN_MANUAL,
    STATUS_ACCEPTED,
    DeclaredAccepted,
    DeclaredBody,
    DeclaredClientRefConflictError,
    DeclaredRejectedError,
    DeclaredRowIn,
    DeclaredStaleBasisError,
)
from app.declared_inputs.queries import current_value, find_batch_by_client_ref
from db.models import (
    AnalyticGroup,
    CaptureBatch,
    DeclaredInputAudit,
    DeclaredInputBatch,
    DeclaredInputRow,
    LoadBatch,
    PlanDirection,
)

log = logging.getLogger("fin_plan.declared_inputs.writer")

#: Статус успешной версии плана: свежесть базиса сравнивается среди УСПЕШНЫХ загрузок
#: оси — отвергнутая загрузка базисом не бывает.
PLAN_STATUS_SUCCEEDED = "succeeded"

#: SF-2 (бэклог 019, круг 2): совет в отказе ветки IntegrityError обязан вести по
#: идемпотентному пути — повтор ТОГО ЖЕ запроса (тот же client_ref) даёт идемпотентный
#: ответ записанной пачкой; «новый ключ» плодил бы дублирующие версии того же документа.
INTEGRITY_REJECT_MESSAGE = (
    "нарушение целостности при записи правки — повторите тот же запрос:"
    " при записанной пачке ответ идемпотентен"
)


@dataclass(frozen=True, slots=True)
class DeclaredWritePayload:
    """Ровно то, что уйдёт в INSERT. Предмет golden-master.

    `batch_id`/`id` отсутствуют осознанно: они известны только после вставки, и их
    включение сделало бы эталон зависимым от автоинкремента БД.
    """

    batch: dict[str, Any]
    rows: list[dict[str, Any]] = field(default_factory=list)
    audit: list[dict[str, Any]] = field(default_factory=list)


def build_declared_payload(
    body: DeclaredBody,
    *,
    loaded_by: str,
    current_values: Mapping[tuple[Any, Any, str, str], Decimal | None],
) -> DeclaredWritePayload:
    """Собрать нагрузку записи целиком — вход golden-master. Чистая: без БД и времени.

    `current_values` — карта «полный ключ → действующее значение ДО правки»: в боевом
    пути её читает `publish_declared` тем же `current_value`, что и read-API, — аудит
    и чтение не расходятся по построению. NULL (= None) в `old_mass_g` означает
    «правки не было» (первая) — не ноль.
    """
    rows: list[dict[str, Any]] = []
    audit: list[dict[str, Any]] = []
    for row_no, row in enumerate(body.rows, start=1):
        rows.append(
            {
                "row_no": row_no,
                "period": row.period,
                "request_period": row.request_period,
                "direction_code": row.direction_code,
                "analytic_group_code": row.analytic_group_code,
                "mass_g": row.mass_g,
                "origin": row.origin,
                "capture_id": row.capture_id,
                "load_batch_id": row.load_batch_id,
            }
        )
        audit.append(
            {
                "period": row.period,
                "request_period": row.request_period,
                "direction_code": row.direction_code,
                "analytic_group_code": row.analytic_group_code,
                "old_mass_g": current_values.get(row.full_key),
                "new_mass_g": row.mass_g,
                "external_ref": row.external_ref,
                "reverts_batch_id": body.reverts_batch_id,
            }
        )
    return DeclaredWritePayload(
        batch={
            "client_ref": body.client_ref,
            "row_count": len(body.rows),
            "status": STATUS_ACCEPTED,
            "loaded_by": loaded_by[:255],
            # 032/П.1: метка формирования (пара или NULL) — предмет golden-master.
            "basis_batch_id": body.basis_batch_id,
            "capture_id": body.capture_id,
        },
        rows=rows,
        audit=audit,
    )


def payload_to_jsonable(payload: DeclaredWritePayload) -> dict[str, Any]:
    """Сериализовать нагрузку для golden-master: `Decimal` — строкой (масштаб — часть
    контракта мер: `"10.500"` и `"10.5"` — разные значения эталона), даты — ISO."""

    def _value(value: Any) -> Any:
        if isinstance(value, Decimal):
            return str(value)
        if hasattr(value, "isoformat"):
            return value.isoformat()
        return value

    return {
        "batch": {key: _value(val) for key, val in payload.batch.items()},
        "rows": [{key: _value(val) for key, val in row.items()} for row in payload.rows],
        "audit": [{key: _value(val) for key, val in item.items()} for item in payload.audit],
    }


async def load_capture(session: AsyncSession, capture_id: int) -> CaptureBatch:
    result = await session.execute(
        select(CaptureBatch).where(CaptureBatch.capture_id == capture_id)
    )
    batch = result.scalar_one_or_none()
    if batch is None:
        raise DeclaredRejectedError(f"capture_id {capture_id}: слепка не существует")
    if batch.rows_purged_at is not None:
        raise DeclaredRejectedError(
            f"capture_id {capture_id}: строки слепка скрыты очисткой — операнд мёртв"
        )
    return batch


async def load_load_batch(session: AsyncSession, load_batch_id: int) -> LoadBatch:
    result = await session.execute(
        select(LoadBatch).where(LoadBatch.id == load_batch_id)
    )
    batch = result.scalar_one_or_none()
    if batch is None:
        raise DeclaredRejectedError(f"load_batch_id {load_batch_id}: версии плана не существует")
    return batch


async def find_fresher_capture(
    session: AsyncSession, capture: CaptureBatch
) -> CaptureBatch | None:
    """Свежий живой слепок того же зерна (None — свежее нет): зерно будущей витрины
    не предполагаем, сравнение — в пределах зерна присланного операнда
    (clarify 2026-11-17). Поиск без отказа — составная часть `check_fresh_operands`."""
    fresher = await session.execute(
        select(CaptureBatch)
        .where(
            CaptureBatch.grain == capture.grain,
            CaptureBatch.as_of > capture.as_of,
            CaptureBatch.rows_purged_at.is_(None),
        )
        .order_by(CaptureBatch.as_of.desc())
        .limit(1)
    )
    return fresher.scalar_one_or_none()


async def find_fresher_load_batch(
    session: AsyncSession, origin: LoadBatch
) -> LoadBatch | None:
    """Свежая успешная версия той же оси (None — свежее нет); планы другой оси
    (годовой против оперативного) свежесть не меняют. Сама основа исключена из
    запроса (id != origin.id): «свежая версия» — по определению ДРУГОЙ батч; на
    живом контуре (приёмка 027, ось 2027/Оперативный, батч 19) хранимый loaded_at
    из-за округления точности СУБД оказывался больше связываемого параметра, и
    основа конкурировала сама с собой, навсегда блокируя запись
    («основа 19 устарела: свежая версия 19»). Поиск без отказа — часть
    `check_fresh_operands`.

    Callers свежести — ОСНОВА записи, не эталон сравнения (034/П.2): у записи
    версии это родитель (`parent_batch_id`, «поверх чего пишем»), у пачки
    declared — батчи-основы строк (Р-3). Терминология 034/П.3: слово «базис» —
    только про эталон сравнения, которого тут нет."""
    fresher = await session.execute(
        select(LoadBatch)
        .where(
            LoadBatch.param_year == origin.param_year,
            LoadBatch.param_plan_kind == origin.param_plan_kind,
            LoadBatch.id != origin.id,
            LoadBatch.loaded_at > origin.loaded_at,
            LoadBatch.status == PLAN_STATUS_SUCCEEDED,
        )
        .order_by(LoadBatch.loaded_at.desc())
        .limit(1)
    )
    return fresher.scalar_one_or_none()


async def check_fresh_capture(session: AsyncSession, capture: CaptureBatch) -> None:
    """Слепок устарел (одна ось) → 409 stale_basis с fresh_operands.capture."""
    fresh = await find_fresher_capture(session, capture)
    if fresh is not None:
        raise DeclaredStaleBasisError(
            f"слепок capture_id={capture.capture_id} устарел: есть свежий"
            f" capture_id={fresh.capture_id} того же зерна «{capture.grain}»"
            f" (as_of {fresh.as_of.isoformat()})",
            fresh_capture={
                "capture_id": fresh.capture_id,
                "as_of": fresh.as_of.isoformat(),
                "grain": fresh.grain,
            },
            fresh_load_batch=None,
        )


async def check_fresh_load_batch(session: AsyncSession, origin: LoadBatch) -> None:
    """Основа записи устарела (одна ось) → 409 stale_basis с fresh_operands.load_batch."""
    fresh = await find_fresher_load_batch(session, origin)
    if fresh is not None:
        raise DeclaredStaleBasisError(
            f"версия-основа load_batch_id={origin.id} устарела: есть свежая версия"
            f" load_batch.id={fresh.id} той же оси ({origin.param_year},"
            f" {origin.param_plan_kind})",
            fresh_capture=None,
            fresh_load_batch={
                "id": fresh.id,
                "loaded_at": fresh.loaded_at.isoformat(),
                "param_year": fresh.param_year,
                "param_plan_kind": fresh.param_plan_kind,
            },
        )


async def check_fresh_operands(
    session: AsyncSession,
    captures: Mapping[int, CaptureBatch],
    origins: Mapping[int, LoadBatch],
) -> None:
    """Свежесть слепка И основы записи — ОДНИМ 409 с fresh_operands обеих осей.

    035/П.5 (живой дефект 16.12 — двойной stale-цикл при сохранении): проверки
    шли по одной, отказ поднимала ПЕРВАЯ сработавшая (слепок — раньше основы), и
    409 нёс fresh_operands только ОДНОЙ оси; экран применял её, а вторая ось
    объявляла устаревание СЛЕДУЮЩИМ POST'ом — второй 409, «обновить версию —
    записать входы» дважды. Здесь ВСЕ поиски выполняются ДО отказа: в 409
    попадают свежие операнды КАЖДОЙ несвежей оси (свежая ось — None, как
    прежде). Нескольких слепков/основ — свежей оси берётся самый свежий операнд
    (экранный флоу несёт по одному).

    036/П.1 (решение В1 16.12): ось «основа-версия» УШЛА из прод-пути записи —
    оба вызова несут ТОЛЬКО слепки (publish_declared — origins пуст, запись
    версии — `check_fresh_capture`): выбранная версия — решение пользователя,
    «свежего поверх выбора» не существует. Функция остаётся двухосевой для
    неэкранных проверок и тестов.
    """
    stale_capture: CaptureBatch | None = None
    fresh_capture: CaptureBatch | None = None
    for capture in captures.values():
        fresh = await find_fresher_capture(session, capture)
        if fresh is not None and (
            fresh_capture is None or fresh.as_of > fresh_capture.as_of
        ):
            stale_capture, fresh_capture = capture, fresh
    stale_origin: LoadBatch | None = None
    fresh_batch: LoadBatch | None = None
    for origin in origins.values():
        fresh = await find_fresher_load_batch(session, origin)
        if fresh is not None and (
            fresh_batch is None or fresh.loaded_at > fresh_batch.loaded_at
        ):
            stale_origin, fresh_batch = origin, fresh
    if fresh_capture is None and fresh_batch is None:
        return
    causes: list[str] = []
    if fresh_capture is not None:
        causes.append(
            f"слепок capture_id={stale_capture.capture_id} устарел: есть свежий"
            f" capture_id={fresh_capture.capture_id} того же зерна"
            f" «{stale_capture.grain}» (as_of {fresh_capture.as_of.isoformat()})"
        )
    if fresh_batch is not None:
        causes.append(
            f"версия-основа load_batch_id={stale_origin.id} устарела: есть свежая"
            f" версия load_batch.id={fresh_batch.id} той же оси"
            f" ({stale_origin.param_year}, {stale_origin.param_plan_kind})"
        )
    raise DeclaredStaleBasisError(
        "; ".join(causes),
        fresh_capture=(
            {
                "capture_id": fresh_capture.capture_id,
                "as_of": fresh_capture.as_of.isoformat(),
                "grain": fresh_capture.grain,
            }
            if fresh_capture is not None
            else None
        ),
        fresh_load_batch=(
            {
                "id": fresh_batch.id,
                "loaded_at": fresh_batch.loaded_at.isoformat(),
                "param_year": fresh_batch.param_year,
                "param_plan_kind": fresh_batch.param_plan_kind,
            }
            if fresh_batch is not None
            else None
        ),
    )


async def _check_dictionaries(
    session: AsyncSession, rows: Sequence[DeclaredRowIn]
) -> None:
    """Коды направлений и групп существуют (FK): проверка на приёме, чтобы отказ был
    422 с поимённым кодом, а не IntegrityError без причины."""
    directions = {row.direction_code for row in rows}
    groups = {row.analytic_group_code for row in rows}

    known_directions = set(
        (await session.execute(select(PlanDirection.code).where(PlanDirection.code.in_(directions)))).scalars()
    )
    for code in sorted(directions - known_directions):
        raise DeclaredRejectedError(
            f"direction_code {code!r}: нет в справочнике направлений (dict_plan_direction)"
        )

    known_groups = set(
        (await session.execute(select(AnalyticGroup.code).where(AnalyticGroup.code.in_(groups)))).scalars()
    )
    for code in sorted(groups - known_groups):
        raise DeclaredRejectedError(
            f"analytic_group_code {code!r}: нет в справочнике аналитических групп"
        )


async def _check_reverts_batch(
    session: AsyncSession, reverts_batch_id: int | None
) -> None:
    if reverts_batch_id is None:
        return
    exists = await session.scalar(
        select(DeclaredInputBatch.id).where(DeclaredInputBatch.id == reverts_batch_id)
    )
    if exists is None:
        raise DeclaredRejectedError(
            f"reverts_batch_id {reverts_batch_id}: версии не существует — откатывать нечего"
        )


def _accepted(batch: DeclaredInputBatch, *, created: bool) -> DeclaredAccepted:
    return DeclaredAccepted(
        batch_id=batch.id,
        created=created,
        row_count=batch.row_count,
        loaded_at=batch.loaded_at.isoformat(),
        loaded_by=batch.loaded_by,
        client_ref=batch.client_ref,
    )


async def _resolve_existing(
    existing: DeclaredInputBatch, session: AsyncSession, body: DeclaredBody
) -> DeclaredAccepted:
    """Идемпотентный повтор или конфликт: тело сравнивается с ЗАПИСАННОЙ версией.

    Сравнение — по строкам и аудиту версии (полные ключи, мера, origin, обе ссылки,
    external_ref): `external_ref` живёт в аудите, поэтому сличение идёт по join
    row+audit, а не по строкам одним запросом. Мера сравнивается ЧИСЛЕННО (Decimal):
    из БД она возвращается с масштабом колонки (три знака), из тела — как прислано
    («1500.5» легально при допуске ≤3 знаков), и побайтовое сравнение строк давало
    ложный 409 на идемпотентном повторе (гейт review, Круг 1, M1).
    """
    rows = (
        await session.execute(
            select(DeclaredInputRow, DeclaredInputAudit)
            .join(
                DeclaredInputAudit,
                (DeclaredInputAudit.batch_id == DeclaredInputRow.batch_id)
                & (DeclaredInputAudit.period == DeclaredInputRow.period)
                & (DeclaredInputAudit.request_period == DeclaredInputRow.request_period)
                & (DeclaredInputAudit.direction_code == DeclaredInputRow.direction_code)
                & (DeclaredInputAudit.analytic_group_code == DeclaredInputRow.analytic_group_code),
            )
            .where(DeclaredInputRow.batch_id == existing.id)
            .order_by(DeclaredInputRow.row_no)
        )
    ).all()
    recorded = [
        (
            row.period,
            row.request_period,
            row.direction_code,
            row.analytic_group_code,
            row.mass_g,
            row.origin,
            row.capture_id,
            row.load_batch_id,
            audit.external_ref,
        )
        for row, audit in rows
    ]
    sent = [
        (
            r.period,
            r.request_period,
            r.direction_code,
            r.analytic_group_code,
            r.mass_g,
            r.origin,
            r.capture_id,
            r.load_batch_id,
            r.external_ref,
        )
        for r in body.rows
    ]
    if recorded != sent:
        raise DeclaredClientRefConflictError(
            f"client_ref {body.client_ref!r} уже принят версией {existing.id} с ДРУГИМ"
            " телом: ключ отправки одноразовый, повторная правка — новый ключ"
        )
    log.info("идемпотентный повтор declared-inputs: client_ref=%s → batch %s", body.client_ref, existing.id)
    return _accepted(existing, created=False)


async def publish_declared(
    session: AsyncSession,
    body: DeclaredBody,
    *,
    loaded_by: str,
) -> DeclaredAccepted:
    """Опубликовать правку. Успех — новая версия либо идемпотентный повтор.

    Raises:
        DeclaredClientRefConflictError: ключ отправки занят версией с другим телом.
        DeclaredStaleBasisError: базис сменился (409) — с телом свежих операндов.
        DeclaredRejectedError: дефект содержимого; регистр при этом не меняется.
    """
    existing = await find_batch_by_client_ref(session, body.client_ref)
    if existing is not None:
        return await _resolve_existing(existing, session, body)

    await _check_dictionaries(session, body.rows)
    await _check_reverts_batch(session, body.reverts_batch_id)
    # 032/П.1: метка формирования ссылается на живые операнды (существование — на
    # приёме, 422 поимённо, как у строк Р-3). Свежесть по метке НЕ проверяется
    # отдельно: строки несут те же ссылки и уже прошли check_fresh_* ниже.
    if body.basis_batch_id is not None:
        await load_load_batch(session, body.basis_batch_id)
    if body.capture_id is not None:
        await load_capture(session, body.capture_id)

    # Справочники и операнды: одна загрузка на уникальный идентификатор (пачки малы).
    captures: dict[int, CaptureBatch] = {}
    load_batches: dict[int, LoadBatch] = {}
    for row in body.rows:
        if row.capture_id not in captures:
            captures[row.capture_id] = await load_capture(session, row.capture_id)
        if row.load_batch_id not in load_batches:
            load_batches[row.load_batch_id] = await load_load_batch(session, row.load_batch_id)
    # 036/П.1 (REQ-1, решение В1 16.12): свежесть записи — ТОЛЬКО ось слепка.
    # Строки пачки несут РОДИТЕЛЯ записи версии («поверх чего пишем» — выбор
    # пользователя): не-последняя версия НЕ «устаревшая основа», ось load_batch
    # уходит из fresh-проверки записи (035/П.5-объединение осей снято тем же
    # решением). `check_fresh_load_batch` остаётся для одиночных неэкранных
    # проверок (юнит-тест 030).
    await check_fresh_operands(session, captures, {})

    current_values = {
        row.full_key: await current_value(session, row.full_key) for row in body.rows
    }
    payload = build_declared_payload(body, loaded_by=loaded_by, current_values=current_values)

    try:
        batch = DeclaredInputBatch(**payload.batch)
        session.add(batch)
        await session.flush()  # batch_id для FK строк и аудита
        await session.refresh(batch)  # loaded_at ставит СУБД; async lazy недоступен

        await session.execute(
            insert(DeclaredInputRow),
            [{**row, "batch_id": batch.id} for row in payload.rows],
        )
        await session.execute(
            insert(DeclaredInputAudit),
            [
                {
                    **item,
                    "batch_id": batch.id,
                    "loaded_by": batch.loaded_by,
                }
                for item in payload.audit
            ],
        )
        await session.commit()
    except IntegrityError as exc:
        # Гонка двух отправок одного client_ref: гарантию даёт UNIQUE в СУБД, а не
        # порядок операций здесь. Остальные IntegrityError — дефект наших проверок.
        await session.rollback()
        winner = await find_batch_by_client_ref(session, body.client_ref)
        if winner is not None:
            return await _resolve_existing(winner, session, body)
        log.warning(
            "нарушение целостности при записи declared-inputs (client_ref=%s): %r",
            body.client_ref,
            exc.orig,
        )
        raise DeclaredRejectedError(INTEGRITY_REJECT_MESSAGE) from exc

    log.info(
        "принята правка declared-inputs: batch %s, строк %s, origin=%s, client_ref=%s",
        batch.id,
        batch.row_count,
        ORIGIN_MANUAL,
        body.client_ref,
    )
    return _accepted(batch, created=True)
