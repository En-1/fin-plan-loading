"""Запись версии плана из экрана (Э2-2, окно 027, ФД 023 §8) — единственный write-путь.

Модуль знает про SQLAlchemy, но НЕ про FastAPI/HTTP: веб-адаптер —
`app.routers.plan_versions`. Состав записи «Сохранить» (бриф П.1):

  - **операнды-ссылки**: слепок-основа (`capture_id`, F18), базис (`basis_batch_id`,
    NULL — ГФП-фолбэк «План прошлый»), версионированный набор входов
    (`declared_batch_ids[]` — батчи, чьи строки дают действующие корректировки и
    переносы, свёрнутые по max(batch_id) полного ключа ВНУТРИ набора);
  - **свёртка сервером** от операндов (`app.planning.formulas`): План новый и
    Плановый выпуск по формулам ФД §4 — числа фронта не принимаются;
  - **две части** в `plan_output_fact` (модель v8): план заказов — реальные коды
    направлений; план выпуска — сентинел «Итого» (группа × месяц);
  - **заголовок** `plan_version`: статус «черновик»/«согласованный», identity цепочки,
    комментарий; **снимок сверки** балансов (§4 «Контроль»).

Гарантии принципа III (NON-NEGOTIABLE): транзакционность (`load_batch`, строки
`plan_output_fact`, `plan_version`, набор входов и снимок сверки — ОДНОЙ транзакцией
«всё или ничего»); идемпотентность по `client_ref` UNIQUE (повтор того же тела —
идемпотентный ответ существующей версией; тот же ключ с другим телом — 409, не тихая
замена; страховка гонки — UNIQUE в СУБД); свежесть операндов — переиспользование
проверок declared-inputs (409 `stale_basis` с `fresh_operands`); append-only (строки
версий не меняются; статус «согласован» — единственная легальная мутация заголовка).

Отличия от файлового пути записи (`app.planning.writer`): `mass_g` допускает
ОТРИЦАТЕЛЬНЫЕ итоги — ЕщеЗаяв при перезаказе отрицателен честно, без клиппинга (ФД §4),
нижняя граница файлового INV-2 на экранный расчёт не распространяется; верхняя (ширина
DECIMAL) — проверяется, иначе `DataError` вместо 422.
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.declared_inputs.models import (
    DeclaredClientRefConflictError,
    DeclaredRejectedError,
)
from app.declared_inputs.writer import (
    check_fresh_capture,
    load_capture,
    load_load_batch,
)
from app.planning import measures
from app.planning.formulas import (
    ZERO,
    DirGroupMonthOperands,
    DirGroupOperands,
    GroupMonthOperands,
    GroupOperands,
    ManualCorrection,
    ManualTransfer,
    OrdersMonthOperands,
    OrdersRowOperands,
    ScreenOperands,
    ScreenRollup,
    canonical_repro_window,
    compute_rollup,
    direction_totals,
    pair_orders,
    pair_output,
    r2,
)
from app.planning.vitrine import (
    CHANNEL_TO_DIRECTION,
    FACT_SOURCE_CODES,
    GOLD,
    GRAMS_2,
    GRAMS_3,
    HIDDEN_GROUPS,
    INDICATOR,
    OST_DIRECTION_CODES,
    PLAN_KIND_OPERATIONAL,
    VITRINE_NAME_TO_CODE,
    latest_annual_batch,
    metal_of,
)
from db.models import (
    AnalyticGroup,
    CaptureRow,
    DeclaredInputBatch,
    DeclaredInputRow,
    LoadBatch,
    PlanBalanceSnapshot,
    PlanDirection,
    PlanOutputFact,
    PlanVersion,
    PlanVersionInput,
    ScrapRate,
)

log = logging.getLogger("fin_plan.planning.screen_version")

#: Статус новой версии: «Сохранить» пишет черновик (ФД §8); «согласован» — перевод.
STATUS_DRAFT = "draft"
STATUS_AGREED = "agreed"

#: Сентинел источника экранной записи в `load_batch.source_file`: файловых путей не
#: создаём, имя нужно только аудиту (NOT NULL) и читается в селекте базиса.
SOURCE_FILE_SCREEN = "screen"

#: «План прошлый» строк заказов — строки базиса с РЕАЛЬНЫМИ направлениями (план
#: заказов, ФД §2). Сентинел «Итого» базиса — план ВЫПУСКА той версии: его строки
#: «Планом прошлым» не бывают (иначе запись коллизировала бы с планом выпуска
#: собственной версии по кортежу «Итого × группа × месяц»). Пусто — ГФП-фолбэк.
OUTPUT_SENTINEL = "Итого"

#: Пределы полей — синхронны миграции 0016 (проверяются тестом литералов).
CLIENT_REF_MAX = 64
IDENTITY_MAX = 64
COMMENT_MAX = 500
LOADED_BY_MAX = 255

#: Верхняя граница масс записи: ширина DECIMAL(18,2); нижней НЕТ (перезаказ, ФД §4).
MASS_MAX = Decimal("9999999999999999.99")

#: Окно записи: 1…24 месяца (переходное окно файла — год−1/год = максимум 24).
MONTHS_MAX = 24

#: Набор входов версии: сколько батчей можно сослать (защита от простыни).
INPUT_BATCHES_MAX = 100

#: Статус успешной версии в журнале `load_batch` — как у файлового пути.
STATUS_SUCCEEDED = "succeeded"

#: Ширина перечисления в сообщениях отказа (как writer._LISTING_LIMIT).
_LISTING_LIMIT = 10


@dataclass(frozen=True, slots=True)
class PlanVersionBody:
    """Разобранное и провалидированное тело записи версии (форма/значения; БД — в writer)."""

    client_ref: str
    capture_id: int
    basis_batch_id: int | None
    declared_batch_ids: tuple[int, ...]
    months: tuple[date, ...]
    locks: tuple[bool, ...]
    ost_assign: date | None
    plan_identity: str | None
    comment: str | None
    #: Родитель записи (034/П.2): «поверх чего пишем» — основа stale-409 оси.
    #: Экранные записи несут всегда; NULL — запись без stale-защиты оси.
    parent_batch_id: int | None = None


@dataclass(frozen=True, slots=True)
class PlanVersionWritePayload:
    """Ровно то, что уйдёт в INSERT. Предмет golden-master.

    `load_batch_id`/`version_id` отсутствуют осознанно: известны после вставки.
    `created_at` ставит СУБД — в эталон не входит (тот же приём, что `WritePayload`).
    """

    batch: dict[str, Any]
    #: Строки двух частей: план заказов (реальные направления) + план выпуска («Итого»).
    facts: list[dict[str, Any]]
    version: dict[str, Any]
    inputs: list[dict[str, Any]]
    balances: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class PlanVersionAccepted:
    """Исход приёма: новая версия либо идемпотентный повтор существующей."""

    version_id: int
    load_batch_id: int
    created: bool
    client_ref: str
    plan_identity: str
    status: str
    row_count: int
    row_count_orders: int
    row_count_output: int
    created_at: str
    created_by: str


@dataclass(frozen=True, slots=True)
class PlanVersionApproved:
    """Исход согласования: перевод либо идемпотентный повтор действия."""

    version_id: int
    status: str
    approved: bool
    load_batch_id: int


def _reject(message: str) -> DeclaredRejectedError:
    """422-отказ содержимого (тип общий с declared-inputs: коды HTTP ставит роутер)."""
    return DeclaredRejectedError(message)


def _shortened(value: str, limit: int = 60) -> str:
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _parse_text(value: Any, field_name: str, limit: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _reject(
            f"{field_name}: ожидается строка, получено {_shortened(str(value))!r}"
        )
    stripped = value.strip()
    if not stripped:
        return None
    if len(stripped) > limit:
        raise _reject(f"{field_name}: длиннее {limit} символов ({len(stripped)})")
    return stripped


def _parse_month(value: Any, field_name: str) -> date:
    if not isinstance(value, str) or not value:
        raise _reject(
            f"{field_name}: ожидается ISO-дата («2026-12-01»), получено"
            f" {_shortened(str(value))!r}"
        )
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise _reject(f"{field_name}: не ISO-дата: {_shortened(value)!r}") from None
    if parsed.day != 1:
        raise _reject(f"{field_name}: ожидается первый день месяца, получено {value!r}")
    return parsed


def _parse_id(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _reject(
            f"{field_name}: ожидается целочисленный идентификатор, получено"
            f" {_shortened(str(value))!r}"
        )
    if value < 1:
        raise _reject(f"{field_name}: идентификатор с 1, получено {value}")
    return value


def parse_plan_version_body(document: Any) -> PlanVersionBody:
    """Разобрать тело записи версии: ФОРМА и ЗНАЧЕНИЯ; существование/свежесть — в writer.

    `months`/`locks`/`ost_assign` — параметры СРЕЗА записи (какие месяцы и с какими
    замками фиксировала витрина; REQ-1 их не перечислил, но без них свёртка не
    определена — дополнение зафиксировано в заморозке окна). `declared_batch_ids` —
    множество (порядок семантики не несёт, PK — пара ссылок).
    """
    if not isinstance(document, dict):
        raise _reject(f"ожидался объект, получено {_shortened(str(document))!r}")

    client_ref = _parse_text(document.get("client_ref"), "client_ref", CLIENT_REF_MAX)
    if client_ref is None:
        raise _reject("client_ref: пусто")

    capture_id = _parse_id(document.get("capture_id"), "capture_id")

    basis_batch_id: int | None = None
    if document.get("basis_batch_id") is not None:
        basis_batch_id = _parse_id(document.get("basis_batch_id"), "basis_batch_id")

    raw_inputs = document.get("declared_batch_ids")
    if raw_inputs is None:
        raw_inputs = []
    if not isinstance(raw_inputs, list):
        raise _reject(
            "declared_batch_ids: ожидается массив, получено"
            f" {_shortened(str(raw_inputs))!r}"
        )
    if len(raw_inputs) > INPUT_BATCHES_MAX:
        raise _reject(
            f"declared_batch_ids: не более {INPUT_BATCHES_MAX} батчей, получено"
            f" {len(raw_inputs)}"
        )
    declared_batch_ids = tuple(
        sorted({_parse_id(item, "declared_batch_ids[]") for item in raw_inputs})
    )

    raw_months = document.get("months")
    if not isinstance(raw_months, list) or not raw_months:
        raise _reject("months: ожидается непустой массив ISO-дат (первые дни месяцев)")
    if len(raw_months) > MONTHS_MAX:
        raise _reject(f"months: не более {MONTHS_MAX} месяцев, получено {len(raw_months)}")
    months = tuple(
        _parse_month(item, f"months[{index}]")
        for index, item in enumerate(raw_months, start=1)
    )
    if len(set(months)) != len(months):
        raise _reject("months: дубли месяцев")
    for previous, current in zip(months, months[1:], strict=False):
        next_month = (
            date(previous.year + 1, 1, 1)
            if previous.month == 12
            else date(previous.year, previous.month + 1, 1)
        )
        if next_month != current:
            raise _reject(
                f"months: месяцы окна обязаны идти подряд по возрастанию, разрыв между"
                f" {previous.isoformat()} и {current.isoformat()}"
            )

    raw_locks = document.get("locks")
    if raw_locks is None:
        raise _reject("locks: обязателен (true = месяц ОТКРЫТ, канон замков окна 026)")
    if not isinstance(raw_locks, list) or len(raw_locks) != len(months):
        raise _reject(
            f"locks: массив true/false длины месяцев ({len(months)}), получено"
            f" {_shortened(str(raw_locks))!r}"
        )
    locks: list[bool] = []
    for index, item in enumerate(raw_locks, start=1):
        if not isinstance(item, bool):
            raise _reject(f"locks[{index}]: ожидается true/false, получено {item!r}")
        locks.append(item)

    ost_assign: date | None = None
    if document.get("ost_assign") is not None:
        ost_assign = _parse_month(document.get("ost_assign"), "ost_assign")
        if ost_assign not in months:
            raise _reject(
                "ost_assign: месяц отнесения обязан входить в окно записи, получено"
                f" {ost_assign.isoformat()}"
            )

    plan_identity = _parse_text(
        document.get("plan_identity"), "plan_identity", IDENTITY_MAX
    )
    comment = _parse_text(document.get("comment"), "comment", COMMENT_MAX)
    parent_batch_id: int | None = None
    if document.get("parent_batch_id") is not None:
        parent_batch_id = _parse_id(document.get("parent_batch_id"), "parent_batch_id")

    return PlanVersionBody(
        client_ref=client_ref,
        capture_id=capture_id,
        basis_batch_id=basis_batch_id,
        declared_batch_ids=declared_batch_ids,
        months=months,
        locks=tuple(locks),
        ost_assign=ost_assign,
        plan_identity=plan_identity,
        comment=comment,
        parent_batch_id=parent_batch_id,
    )


# ─── Сборка операндов из БД ──────────────────────────────────────────────────────────


async def _fact_totals(
    session: AsyncSession, capture_id: int, months: tuple[date, ...]
) -> dict[tuple[str, str, date, str], Decimal]:
    """Суммы фактов слепка по (код направления, группа, месяц, вид).

    Канал перерабатывается в КОД справочника (имя витрины → код,
    `VITRINE_NAME_TO_CODE`): свёртка и запись живут в кодах словаря. Фильтр
    «группа ≠ null» — защита от DML в обход контракта (как `_fact_sums` витрины).
    Квантование к 3 знакам при СЛОЖЕНИИ (SUM на SQLite не держит масштаб).
    """
    rows = (
        await session.execute(
            select(
                CaptureRow.channel,
                CaptureRow.analytic_group_code,
                CaptureRow.period,
                CaptureRow.source_code,
                func.sum(CaptureRow.mass_g),
            )
            .where(
                CaptureRow.capture_id == capture_id,
                CaptureRow.period.in_(months),
                CaptureRow.source_code.in_(FACT_SOURCE_CODES),
                CaptureRow.analytic_group_code.is_not(None),
            )
            .group_by(
                CaptureRow.channel,
                CaptureRow.analytic_group_code,
                CaptureRow.period,
                CaptureRow.source_code,
            )
        )
    ).all()
    totals: dict[tuple[str, str, date, str], Decimal] = {}
    for channel, group, period, source_code, mass in rows:
        direction = CHANNEL_TO_DIRECTION.get(channel, channel)
        code = VITRINE_NAME_TO_CODE.get(direction)
        if code is None:
            # reject-don't-map: канал вне канона PQ не отображается в код справочника —
            # записать строку нельзя, молчаливо потерять нельзя.
            raise _reject(
                f"канал слепка {channel!r} не отображается в код направления"
                " (dict_plan_direction) — запись версии невозможна"
            )
        key = (code, group, period, source_code)
        totals[key] = (
            totals.get(key, Decimal(0)) + mass.quantize(GRAMS_3)
        )
    return totals


async def _plan_prev_totals(
    session: AsyncSession, batch_id: int, months: tuple[date, ...]
) -> dict[tuple[str, str, date], Decimal]:
    """«План прошлый»: суммы масс плана по (код направления, группа, месяц), 2 знака.

    Сентинел «Итого» исключён: план заказов — реальные направления (ФД §2, докстринг
    `OUTPUT_SENTINEL`). NULL-масса — не операнд (строка «Плана оборачиваемости»).
    """
    rows = (
        await session.execute(
            select(
                PlanOutputFact.direction_code,
                PlanOutputFact.analytic_group_code,
                PlanOutputFact.period,
                func.sum(PlanOutputFact.mass_g),
            )
            .where(
                PlanOutputFact.load_batch_id == batch_id,
                PlanOutputFact.indicator_code == INDICATOR,
                PlanOutputFact.period.in_(months),
                PlanOutputFact.mass_g.is_not(None),
                PlanOutputFact.direction_code != OUTPUT_SENTINEL,
            )
            .group_by(
                PlanOutputFact.direction_code,
                PlanOutputFact.analytic_group_code,
                PlanOutputFact.period,
            )
        )
    ).all()
    return {
        (direction, group, period): mass.quantize(GRAMS_2)
        for direction, group, period, mass in rows
    }


async def _manual_from_batches(
    session: AsyncSession, batch_ids: tuple[int, ...]
) -> tuple[tuple[ManualCorrection, ...], tuple[ManualTransfer, ...]]:
    """Действующие входы НАБОРА версии: строки батчей, свёрнутые по max(batch_id).

    Набор версионирован (ФД §8): в расчёт входят ТОЛЬКО строки указанных батчей —
    версия фиксирует, какие входы в неё входят, а не «что было current в момент».
    Правило «последний» — тот же, что `current_value`, но внутри набора.
    Корректировка — оси равны; перенос — различны (Р-8).
    """
    if not batch_ids:
        return (), ()
    rows = (
        (
            await session.execute(
                select(DeclaredInputRow)
                .where(DeclaredInputRow.batch_id.in_(batch_ids))
                .order_by(DeclaredInputRow.batch_id, DeclaredInputRow.row_no)
            )
        )
        .scalars()
        .all()
    )
    latest: dict[tuple[date, date, str, str], DeclaredInputRow] = {}
    for row in rows:
        latest[
            (row.period, row.request_period, row.direction_code, row.analytic_group_code)
        ] = row
    corrections: list[ManualCorrection] = []
    transfers: list[ManualTransfer] = []
    for key in sorted(latest):
        row = latest[key]
        if row.period == row.request_period:
            corrections.append(
                ManualCorrection(
                    direction=row.direction_code,
                    group=row.analytic_group_code,
                    month=row.period,
                    value=row.mass_g,
                )
            )
        else:
            transfers.append(
                ManualTransfer(
                    group=row.analytic_group_code,
                    from_month=row.request_period,
                    to_month=row.period,
                    mass=row.mass_g,
                )
            )
    return tuple(corrections), tuple(transfers)


def _dimension_problems(
    facts: dict[tuple[str, str, date, str], Decimal],
    plan_prev: dict[tuple[str, str, date], Decimal],
    known_directions: frozenset[str],
    known_groups: frozenset[str],
) -> str | None:
    """Коды направлений/групп операндов вне справочников — сообщение отказа (422).

    FK дал бы `IntegrityError` без причины; отказ на приёме — детерминированный,
    поимённый (тот же приём, что `_check_dictionaries` declared-inputs).
    """
    unknown_directions = (
        {key[0] for key in facts} | {key[0] for key in plan_prev}
    ) - set(known_directions)
    unknown_groups = (
        {key[1] for key in facts} | {key[1] for key in plan_prev}
    ) - set(known_groups)
    problems: list[str] = []
    if unknown_directions:
        listing = ", ".join(sorted(unknown_directions)[:_LISTING_LIMIT])
        problems.append(f"направления не найдены в справочнике: {listing}")
    if unknown_groups:
        listing = ", ".join(sorted(unknown_groups)[:_LISTING_LIMIT])
        problems.append(f"группы не найдены в справочнике: {listing}")
    return "; ".join(problems) or None


async def load_operands(
    session: AsyncSession, body: PlanVersionBody, *, check_fresh: bool = True
) -> ScreenOperands:
    """Собрать операнды свёртки из БД: факты, «План прошлый», входы набора.

    Порядок гарантий: существование операндов → справочники измерений → свежесть
    (`check_fresh=False` — свёртка для идемпотентного сличения: операнды версии уже
    зафиксированы, повтор не должен падать на устаревании).
    """
    capture = await load_capture(session, body.capture_id)

    basis = None
    if body.basis_batch_id is not None:
        basis = await load_load_batch(session, body.basis_batch_id)
        if basis.rows_purged_at is not None:
            raise _reject(
                f"basis_batch_id {body.basis_batch_id}: строки версии скрыты очисткой —"
                " операнд мёртв"
            )

    for batch_id in body.declared_batch_ids:
        known = await session.scalar(
            select(DeclaredInputBatch.id).where(DeclaredInputBatch.id == batch_id)
        )
        if known is None:
            raise _reject(f"declared_batch_ids {batch_id}: пачки входов не существует")

    facts = await _fact_totals(session, capture.capture_id, body.months)

    # «План прошлый»: строки базиса с реальными направлениями; пусто или базиса нет —
    # годовой фолбэк (В6/ФД §2: «оперативного плана заказов нет — ГФП-фолбэк»).
    # 031/П.2: годовой подбирается ПО ГОДУ МЕСЯЦА окна, не «один latest на всё
    # окно»: переходящее окно ноя-26…фев-27 берёт годовой-2026 для 2026-месяцев
    # и годовой-2027 для 2027-месяцев (инверсия latest-подбора, дефект 08.12).
    plan_prev: dict[tuple[str, str, date], Decimal] = {}
    if basis is not None:
        plan_prev = await _plan_prev_totals(session, basis.id, body.months)
    if not plan_prev:
        for year in sorted({month.year for month in body.months}):
            annual = await latest_annual_batch(session, year=year)
            if annual is None:
                continue
            for key, mass in (await _plan_prev_totals(session, annual.id, body.months)).items():
                plan_prev[key] = plan_prev.get(key, Decimal(0)) + mass

    # 031/П.4: скрытые группы (00000/00008/00009) — не операнды записи: фильтр
    # ДО справочников и свёртки. Живой кейс: слепок 54 несёт строки с сентинел-
    # группой 00000 → 422 «группы не найдены» блокировал «Сохранить»; теперь
    # сентинел-строки не дают отказа и не попадают в итоги и снимок сверки.
    facts = {key: mass for key, mass in facts.items() if key[1] not in HIDDEN_GROUPS}
    plan_prev = {
        key: mass for key, mass in plan_prev.items() if key[1] not in HIDDEN_GROUPS
    }

    known_directions = frozenset(
        (await session.execute(select(PlanDirection.code))).scalars()
    )
    group_names: dict[str, str] = dict(
        (await session.execute(select(AnalyticGroup.code, AnalyticGroup.name))).all()
    )
    # 033/REQ-3: справочник «% планового брака» (доля, не проценты: 0.05 = 5%).
    # Читается ЦЕЛИКОМ: таблица без периода, одна строка на группу; отсутствие
    # записи = 0% — NULL-политика операндов (прогноз 0, рабочее = факт).
    scrap_rates: dict[str, Decimal] = dict(
        (await session.execute(select(ScrapRate.analytic_group_code, ScrapRate.rate))).all()
    )
    problem = _dimension_problems(
        facts, plan_prev, known_directions, frozenset(group_names)
    )
    if problem is not None:
        raise _reject(f"{problem} (reject-don't-map)")

    corrections, transfers = await _manual_from_batches(session, body.declared_batch_ids)

    if check_fresh:
        # 036/П.1 (REQ-1, решение В1 16.12): свежесть записи — ТОЛЬКО ось
        # слепка. Выбранная «Версия» (родитель записи) — явное решение
        # пользователя: «свежего поверх выбора» не существует, не-последняя
        # основа не 409 (прежде фильтр год+вид без цепочки объявлял её
        # «устаревшей» — живой кейс №27: подмена выбранной на голову оси).
        # 409 — stale_basis слепка с fresh_operands.capture. Существование
        # родителя — валидация на приёме (422, не свежесть), как прежде.
        if body.parent_batch_id is not None:
            await load_load_batch(session, body.parent_batch_id)
        await check_fresh_capture(session, capture)

    # Строки заказов: пары (направление × группа) из фактов ∪ плана ∪ входов — тот же
    # состав пар, что строит витрина (`model.ts`). Порядок пар сортирован: ответ и
    # golden-эталон не зависят от порядка обхода словаря (хеш строк рандомизирован).
    pairs: dict[tuple[str, str], dict[date, OrdersMonthOperands]] = {}
    for (direction, group, period, source_code), mass in sorted(facts.items()):
        if direction in OST_DIRECTION_CODES and source_code == "ЗаяУтв":
            # 031/П.1 (PQ А1/А3): строки заявок «ЗяУтв» направлений «Остатки…»
            # НЕ читаются — ни в столбец, ни строками: заявки этих каналов в
            # таблице заказов — производная запуска минус брак (ФактПлан/ФактБрак).
            continue
        per = pairs.setdefault((direction, group), {})
        cur = per.get(period) or OrdersMonthOperands(None, None, None)
        if direction in OST_DIRECTION_CODES and source_code in ("ФактПлан", "ФактБрак"):
            # 031/П.1: «ЗяУтв» «Остатков» = ΣФактПлан − ΣФактБрак той же клетки
            # (PQ А3: Масс1 := ±Масса → группировка → Поле1 := «ЗяУтв»); строки
            # создаются — витрина видит группу остатков с производным ЗяУтв.
            delta = mass if source_code == "ФактПлан" else -mass
            per[period] = OrdersMonthOperands(
                cur.plan_prev, (cur.zaya_utv or Decimal(0)) + delta, cur.ost
            )
        elif source_code == "ЗаяУтв":
            per[period] = OrdersMonthOperands(cur.plan_prev, mass, cur.ost)
        elif source_code == "Остатки":
            per[period] = OrdersMonthOperands(cur.plan_prev, cur.zaya_utv, mass)
    for (direction, group, period), mass in sorted(plan_prev.items()):
        per = pairs.setdefault((direction, group), {})
        cur = per.get(period) or OrdersMonthOperands(None, None, None)
        per[period] = OrdersMonthOperands(mass, cur.zaya_utv, cur.ost)
    for correction in corrections:
        pairs.setdefault((correction.direction, correction.group), {})

    rows = tuple(
        OrdersRowOperands(direction=direction, group=group, months=months_map)
        for (direction, group), months_map in sorted(pairs.items())
    )

    # Группы: запущено/брак — суммы фактов по группам (все направления); состав групп —
    # словарь ∪ группы операндов (группа без строк заказов всё равно пишется, если у
    # неё есть zap/brak/перенос). Сортировка — детерминизм golden-эталона.
    group_codes: set[str] = {key[1] for key in facts}
    group_codes.update(key[1] for key in plan_prev)
    group_codes.update(correction.group for correction in corrections)
    group_codes.update(transfer.group for transfer in transfers)
    group_months: dict[str, dict[date, GroupMonthOperands]] = {
        code: {} for code in sorted(group_codes)
    }
    for (_direction, group, period, source_code), mass in sorted(facts.items()):
        per = group_months[group]
        cur = per.get(period) or GroupMonthOperands(None, None)
        if source_code == "ФактПлан":
            per[period] = GroupMonthOperands(mass, cur.brak)
        elif source_code == "ФактБрак":
            per[period] = GroupMonthOperands(cur.zap, mass)
    groups = tuple(
        GroupOperands(group=code, months=months_map)
        for code, months_map in sorted(group_months.items())
    )

    # 033/REQ-1: направленческий разрез запуска/брака — те же факты слепка,
    # что питают группы, но свёрнутые по ПАРАМ (направление × группа):
    # «Расчётный выпуск» по направлениям считается от пар, не от групп.
    dir_pair_months: dict[tuple[str, str], dict[date, DirGroupMonthOperands]] = {}
    for (direction, group, period, source_code), mass in sorted(facts.items()):
        if source_code not in ("ФактПлан", "ФактБрак"):
            continue
        per = dir_pair_months.setdefault((direction, group), {})
        cur = per.get(period) or DirGroupMonthOperands(None, None)
        if source_code == "ФактПлан":
            per[period] = DirGroupMonthOperands(mass, cur.brak)
        else:
            per[period] = DirGroupMonthOperands(cur.zap, mass)
    dir_groups = tuple(
        DirGroupOperands(direction=direction, group=group, months=months_map)
        for (direction, group), months_map in sorted(dir_pair_months.items())
    )

    # 031/П.4 (перенос П.1 брифа 028): золото-группы задаёт сервер — по metal_of
    # имени справочника, как фронт model.ts (строки группы по словарю, скрытые
    # не входят). Пустое gold НЕ остаётся: fallback «все группы» в
    # build_plan_version_payload писал бы серебро и скрытые в balances снимка.
    gold = frozenset(
        code
        for code, name in group_names.items()
        if code not in HIDDEN_GROUPS and metal_of(name) == GOLD
    )

    return ScreenOperands(
        months=body.months,
        rows=rows,
        groups=groups,
        corrections=corrections,
        transfers=transfers,
        locks=body.locks,
        ost_assign=body.ost_assign,
        gold=gold,
        # 033/REQ-1: направленческий разрез запуска/брака («Расчётный выпуск»).
        dir_groups=dir_groups,
        # 033/REQ-4: месяц as_of слепка — закрытость месяца для рабочего
        # значения брака (месяц < as_of — закрыт; равен — as_of; больше — будущий).
        # as_of в БД — datetime: приводим к первому дню месяца КАК К ДАТЕ
        # (working_brak сравнивает с date, datetime не сравнивается с date).
        as_of_month=capture.as_of.date().replace(day=1) if capture.as_of else None,
        # 033/REQ-3: доли планового брака групп — из справочника (миграция 0022,
        # экран справочников); отсутствие записи = 0% (NULL-политика).
        scrap_rates=scrap_rates,
    )


# ─── Воспроизведение базиса — второй расчёт снимка (033/REQ-2) ──────────────────────


@dataclass(frozen=True, slots=True)
class BasisReproPair:
    """Итоги воспроизведения одной ПАРЫ «направление × группа» (038/REQ-1).

    Разрез блока «Выпуск» в строках групп: та же пара, что строка заказов
    витрины. Золотые пары в сумме дают итог направления, серебро — справочно.
    """

    direction: str
    group: str
    #: «Расчётный выпуск» пары базиса (без переносов), 2 знака.
    pv: Decimal
    #: Σ ПланНовый строки пары базиса, 2 знака.
    pn: Decimal


@dataclass(frozen=True, slots=True)
class BasisReproSums:
    """Итоги воспроизведения базиса за пересечение, по направлениям (коды).

    Блок ответа `release_plan` рядом с `basis_plan`: Δвыпуска/Δзаказов
    считаются на фронте как ПВ_тек − pv / ПН_тек − pn (текущая сторона —
    живой расчёт с черновиками, серверу недоступен). С 038/REQ-2 (П.2) итог
    направления — только золото: Σ ЗОЛОТЫХ пар разреза; серебро живёт в
    `pairs` и на экране — справочной строкой «в т.ч. серебро».
    """

    #: «Расчётный выпуск» базиса (формула REQ-1) — ПВ базиса по направлениям.
    pv: dict[str, Decimal]
    #: Σ ПланНовый строк базиса — план заказов базиса по направлениям.
    pn: dict[str, Decimal]
    #: Разрез пар (золото и серебро): pv/pn направлений — суммы золотых из них.
    pairs: tuple[BasisReproPair, ...] = ()


#: Сентинел client_ref воспроизведения: тело НЕ пишется, поле обязательно
#: у `PlanVersionBody` — маркер отличим в трассировке, если кто-то поднимет.
REPRO_CLIENT_REF = "basis-repro"


async def basis_repro_sums(
    session: AsyncSession,
    *,
    basis_batch: LoadBatch,
    months: tuple[date, ...],
    basis_months: frozenset[date],
) -> BasisReproSums | None:
    """Второй расчёт снимка — ВОСПРОИЗВЕДЕНИЕ базиса (033/REQ-2, REQ-8 ФД §8).

    `load_operands` от операндов базисной версии → `compute_rollup` → итоги
    по направлениям и парам за пересечение (месяцы окна, где у базиса есть
    плановые строки). Операнды экранной версии — её слепок (`PlanVersion.capture_id`),
    её базис (`PlanVersion.basis_batch_id`, NULL — ГФП-фолбэк) и её
    версионированный набор входов (`plan_version_input`); у файлового базиса
    заголовка нет — слепок батча (`load_batch.capture_id`, F18) без
    declared-входов, «план прошлый» воспроизведения — его собственные строки
    (файл и есть план, план заказов — реальный базис сравнения Δзаказов).

    Замки записи версии НЕ ХРАНЯТСЯ: берётся канон экрана (месяц строго позже
    месяца as_of слепка открыт); as_of — «сейчас» записи. Окно записи не
    хранится тоже — берётся КАНОН (`canonical_repro_window`, 038/REQ-4, П.4;
    диагностика 033 §A/§C): непрерывный ряд от месяца as_of слепка версии до
    конца окна пользователя, иначе окно, начатое с первого открытого месяца,
    теряло влитие недобора M0 и Δ зависела от начала окна. Итоги считаются по
    исходному пересечению (`months` ∩ `basis_months`) — добавленные месяцы в
    сумму не входят. Отнесение остатков не хранится — направленческие итоги
    читают остатки по месяцам (В9), поле не влияет; переносы в «Расчётный
    выпуск» не входят (REQ-1). `check_fresh=False`: снимок — чтение, оси записи
    не охраняет.

    Итог направления — только золото (038/REQ-2): Σ золотых пар разреза
    `pairs` (`direction_totals`); серебро — в разрезе справочно.

    None — пересечения нет (caller не зовёт при пустом `basis_plan`).
    Отказ операндов (слепок базиса вычищен, справочник потерял код) —
    `DeclaredRejectedError` НАВЕРХ: снимок деградирует блоком, не 422.
    """
    if not basis_months:
        return None
    version = await session.scalar(
        select(PlanVersion).where(PlanVersion.load_batch_id == basis_batch.id)
    )
    if version is not None:
        capture_id: int | None = version.capture_id
        own_basis: int | None = version.basis_batch_id
        declared_ids = tuple(
            (
                await session.execute(
                    select(PlanVersionInput.declared_batch_id)
                    .where(PlanVersionInput.version_id == version.id)
                    .order_by(PlanVersionInput.declared_batch_id)
                )
            ).scalars()
        )
    else:
        capture_id = basis_batch.capture_id
        own_basis = basis_batch.id
        declared_ids = ()
    if capture_id is None:
        # Файловый базис без слепка (F8.1 незаполнен): операндов факта нет —
        # воспроизведение невозможно, Δ на экране «—».
        return None
    capture = await load_capture(session, capture_id)
    as_of_month = capture.as_of.date().replace(day=1) if capture.as_of else None
    # as_of непуст в контракте захвата; None (синтетика фикстур) — «всё закрыто»
    # (та же консервативная ветка, что working_brak): ЕщеЗаяв 0, замков нет.
    repro_months = canonical_repro_window(months, as_of_month)
    locks = (
        tuple(month > as_of_month for month in repro_months)
        if as_of_month is not None
        else (False,) * len(repro_months)
    )
    body = PlanVersionBody(
        client_ref=REPRO_CLIENT_REF,
        capture_id=capture_id,
        basis_batch_id=own_basis,
        declared_batch_ids=declared_ids,
        months=repro_months,
        locks=locks,
        ost_assign=None,
        plan_identity=None,
        comment=None,
    )
    operands = await load_operands(session, body, check_fresh=False)
    rollup = compute_rollup(operands)
    gold = operands.gold or frozenset(g.group for g in operands.groups)
    pairs = tuple(
        BasisReproPair(
            direction=direction,
            group=group,
            # Пересечение непусто (проверено выше): None здесь невозможен.
            pv=pair_output(per, repro_months, basis_months) or ZERO,
            pn=pair_orders(
                rollup.row_calc.get((direction, group)), repro_months, basis_months
            ),
        )
        for (direction, group), per in sorted(rollup.pair_calc.items())
    )
    directions = sorted({pair.direction for pair in pairs})
    totals = {
        direction: direction_totals(
            rollup.pair_calc, rollup.row_calc, gold, direction, repro_months, basis_months
        )
        for direction in directions
    }
    return BasisReproSums(
        pv={direction: totals[direction][0] for direction in directions},
        pn={direction: totals[direction][1] for direction in directions},
        pairs=pairs,
    )


# ─── Сборка write-payload (чистая) ──────────────────────────────────────────────────


def build_plan_version_payload(
    operands: ScreenOperands,
    rollup: ScreenRollup,
    body: PlanVersionBody,
    *,
    loaded_by: str,
    plan_identity: str,
    as_of: date,
) -> PlanVersionWritePayload:
    """Собрать нагрузку записи целиком — вход golden-master. Чистая: без БД.

    `as_of` передаётся параметром (в бою — сегодня записи; тест/golden — фиксированное
    значение): даты нет в операндах, а чистота функции важнее неявного `today()`.

    Строки месяца пишутся при наличии операнда месяца ИЛИ ненулевом итоге
    (`has_operands` / `pn != 0`): NULL ≠ 0 — месяца без операндов И без плана строка
    не несёт, как пустая ячейка файла; но влитие недобора закрытого M0 в первый
    открытый M1 даёт pn ≠ 0 у месяца БЕЗ собственных операндов — клетка предпросмотра
    непуста, и версия обязана её нести, иначе записанный план ≠ витрине, на которой
    подтвердили (REQ-8, паритет). Мера — `mass_g` (2 знака квантованы свёрткой);
    вид договора — дефолт: экранный расчёт разреза вида договора не несёт.
    """
    facts: list[dict[str, Any]] = []
    for (direction, group), per in sorted(rollup.row_calc.items()):
        for month, calc in zip(operands.months, per, strict=True):
            if not calc.has_operands and calc.pn == ZERO:
                continue
            _assert_mass_range(calc.pn, f"План новый {direction}/{group}/{month}")
            facts.append(
                {
                    "period": month,
                    "indicator_code": INDICATOR,
                    "plan_kind_code": PLAN_KIND_OPERATIONAL,
                    "direction_code": direction,
                    "analytic_group_code": group,
                    "contract_type_code": measures.DEFAULT_CONTRACT_TYPE,
                    "mass_g": calc.pn,
                }
            )
    for group, per in sorted(rollup.group_calc.items()):
        for month, calc in zip(operands.months, per, strict=True):
            if not calc.has_operands and calc.pv == ZERO:
                continue
            _assert_mass_range(calc.pv, f"Плановый выпуск {group}/{month}")
            facts.append(
                {
                    "period": month,
                    "indicator_code": INDICATOR,
                    "plan_kind_code": PLAN_KIND_OPERATIONAL,
                    "direction_code": OUTPUT_SENTINEL,
                    "analytic_group_code": group,
                    "contract_type_code": measures.DEFAULT_CONTRACT_TYPE,
                    "mass_g": calc.pv,
                }
            )

    balances: list[dict[str, Any]] = []
    gold = operands.gold or frozenset(g.group for g in operands.groups)
    for group, per in rollup.group_calc.items():
        if group not in gold:
            continue
        for index in range(1, len(per)):
            delta_orders = r2(per[index].pn - per[index - 1].pn)
            delta_output = r2(per[index].pv - per[index - 1].pv)
            balances.append(
                {
                    "period": operands.months[index],
                    "analytic_group_code": group,
                    "delta_orders": delta_orders,
                    "delta_output": delta_output,
                    "divergence": r2(delta_orders - delta_output),
                    "disposition_status": "open",
                }
            )
    balances.sort(key=lambda item: (item["period"], item["analytic_group_code"]))

    return PlanVersionWritePayload(
        batch={
            "loaded_by": loaded_by[:LOADED_BY_MAX],
            "source_file": SOURCE_FILE_SCREEN,
            "param_year": body.months[0].year,
            "param_plan_kind": PLAN_KIND_OPERATIONAL,
            "as_of": as_of,
            "capture_id": body.capture_id,
            "row_count": len(facts),
            "status": STATUS_SUCCEEDED,
        },
        facts=facts,
        version={
            "client_ref": body.client_ref,
            "capture_id": body.capture_id,
            "basis_batch_id": body.basis_batch_id,
            # 034/П.2: родитель записи — техническая основа (stale-оси);
            # экранные записи несут всегда, NULL — «основа не фиксируется».
            "parent_batch_id": body.parent_batch_id,
            "plan_identity": plan_identity,
            "status": STATUS_DRAFT,
            "comment": body.comment,
            "created_by": loaded_by[:LOADED_BY_MAX],
        },
        inputs=[{"declared_batch_id": batch_id} for batch_id in body.declared_batch_ids],
        balances=balances,
    )


def _assert_mass_range(value: Decimal, coordinate: str) -> None:
    """Верхняя граница ширины DECIMAL(18,2); нижней нет (перезаказ, ФД §4)."""
    if value > MASS_MAX or value < -MASS_MAX:
        raise _reject(f"{coordinate}: масса вне ширины DECIMAL(18,2): {value}")


def payload_to_jsonable(payload: PlanVersionWritePayload) -> dict[str, Any]:
    """Сериализовать нагрузку для golden-master: даты — ISO, `Decimal` — строкой."""

    def _value(value: Any) -> Any:
        if isinstance(value, Decimal):
            return str(value)
        if isinstance(value, date):
            return value.isoformat()
        return value

    return {
        "batch": {key: _value(val) for key, val in payload.batch.items()},
        "facts": [{key: _value(val) for key, val in fact.items()} for fact in payload.facts],
        "version": {key: _value(val) for key, val in payload.version.items()},
        "inputs": [{key: _value(val) for key, val in item.items()} for item in payload.inputs],
        "balances": [
            {key: _value(val) for key, val in item.items()} for item in payload.balances
        ],
    }


# ─── Публикация ─────────────────────────────────────────────────────────────────────


def _fact_key(fact: dict[str, Any]) -> tuple[Any, ...]:
    return (
        fact["period"],
        fact["indicator_code"],
        fact["plan_kind_code"],
        fact["direction_code"],
        fact["analytic_group_code"],
        fact["contract_type_code"],
        fact["mass_g"],
    )


def gen_identity() -> str:
    """Identity нового плана: uuid-сервером; фронт передаёт при корректировке (П.3)."""
    return uuid.uuid4().hex


async def find_version_by_client_ref(
    session: AsyncSession, client_ref: str
) -> PlanVersion | None:
    result = await session.execute(
        select(PlanVersion).where(PlanVersion.client_ref == client_ref)
    )
    return result.scalar_one_or_none()


async def _recorded_fact_keys(
    session: AsyncSession, load_batch_id: int
) -> set[tuple[Any, ...]]:
    rows = (
        (
            await session.execute(
                select(PlanOutputFact)
                .where(PlanOutputFact.load_batch_id == load_batch_id)
                .order_by(PlanOutputFact.id)
            )
        )
        .scalars()
        .all()
    )
    return {
        (
            fact.period,
            fact.indicator_code,
            fact.plan_kind_code,
            fact.direction_code,
            fact.analytic_group_code,
            fact.contract_type_code,
            fact.mass_g,
        )
        for fact in rows
    }


async def _resolve_existing(
    session: AsyncSession,
    version: PlanVersion,
    body: PlanVersionBody,
    payload: PlanVersionWritePayload,
) -> PlanVersionAccepted:
    """Идемпотентный повтор или конфликт: тело сличается с ЗАПИСАННОЙ версией.

    Сличение — по заголовку (операнды-ссылки, комментарий), набору входов и строкам
    версии: строки — производная операндов и среза среза (`months`/`locks`/`ost_assign`
    в БД не хранятся — совпали строки, совпала версия). `plan_identity` сличается
    только когда тело его НЕСЁТ: сервер назначил её сам — повтор «без identity» не
    может её знать и не обязан (унаследует записанную). Числа — численно (Decimal),
    как у declared-inputs (урок M1: масштаб из БД ≠ масштаб из тела).
    """
    inputs = set(
        (
            await session.execute(
                select(PlanVersionInput.declared_batch_id).where(
                    PlanVersionInput.version_id == version.id
                )
            )
        )
        .scalars()
        .all()
    )
    same_header = (
        version.capture_id == body.capture_id
        and version.basis_batch_id == body.basis_batch_id
        # 034/П.2: родитель — часть заголовка: ключ отправки детерминирован от
        # него (034/П.6), повтор обязан совпасть и по основе записи.
        and version.parent_batch_id == body.parent_batch_id
        and (body.plan_identity is None or version.plan_identity == body.plan_identity)
        and version.comment == body.comment
    )
    if (
        same_header
        and inputs == set(body.declared_batch_ids)
        and await _recorded_fact_keys(session, version.load_batch_id)
        == {_fact_key(fact) for fact in payload.facts}
    ):
        log.info(
            "идемпотентный повтор версии плана: client_ref=%s → version %s",
            body.client_ref,
            version.id,
        )
        return await _summary(session, version, created=False)
    raise DeclaredClientRefConflictError(
        f"client_ref {body.client_ref!r} уже принят версией {version.id} с ДРУГИМ"
        " телом: ключ отправки одноразовый, повторная запись — новый ключ"
    )


async def _row_counts(
    session: AsyncSession, load_batch_id: int
) -> tuple[int, int]:
    """(строк плана заказов, строк плана выпуска) версии — из регистра."""
    rows = (
        await session.execute(
            select(PlanOutputFact.direction_code, func.count())
            .where(PlanOutputFact.load_batch_id == load_batch_id)
            .group_by(PlanOutputFact.direction_code)
        )
    ).all()
    orders = 0
    output = 0
    for direction, count in rows:
        if direction == OUTPUT_SENTINEL:
            output = int(count)
        else:
            orders += int(count)
    return orders, output


async def _summary(
    session: AsyncSession, version: PlanVersion, *, created: bool
) -> PlanVersionAccepted:
    """Сводка исхода для ответа (числа строк — из регистра, для повтора тоже)."""
    orders, output = await _row_counts(session, version.load_batch_id)
    return PlanVersionAccepted(
        version_id=version.id,
        load_batch_id=version.load_batch_id,
        created=created,
        client_ref=version.client_ref,
        plan_identity=version.plan_identity,
        status=version.status,
        row_count=orders + output,
        row_count_orders=orders,
        row_count_output=output,
        created_at=version.created_at.isoformat(),
        created_by=version.created_by,
    )


async def publish_plan_version(
    session: AsyncSession,
    body: PlanVersionBody,
    *,
    loaded_by: str,
) -> PlanVersionAccepted:
    """Записать версию плана из экрана. Успех — новая версия либо идемпотентный повтор.

    Raises:
        DeclaredRejectedError: дефект содержимого (422), регистр не меняется.
        DeclaredStaleBasisError: операнд устарел (409) — с телом свежих операндов.
        DeclaredClientRefConflictError: ключ отправки занят версией с другим телом.
    """
    existing = await find_version_by_client_ref(session, body.client_ref)
    if existing is not None:
        # Свёртка нужна для сличения тела (строки — производная операндов), но БЕЗ
        # fresh-проверок: операнды версии зафиксированы, повтор не «протухает».
        operands = await load_operands(session, body, check_fresh=False)
        rollup = compute_rollup(operands)
        payload = build_plan_version_payload(
            operands,
            rollup,
            body,
            loaded_by=loaded_by,
            plan_identity=body.plan_identity or existing.plan_identity,
            as_of=date.today(),
        )
        return await _resolve_existing(session, existing, body, payload)

    plan_identity = body.plan_identity or gen_identity()
    operands = await load_operands(session, body)
    rollup = compute_rollup(operands)
    payload = build_plan_version_payload(
        operands,
        rollup,
        body,
        loaded_by=loaded_by,
        plan_identity=plan_identity,
        as_of=date.today(),
    )

    try:
        batch = LoadBatch(**payload.batch)
        session.add(batch)
        await session.flush()  # id для FK строк
        await session.refresh(batch)  # loaded_at ставит СУБД; async lazy недоступен

        await session.execute(
            insert(PlanOutputFact),
            [{**fact, "load_batch_id": batch.id} for fact in payload.facts],
        )
        version = PlanVersion(**payload.version, load_batch_id=batch.id)
        session.add(version)
        await session.flush()
        if payload.inputs:
            await session.execute(
                insert(PlanVersionInput),
                [{**item, "version_id": version.id} for item in payload.inputs],
            )
        if payload.balances:
            await session.execute(
                insert(PlanBalanceSnapshot),
                [{**item, "version_id": version.id} for item in payload.balances],
            )
        await session.refresh(version)
        row_count_orders, row_count_output = await _row_counts(session, batch.id)
        await session.commit()
    except IntegrityError as exc:
        # Гонка двух отправок одного client_ref: гарантию даёт UNIQUE в СУБД, а не
        # порядок операций здесь. Остальные IntegrityError — дефект наших проверок.
        await session.rollback()
        winner = await find_version_by_client_ref(session, body.client_ref)
        if winner is not None:
            return await _resolve_existing(session, winner, body, payload)
        log.warning(
            "нарушение целостности при записи версии плана (client_ref=%s): %r",
            body.client_ref,
            exc.orig,
        )
        raise _reject(
            "нарушение целостности при записи версии — повторите тот же запрос:"
            " при записанной версии ответ идемпотентен"
        ) from exc
    except Exception:
        await session.rollback()
        raise

    log.info(
        "записана версия плана из экрана: version %s, load_batch %s, строк заказов %s,"
        " строк выпуска %s, снимок сверки %s строк, identity=%s, client_ref=%s",
        version.id,
        batch.id,
        row_count_orders,
        row_count_output,
        len(payload.balances),
        plan_identity,
        body.client_ref,
    )
    return PlanVersionAccepted(
        version_id=version.id,
        load_batch_id=batch.id,
        created=True,
        client_ref=body.client_ref,
        plan_identity=plan_identity,
        status=version.status,
        row_count=row_count_orders + row_count_output,
        row_count_orders=row_count_orders,
        row_count_output=row_count_output,
        created_at=version.created_at.isoformat(),
        created_by=version.created_by,
    )


async def approve_plan_version(
    session: AsyncSession, version_id: int, *, approved_by: str
) -> PlanVersionApproved:
    """Перевести живой черновик в «согласованный» (П.2); повтор — идемпотентен.

    Строки версии не меняются (согласование — решение, не правка). «Живой» — строки
    на месте: вычищенная версия согласованию не подлежит.

    Raises:
        DeclaredRejectedError: версия не найдена (404 в терминах роутера) или вычищена.
    """
    result = await session.execute(
        select(PlanVersion, LoadBatch)
        .join(LoadBatch, PlanVersion.load_batch_id == LoadBatch.id)
        .where(PlanVersion.id == version_id)
    )
    row = result.one_or_none()
    if row is None:
        raise _reject(f"версия {version_id} не найдена")
    version, batch = row
    if version.status == STATUS_AGREED:
        log.info("идемпотентный повтор согласования: version %s", version_id)
        return PlanVersionApproved(
            version_id=version.id,
            status=version.status,
            approved=False,
            load_batch_id=version.load_batch_id,
        )
    if batch.rows_purged_at is not None:
        raise _reject(
            f"версия {version_id}: строки скрыты очисткой — согласование невозможно"
        )
    version.status = STATUS_AGREED
    await session.commit()
    log.info(
        "версия плана %s согласована (load_batch %s, автор действия %s)",
        version_id,
        version.load_batch_id,
        approved_by,
    )
    return PlanVersionApproved(
        version_id=version.id,
        status=version.status,
        approved=True,
        load_batch_id=version.load_batch_id,
    )
